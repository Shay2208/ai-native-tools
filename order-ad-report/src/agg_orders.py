# -*- coding: utf-8 -*-
"""纯函数聚合层：orders 行 -> 按天汇总（Q1/Q2 拍板口径）。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

TZ = timezone(timedelta(hours=8))  # UTC+8


def parse_order_time(text):
    """K列下单时间，文本 '2026-12-02 08:57:13'。非法返回 None。"""
    if text is None:
        return None
    t = str(text).strip()
    if not t:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=TZ)
        except ValueError:
            continue
    return None


def to_amount(text):
    """金额转两位小数 Decimal；非法/空返回 None。"""
    if text is None:
        return None
    s = str(text).strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


EXCLUDED_STATUS = ("未支付", "已退款")
REFUND_STATUS = "已退款"


def agg_orders(rows, day=None):
    """rows: [{order_time,total_price,actual_pay,order_status}, ...] 字符串原值。
    day: 'YYYY-MM-DD'；给 day 时只算那一天，不给时按全部行按天聚合。
    返回 {date: {...}} 或单日 dict（day 给定时）。
    """
    per_day = {}
    for r in rows:
        dt = parse_order_time(r.get("order_time"))
        if dt is None:
            continue
        d = dt.strftime("%Y-%m-%d")
        if day is not None and d != day:
            continue
        bucket = per_day.setdefault(
            d,
            {
                "date": d,
                "order_amount": Decimal("0.00"),
                "total_price_sum": Decimal("0.00"),
                "refund_amount": Decimal("0.00"),
                "order_rows": 0,
                "excluded_rows": 0,
                "defect_rows": 0,
            },
        )
        status = str(r.get("order_status") or "").strip()
        pay = to_amount(r.get("actual_pay"))
        total = to_amount(r.get("total_price"))
        if pay is None and status not in EXCLUDED_STATUS:
            bucket["defect_rows"] += 1
            continue
        if status in EXCLUDED_STATUS:
            bucket["excluded_rows"] += 1
            if status == REFUND_STATUS:
                bucket["refund_amount"] += pay if pay is not None else Decimal("0.00")
            continue
        bucket["order_rows"] += 1
        bucket["order_amount"] += pay if pay is not None else Decimal("0.00")
        bucket["total_price_sum"] += total if total is not None else Decimal("0.00")
    for b in per_day.values():
        b["order_amount"] = b["order_amount"].quantize(Decimal("0.01"))
        b["total_price_sum"] = b["total_price_sum"].quantize(Decimal("0.01"))
        b["refund_amount"] = b["refund_amount"].quantize(Decimal("0.01"))
    if day is not None:
        return per_day.get(
            day,
            {
                "date": day,
                "order_amount": Decimal("0.00"),
                "total_price_sum": Decimal("0.00"),
                "refund_amount": Decimal("0.00"),
                "order_rows": 0,
                "excluded_rows": 0,
                "defect_rows": 0,
            },
        )
    return dict(sorted(per_day.items()))


def data_fingerprint(raw_text: str) -> str:
    """用拉到的原始内容做表版本指纹（同一份数据重跑一致）。"""
    return hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:12]
