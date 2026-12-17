# -*- coding: utf-8 -*-
"""卡片构建（纯函数，无 IO）：台账 → 飞书 interactive 卡片 JSON。
状态区分（明示，不静默当 0），文案统一无歧义：
  ok              → 无标签
  ads_missing     → 广告数字显示「—」+ 橙色标签「待补录（运营未填）」
  zero_orders     → 订单标签「当日无单」
  empty           → 「表未更新」（数据源当天还没贴数据；日区会跳过该天）
月度广告含缺失天时加灰字「含 N 天待补录」。台账逻辑不动（仍 0 + source=ads_missing）。
排版：标题区（副标题=数据截至）/ 每日区（订单、广告大数字并排）/ 月度区（本月至今、
上月全月两列并排，各带口径）/ 分割线 / 页脚生成时间。配色≤3：蓝 + 警示橙 + 灰。
"""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime

from .agg_orders import TZ

SOURCE_LABEL = {
    "ok": "",
    "empty": "表未更新",
    "ads_missing": "待补录（运营未填）",
    "orders_missing": "订单缺（运营未填）",
    "zero_orders": "当日无单",
}


def day_state(row):
    """台账一天 → 状态 key。ads_missing 优先于 zero_orders。"""
    s = row.get("source", "")
    if s == "ads_missing":
        return "ads_missing"
    if s == "orders_missing":
        return "orders_missing"
    if s == "empty":
        return "empty"
    if float(row.get("订单金额") or 0) == 0:
        return "zero_orders"
    return "ok"


def month_state(ads_missing_days):
    return "ads_missing" if ads_missing_days > 0 else "ok"


def _text(t):
    return {"tag": "plain_text", "content": t}


def _md(t):
    return {"tag": "markdown", "content": t}


def _fmt(v):
    return "¥%.2f" % float(v)


def ratio_text(orders, ads):
    """ROI = 订单金额 ÷ 广告花费，ROUND_HALF_UP 两位小数，不带单位。
    广告为 0 或缺失（None）显「—」，不显 ∞ 或 0。订单缺失当 0。"""
    if ads is None or Decimal(str(ads)) == 0:
        return "—"
    q = (Decimal(str(orders or 0)) / Decimal(str(ads))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    return str(q)


def _stat_block(title, value, tag=None):
    """一个大数字块：小标题 + 大数字（+ 可选彩色标签）。"""
    parts = ['<font color="grey">%s</font>\n**%s**' % (title, value)]
    if tag:
        parts.append('\n<font color="orange">%s</font>' % tag)
    return _md("".join(parts))


def _month_block(m, caption):
    """一个月的并排小块：口径标题 + 订单/广告 + 可选待补录灰字。"""
    lines = ['**%s**' % caption,
             '<font color="grey">订单</font> %s' % _fmt(m["orders"]),
             '<font color="grey">广告</font> %s' % _fmt(m["ads"]),
             '<font color="grey">ROI</font> %s' % ratio_text(m["orders"], m["ads"])]
    if m.get("ads_missing_days", 0) > 0:
        lines.append('<font color="grey">含 %d 天待补录</font>' % m["ads_missing_days"])
    if m.get("empty_days", 0) > 0:
        lines.append('<font color="grey">含 %d 天源表未更新</font>' % m["empty_days"])
    return _md("\n".join(lines))


def build_card(day_row, this_month, last_month, generated_at=None):
    """day_row: 一天的台账 dict；this_month/last_month: {'label','range','orders','ads','days','ads_missing_days'}"""
    generated_at = generated_at or datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    st = day_state(day_row)
    day_label = day_row["日期"]

    # 每日区：订单/广告两个大数字并排
    if st == "empty":
        # 源表未更新：主指标显「—」不显假 0，橙标「⚠ 源表未更新」（W-ORDER-REFRESH 2026-12-15）
        day_left = _stat_block("订单", "—")
        day_right = _stat_block("广告", "—", tag="⚠ 源表未更新")
        day_mid = _stat_block("ROI · 订单÷广告", "—")
    else:
        # 广告缺失显示「—」+ 橙标签；订单块缺失显「—」+ 橙标签（广告照显并计入月合计）
        ads_val = "—" if st == "ads_missing" else _fmt(day_row["广告花费"])
        day_tag = SOURCE_LABEL.get(st) or None
        if st == "orders_missing":
            day_left = _stat_block("订单", "—", tag=SOURCE_LABEL["orders_missing"])
            day_right = _stat_block("广告", _fmt(day_row["广告花费"]))
            day_mid = _stat_block("ROI · 订单÷广告", "—")
        else:
            orders_tag = "当日无单" if st == "zero_orders" else None
            day_left = _stat_block("订单", _fmt(day_row["订单金额"]), tag=orders_tag)
            day_right = _stat_block("广告", ads_val, tag=day_tag)
            # ROI：副标「订单 ÷ 广告」避免被看成转化率；广告缺失/为 0 显「—」
            day_ratio = "—" if st == "ads_missing" else ratio_text(day_row["订单金额"], day_row["广告花费"])
            day_mid = _stat_block("ROI · 订单÷广告", day_ratio)

    # 月度区：本月至今 / 上月全月 两列并排，各标口径
    this_caption = "本月至今 · %s" % this_month.get("range", this_month["label"])
    last_caption = "上月全月 · %s" % last_month["label"].replace("2026/", "").replace("2025/", "")
    month_left = _month_block(this_month, this_caption)
    month_right = _month_block(last_month, last_caption)

    elements = [
        {"tag": "note", "elements": [_text("数据截至 %s" % day_label)]},
        {"tag": "hr"},
        {"tag": "column_set", "flex_mode": "bisect", "columns": [
            {"tag": "column", "width": "weighted", "weight": 1, "elements": [day_left]},
            {"tag": "column", "width": "weighted", "weight": 1, "elements": [day_right]},
            {"tag": "column", "width": "weighted", "weight": 1, "elements": [day_mid]},
        ]},
        {"tag": "hr"},
        {"tag": "column_set", "flex_mode": "bisect", "columns": [
            {"tag": "column", "width": "weighted", "weight": 1, "elements": [month_left]},
            {"tag": "column", "width": "weighted", "weight": 1, "elements": [month_right]},
        ]},
        {"tag": "hr"},
        _md("数据源：内部订单管理表（飞书电子表格，连接配置见 config/config.example.json）"),
        {"tag": "note", "elements": [_text("生成时间 %s" % generated_at)]},
    ]

    # 配色：主色蓝；仅在关键警示（广告缺录 / 表未更新）时用橙
    header_color = "orange" if st in ("ads_missing", "orders_missing", "empty") else "blue"
    title = "订单与广告日报"
    if st == "empty":
        title += "（表未更新）"
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": header_color,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": elements,
    }


def card_message(day_row, this_month, last_month, generated_at=None):
    """→ im v1 interactive content：卡片本体 JSON 字符串（不含 msg_type/card 外壳）。"""
    return json.dumps(build_card(day_row, this_month, last_month, generated_at),
                      ensure_ascii=False)
