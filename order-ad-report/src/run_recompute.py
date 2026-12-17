# -*- coding: utf-8 -*-
"""一键重算入口（幂等）：python -m src.run_recompute [--days N] [--all]
默认重算最近 3 天（Q2 回填）；--all 全量重算。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agg_ads import agg_ads
from src.agg_orders import agg_orders, data_fingerprint
from src.ledger import build_row, load_ledger, ledger_path, merge_day, recent_dates, save_ledger
from src.reader import read_ads, read_orders


def load_config():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "config.json")
    import json

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    orders_rows, orders_raw = read_orders(cfg)
    ads_grid, ads_raw = read_ads(cfg)
    fp = data_fingerprint(orders_raw + "\n" + ads_raw)

    orders_by_day = agg_orders(orders_rows)
    ads_by_day = agg_ads(ads_grid, cfg["ads"]["samuel"], cfg["ads"]["egg"], cfg["ads"]["year_hint"])

    if args.all:
        dates = sorted(set(orders_by_day) | set(ads_by_day))
    else:
        dates = recent_dates(args.days or cfg["ledger"]["recent_days"])

    ledger = load_ledger(cfg)
    for d in dates:
        row = build_row(d, orders_by_day.get(d), ads_by_day.get(d), fp)
        ledger = merge_day(ledger, row)
    path = save_ledger(cfg, ledger)

    print("ledger:", path)
    print("fingerprint:", fp)
    for d in dates:
        r = ledger[d]
        print("%s 订单=%s 广告=%s 行数=%s 剔除=%s source=%s" % (
            d, r["订单金额"], r["广告花费"], r["明细行数"], r["剔除明细行数"], r["source"]))


if __name__ == "__main__":
    main()
