# -*- coding: utf-8 -*-
"""全量回填：2026-01-01 起到表内最后数据日，每天一行；缺天 source=empty。
用法：python -m src.backfill [--start 2026-01-01]
回归保护：回填后与 data/ledger.bak_*.csv 中重合日期逐字段比对（忽略计算时间戳），
不一致即退出码 2，不写回台账。
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agg_ads import agg_ads
from src.agg_orders import agg_orders, data_fingerprint
from src.ledger import build_row, load_ledger, ledger_path, merge_day, save_ledger
from src.reader import read_ads, read_orders
from src.run_recompute import load_config

IGNORE_FIELDS = {"计算时间戳"}


def compare_with_backup(cfg, ledger):
    """与最新备份比对重合日期；返回 (重合数, 差异列表)。"""
    bak_dir = os.path.dirname(ledger_path(cfg))
    baks = sorted(
        (f for f in os.listdir(bak_dir) if f.startswith("ledger.bak_") and f.endswith(".csv")),
        reverse=True,
    )
    if not baks:
        return 0, []
    path = os.path.join(bak_dir, baks[0])
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        bak = {r["日期"]: r for r in csv.DictReader(f)}
    diffs = []
    for d in sorted(set(bak) & set(ledger)):
        for col in bak[d]:
            if col in IGNORE_FIELDS or col not in ledger[d]:
                continue
            if bak[d][col] != ledger[d][col]:
                diffs.append("%s %s: 备份=%r 新=%r" % (d, col, bak[d][col], ledger[d][col]))
    return len(set(bak) & set(ledger)), diffs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-01-01")
    args = ap.parse_args()
    start = date.fromisoformat(args.start)

    import time

    t0 = time.time()
    cfg = load_config()
    orders_rows, orders_raw = read_orders(cfg)
    ads_grid, ads_raw = read_ads(cfg)
    fp = data_fingerprint(orders_raw + "\n" + ads_raw)

    orders_by_day = agg_orders(orders_rows)
    ads_by_day = agg_ads(ads_grid, cfg["ads"]["samuel"], cfg["ads"]["egg"], cfg["ads"]["year_hint"])

    pull_done = time.time()
    last_data = max(
        [date.fromisoformat(d) for d in list(orders_by_day) + list(ads_by_day) if d]
    )
    print("last_data_day:", last_data.isoformat())

    ledger = load_ledger(cfg)
    d = start
    n = 0
    while d <= last_data:
        key = d.isoformat()
        row = build_row(key, orders_by_day.get(key), ads_by_day.get(key), fp)
        ledger = merge_day(ledger, row)
        n += 1
        d += timedelta(days=1)

    n_overlap, diffs = compare_with_backup(cfg, ledger)
    if diffs:
        print("REGRESSION_FAIL: %d 处不一致" % len(diffs))
        for line in diffs[:10]:
            print(" ", line)
        sys.exit(2)

    path = save_ledger(cfg, ledger)
    elapsed = time.time() - t0
    print("rows_written:", n)
    print("overlap_checked:", n_overlap, "(identical)")
    print("ledger:", path)
    print("pull_seconds: %.2f, total_seconds: %.2f" % (pull_done - t0, elapsed))

    # 各月合计（台账内全部日期）
    by_month = {}
    for key, r in ledger.items():
        m = key[:7]
        a = by_month.setdefault(m, {"订单": 0.0, "广告": 0.0, "days": 0})
        a["订单"] += float(r["订单金额"] or 0)
        a["广告"] += float(r["广告花费"] or 0)
        a["days"] += 1
    print("total_rows:", len(ledger))
    for m in sorted(by_month):
        a = by_month[m]
        print("%s 订单=%.2f 广告=%.2f (%d天)" % (m, a["订单"], a["广告"], a["days"]))


if __name__ == "__main__":
    main()
