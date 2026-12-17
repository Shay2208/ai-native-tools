# -*- coding: utf-8 -*-
"""纯函数聚合层：广告页行列 -> 按天花费（Q3：山姆+鸡蛋，合计并分列）。"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import datetime

from .agg_orders import TZ, to_amount

_COST_HEADERS = ("花費", "花费", "花費(mop)", "花费(mop)")


def _parse_ad_date(text, year_hint):
    """广告页日期：可能是 '11-03'、'2026-11-03' 等。"""
    if text is None:
        return None
    t = str(text).strip()
    if not t:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m-%d", "%m/%d"):
        try:
            dt = datetime.strptime(t, fmt)
            if dt.year == 1900:
                dt = dt.replace(year=year_hint)
            return dt.replace(tzinfo=TZ)
        except ValueError:
            continue
    return None


def agg_ads(rows, samuel_cfg, egg_cfg, year_hint):
    """rows: 二维字符串表（含表头行，行号从1计）。year_hint 来自 config.ads.year_hint。
    返回 {date: {"samuel": D, "egg": D, "total": D}}，只含至少一边有值的日期。
    """
    out = {}

    def add(day, key, cost):
        if day is None or cost is None:
            return
        b = out.setdefault(day, {"samuel": Decimal("0.00"), "egg": Decimal("0.00")})
        b[key] += cost

    def block(cfg, key):
        # config 里的 first_data_row 是工作表行号（1 基）：行 1 即第 1 行。
        # rows 是 0 基索引，所以数据起点 = first_data_row - 1。
        start = max(int(cfg["first_data_row"]) - 1, 0)
        dcol = ord(cfg["date_col"]) - 65
        ccol = ord(cfg["cost_col"]) - 65
        for i in range(start, len(rows)):
            row = rows[i]
            if dcol >= len(row) or ccol >= len(row):
                continue
            dt = _parse_ad_date(row[dcol], year_hint)
            if dt is None:
                # 数据块结束（合计行日期为空或'合計'）
                head = str(row[dcol] or "").strip()
                if head and not head.startswith("合計"):
                    continue
                continue
            add(dt.strftime("%Y-%m-%d"), key, to_amount(row[ccol]))

    block(samuel_cfg, "samuel")
    block(egg_cfg, "egg")
    return {
        d: {
            "samuel": v["samuel"].quantize(Decimal("0.01")),
            "egg": v["egg"].quantize(Decimal("0.01")),
            "total": (v["samuel"] + v["egg"]).quantize(Decimal("0.01")),
        }
        for d, v in sorted(out.items())
    }
