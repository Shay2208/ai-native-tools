# -*- coding: utf-8 -*-
"""台账层：CSV UTF-8 BOM，一行一天，唯一事实源。只重算最近 N 天（Q2 回填）。"""
from __future__ import annotations

import csv
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from .agg_orders import TZ

COLUMNS = [
    "日期", "订单金额", "总价格合计", "退款额",
    "广告花费", "山姆花费", "鸡蛋花费",
    "明细行数", "剔除明细行数", "defect行数",
    "source", "表版本指纹", "计算时间戳",
]


def ledger_path(cfg):
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cfg["ledger"]["path"])


def load_ledger(cfg):
    path = ledger_path(cfg)
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return {r["日期"]: r for r in csv.DictReader(f)}


def save_ledger(cfg, rows_by_date):
    path = ledger_path(cfg)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ordered = sorted(rows_by_date.values(), key=lambda r: r["日期"])
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(ordered)
    return path


def empty_row(date):
    r = {c: "" for c in COLUMNS}
    r.update({"日期": date, "订单金额": "0.00", "总价格合计": "0.00", "退款额": "0.00",
              "广告花费": "0.00", "山姆花费": "0.00", "鸡蛋花费": "0.00",
              "明细行数": "0", "剔除明细行数": "0", "defect行数": "0"})
    return r


def merge_day(existing, new_row):
    """只覆盖被重算的那天，其余日期保留。"""
    out = dict(existing)
    out[new_row["日期"]] = new_row
    return out


def recent_dates(n):
    """最近 n 个自然日（不含今天，到昨天为止），UTC+8。"""
    today = datetime.now(TZ).date()
    return [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n, 0, -1)]


def build_row(date, orders_day, ads_day, fingerprint):
    r = empty_row(date)
    if orders_day is not None:
        r["订单金额"] = str(orders_day["order_amount"])
        r["总价格合计"] = str(orders_day["total_price_sum"])
        r["退款额"] = str(orders_day["refund_amount"])
        r["明细行数"] = str(orders_day["order_rows"])
        r["剔除明细行数"] = str(orders_day["excluded_rows"])
        r["defect行数"] = str(orders_day["defect_rows"])
    if ads_day is not None:
        r["广告花费"] = str(ads_day["total"])
        r["山姆花费"] = str(ads_day["samuel"])
        r["鸡蛋花费"] = str(ads_day["egg"])
    r["source"] = _source(orders_day, ads_day)
    r["表版本指纹"] = fingerprint
    r["计算时间戳"] = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    return r


def _source(orders_day, ads_day):
    # orders_day=None（订单表该日无数据块）→ 源表未更新，记 empty。
    # 原记 ok 是已知缺口：recent_dates 流程会走到，运营停更时把没填的天当 0/ok，
    # 卡片误报「当日无单 ¥0.00」（W-ORDER-REFRESH 2026-12-15 口径修正）。
    # 用户 12-15 拍板（方案 B）：订单/广告任一有数据块即视为源表已更新。
    if orders_day is None:
        return "orders_missing" if ads_day is not None else "empty"
    if orders_day["order_rows"] == 0 and ads_day is None:
        return "empty"
    if ads_day is None:
        return "ads_missing"
    return "ok"
