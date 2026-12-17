# -*- coding: utf-8 -*-
"""推送：lark-cli bot 身份发 interactive 卡片。
目标由 --to 选择：group（chat_id，默认，日报定时推群用）/ user（open_id）。
凭据不进代码。用法：
  python -m src.push [--dry-run] [--to group|user]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from decimal import Decimal
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agg_orders import TZ
from src.card import SOURCE_LABEL, card_message, day_state
from src.ledger import ledger_path
from src.run_recompute import load_config


def load_ledger_rows(cfg):
    path = ledger_path(cfg)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return sorted(csv.DictReader(f), key=lambda r: r["日期"])


def month_agg(rows, prefix, exclude_states=("empty",)):
    """按日期前缀聚合月度订单/广告；exclude_states 里的天数不计入合计，
    但 empty 天数单记（empty_days），月区灰字提示「含 N 天源表未更新」。"""
    orders = ads = Decimal("0")
    ads_missing = 0
    empty_days = 0
    days = 0
    dates = []
    for r in rows:
        if not r["日期"].startswith(prefix):
            continue
        if day_state(r) in exclude_states:
            empty_days += 1
            continue
        dates.append(r["日期"])
        days += 1
        orders += Decimal(r["订单金额"] or 0)
        ads += Decimal(r["广告花费"] or 0)
        if day_state(r) == "ads_missing":
            ads_missing += 1
    rng = ""
    if dates:
        s0 = dates[0][5:10]
        s1 = dates[-1][5:10]
        rng = "%s~%s" % (s0, s1) if s0 != s1 else s0
    return {"label": prefix.replace("-", "/"), "range": rng, "orders": float(orders),
            "ads": float(ads), "days": days, "ads_missing_days": ads_missing,
            "empty_days": empty_days}


def month_prefixes(day_label):
    y, m = int(day_label[:4]), int(day_label[5:7])
    this = "%04d-%02d" % (y, m)
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    prev = "%04d-%02d" % (py, pm)
    return this, prev


def stale_days(day_label, today=None):
    """台账最新非空日落后 UTC+8「今天」多少天。today=None 取真实时钟；
    也可传 datetime/date/ISO 日期字符串（测试用）。>1 天（非昨天）视为数据停更。"""
    d = date.fromisoformat(day_label)
    now = today or datetime.now(TZ)
    if isinstance(now, str):
        now = datetime.fromisoformat(now)
    t = now.date() if isinstance(now, datetime) else now
    return (t - d).days


def empty_run_start(rows):
    """台账末行起连续 source=empty 的最早一天；末行非 empty 返回 None。"""
    if not rows or day_state(rows[-1]) != "empty":
        return None
    start = rows[-1]["日期"]
    for r in reversed(rows[:-1]):
        if day_state(r) != "empty":
            break
        start = r["日期"]
    return start


def is_stale(rows, today=None):
    """陈旧熔断：①台账末行日期落后今天 >1 天（非昨天）；②末行 source=empty（源表未更新）。
    任一命中即 stale。rows 为台账行列表（日期升序）。"""
    day = rows[-1]
    if day_state(day) == "empty":
        return True
    return stale_days(day["日期"], today) > 1


def stale_title(day_label):
    return "⚠ 数据未更新（台账截至 %s）" % day_label


def build_payload(cfg, today=None):
    rows = load_ledger_rows(cfg)
    day = rows[-1]  # 数据截至 = 台账末行；empty 也如实显示，不再回退旧非空日
    this_p, prev_p = month_prefixes(day["日期"])
    card = json.loads(card_message(day, month_agg(rows, this_p), month_agg(rows, prev_p)))
    state = day_state(day)
    gap = stale_days(day["日期"], today)
    empty_since = empty_run_start(rows)
    if state == "empty":
        # 源表未更新：卡头红 + 标题标起点（连续 empty 最早一天），day_state 记 stale
        card["header"]["template"] = "red"
        card["header"]["title"]["content"] += " ⚠ 源表未更新（%s 起无数据）" % empty_since
        state = "stale"
    elif gap > 1:
        # 陈旧熔断：末行不是昨天/今天 → 卡头转红 + ⚠ 标题，day_state 记 stale
        card["header"]["template"] = "red"
        card["header"]["title"]["content"] += " " + stale_title(day["日期"])
        state = "stale"
    return {
        "card_json": json.dumps(card, ensure_ascii=False),
        "open_id": cfg["push"]["open_id"],
        "day_label": day["日期"],
        "day_state": state,
        "stale_days": gap,
        "empty_since": empty_since,
    }


LARK_CLI = shutil.which("lark-cli.cmd") or shutil.which("lark-cli") or "lark-cli.cmd"


def target_flag(cfg, to="group"):
    """按 --to 选收件目标：group → chat_id，user → open_id；缺配置报错。"""
    push = cfg["push"]
    if to == "group":
        cid = push.get("chat_id")
        if not cid:
            raise SystemExit("config.push.chat_id 未配置（群目标）")
        return ["--chat-id", cid]
    oid = push.get("open_id")
    if not oid:
        raise SystemExit("config.push.open_id 未配置（个人目标）")
    return ["--user-id", oid]


def send(cfg, content_json, dry_run=False, to="group"):
    cmd = ["cmd", "/c", LARK_CLI, "im", "+messages-send", "--as", cfg["push"].get("identity", "bot"),
           "--msg-type", "interactive"] + target_flag(cfg, to)
    if dry_run:
        cmd.append("--dry-run")
    # 卡片 JSON 较大，走 cmd /c 传参会被 8191 字符上限截断；lark-cli 支持 @file。
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8",
                                     delete=False) as f:
        f.write(content_json)
        content_file = f.name
    try:
        return subprocess.run(cmd + ["--content", "@" + content_file],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
    finally:
        os.unlink(content_file)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--to", choices=["group", "user"], default="group",
                    help="推送目标：group=群（chat_id），user=个人（open_id）")
    args = ap.parse_args()
    cfg = load_config()
    p = build_payload(cfg)
    print("day:", p["day_label"], "state:", p["day_state"],
          SOURCE_LABEL.get(p["day_state"], ""))
    if p["day_state"] == "stale":
        if p.get("empty_since"):
            print("STALE_LEDGER 源表自 %s 起未更新（台账截至 %s）" % (p["empty_since"], p["day_label"]))
        else:
            print("STALE_LEDGER 台账截至 %s，落后今天 %d 天（非昨天，疑似源表停更）"
                  % (p["day_label"], p["stale_days"]))
    if args.dry_run:
        # 完整卡片 JSON 落盘，避免控制台截断，方便复核。
        dump = os.path.join(tempfile.gettempdir(), "card_dryrun.json")
        with open(dump, "w", encoding="utf-8") as f:
            json.dump(p["card_json"], f, ensure_ascii=False, indent=2)
        print("card_json:", dump)
    r = send(cfg, p["card_json"], args.dry_run, to=args.to)
    print("exit:", r.returncode)
    print(r.stdout[-1500:])
    if r.returncode != 0:
        print(r.stderr[-1500:])
        sys.exit(r.returncode)


if __name__ == "__main__":
    main()
