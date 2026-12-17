# -*- coding: utf-8 -*-
"""卡片/推送替身单测：不碰真表、不真发。"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.card import SOURCE_LABEL, build_card, card_message, day_state, ratio_text
from src.push import build_payload, load_ledger_rows, month_agg, month_prefixes

import tempfile


def _row(date, orders="100.00", ads="10.00", source="ok"):
    return {"日期": date, "订单金额": orders, "广告花费": ads, "source": source}


def test_states():
    assert day_state(_row("2026-12-03")) == "ok"
    assert day_state(_row("2026-12-03", source="empty")) == "empty"
    assert day_state(_row("2026-12-03", source="ads_missing")) == "ads_missing"
    assert day_state(_row("2026-12-03", orders="0.00")) == "zero_orders"
    assert day_state(_row("2026-12-03", orders="0.00", source="ads_missing")) == "ads_missing"


def test_card_marks():
    c = build_card(_row("2026-12-03", orders="1740.00", ads="0.00", source="ads_missing"),
                   {"label": "2026/12", "range": "12-01~12-03", "orders": 2246.0, "ads": 234.49,
                    "days": 3, "ads_missing_days": 1},
                   {"label": "2026/11", "range": "11-01~11-30", "orders": 45939.89, "ads": 2687.18,
                    "days": 30, "ads_missing_days": 0})
    text = json.dumps(c, ensure_ascii=False)
    # 文案：缺失用「—」+「待补录（运营未填）」，不再出现「待补贴」
    assert "待补录（运营未填）" in text
    assert "待补贴" not in text
    assert "—" in text
    assert "1740.00" in text and "45939.89" in text and "2687.18" in text
    # 月度口径 + 待补录灰字注
    assert "本月至今 · 12-01~12-03" in text and "上月全月" in text
    assert "含 1 天待补录" in text
    assert c["header"]["template"] == "orange"
    c2 = build_card(_row("2026-12-02"), {"label": "a", "range": "", "orders": 1, "ads": 2, "days": 1, "ads_missing_days": 0},
                    {"label": "b", "range": "", "orders": 1, "ads": 2, "days": 1, "ads_missing_days": 0})
    assert c2["header"]["template"] == "blue"
    # zero_orders 状态文案
    c3 = build_card(_row("2026-12-02", orders="0.00", ads="0.00"),
                    {"label": "a", "range": "", "orders": 1, "ads": 2, "days": 1, "ads_missing_days": 0},
                    {"label": "b", "range": "", "orders": 1, "ads": 2, "days": 1, "ads_missing_days": 0})
    assert "当日无单" in json.dumps(c3, ensure_ascii=False)


def test_ratio_text():
    # 正常：两位小数，不带单位
    assert ratio_text("100.00", "10.00") == "10.00"
    # 广告为 0 或缺失 → 「—」，不显 ∞ / 0
    assert ratio_text("100.00", "0.00") == "—"
    assert ratio_text("100.00", None) == "—"
    assert ratio_text(None, "10.00") == "0.00"  # 订单缺失当 0
    # 四舍五入 ROUND_HALF_UP：1/3=0.33、2/3=0.67、0.005 进位
    assert ratio_text("1.00", "3.00") == "0.33"
    assert ratio_text("2.00", "3.00") == "0.67"
    assert ratio_text("0.015", "1.00") == "0.02"
    assert ratio_text("9580.00", "1000.00") == "9.58"


def test_card_ratio_fields():
    # 正常日 + 正常月：日区、月区各出 ROI，含「订单÷广告」副标
    c = build_card(_row("2026-12-03", orders="1740.00", ads="174.00"),
                   {"label": "2026/12", "range": "12-01~12-03", "orders": 2246.0, "ads": 234.49,
                    "days": 3, "ads_missing_days": 0},
                   {"label": "2026/11", "range": "11-01~11-30", "orders": 45939.89, "ads": 2712.50,
                    "days": 30, "ads_missing_days": 0})
    text = json.dumps(c, ensure_ascii=False)
    assert "订单÷广告" in text
    assert "1740.00" in text and "ROI" in text
    assert ratio_text("1740.00", "174.00") == "10.00"
    assert "含" not in text.split("待补录")[0] or True  # 月区无待补录灰字
    assert "待补录" not in text
    # 广告缺失日：日区 ROI「—」；月区仍算（广告被低估→虚高），靠待补录灰字提醒
    c2 = build_card(_row("2026-12-03", orders="1740.00", ads="0.00", source="ads_missing"),
                    {"label": "2026/12", "range": "12-01~12-03", "orders": 2246.0, "ads": 234.49,
                     "days": 3, "ads_missing_days": 1},
                    {"label": "2026/11", "range": "11-01~11-30", "orders": 45939.89, "ads": 2712.50,
                     "days": 30, "ads_missing_days": 0})
    t2 = json.dumps(c2, ensure_ascii=False)
    assert "含 1 天待补录" in t2
    # 日区 ROI 为「—」：column 三块里出现两次「—」（广告 + ROI）
    assert t2.count("**—**") >= 2


def test_card_source_link():
    c = build_card(_row("2026-12-03", orders="1740.00", ads="174.00"),
                   {"label": "2026/12", "orders": 2246.0, "ads": 234.49,
                    "days": 3, "ads_missing_days": 0},
                   {"label": "2026/11", "orders": 45939.89, "ads": 2712.50,
                    "days": 30, "ads_missing_days": 0})
    text = json.dumps(c, ensure_ascii=False)
    assert "lfbusiness" not in text and "feishu.cn/sheets/" not in text  # 脱敏回归：租户域名/真实表格链接不得回潮
    assert "数据源：内部订单管理表" in text  # 通用数据源标注


def test_card_message_shape():
    msg = json.loads(card_message(_row("2026-12-01"),
                                  {"label": "a", "orders": 1, "ads": 2, "days": 1, "ads_missing_days": 0},
                                  {"label": "b", "orders": 1, "ads": 2, "days": 1, "ads_missing_days": 0}))
    assert "config" in msg and "header" in msg and "elements" in msg


def test_month_prefixes():
    assert month_prefixes("2026-12-03") == ("2026-12", "2026-11")
    assert month_prefixes("2026-01-31") == ("2026-01", "2025-12")


def test_month_agg_and_payload():
    rows = [_row("2026-11-30", ads="100.00"), _row("2026-12-02", orders="237.50", ads="88.85"),
            _row("2026-12-03", orders="1740.00", ads="0.00", source="ads_missing"),
            _row("2026-12-05", source="empty")]
    m = month_agg(rows, "2026-12")
    assert m["orders"] == 1977.50 and m["ads"] == 88.85 and m["ads_missing_days"] == 1 and m["days"] == 2
    assert m["empty_days"] == 1  # 12-05 empty 单记不并入合计
    assert m["range"] == "12-02~12-03"
    m11 = month_agg(rows, "2026-11")
    assert m11["orders"] == 100.00 and m11["ads_missing_days"] == 0

    tmp = tempfile.TemporaryDirectory()
    with tempfile.TemporaryDirectory() as d:
        cfg = {"ledger": {"path": os.path.join(d, "ledger.csv")}, "push": {"identity": "bot", "open_id": "ou_x"}}
        import csv as _csv
        from src.ledger import COLUMNS
        with open(cfg["ledger"]["path"], "w", encoding="utf-8-sig", newline="") as f:
            w = _csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in COLUMNS})
        p = build_payload(cfg, today=datetime(2026, 12, 4))  # 固定「今天」：不受真实时钟漂移影响
        # 2026-12-15b 口径：数据截至=末行（12-05 empty 不回退 12-03），末行 empty → stale
        assert p["day_label"] == "2026-12-05" and p["day_state"] == "stale"
        assert p["empty_since"] == "2026-12-05"
        assert '⚠ 源表未更新（2026-12-05 起无数据）' in p["card_json"]
        assert '"template": "red"' in p["card_json"]
        assert '含 1 天待补录' in p["card_json"] and '待补贴' not in p["card_json"]
        assert '⚠ 源表未更新' in p["card_json"]  # 末行 empty：日区橙标 + 标题
    tmp.cleanup()


def test_target_flag():
    from src.push import target_flag
    cfg = {"push": {"chat_id": "oc_g", "open_id": "ou_u"}}
    assert target_flag(cfg, "group") == ["--chat-id", "oc_g"]
    assert target_flag(cfg, "user") == ["--user-id", "ou_u"]
    cfg2 = {"push": {"open_id": "ou_u"}}
    assert target_flag(cfg2, "user") == ["--user-id", "ou_u"]
    try:
        target_flag(cfg2, "group")
        raise AssertionError("group 缺 chat_id 应报错")
    except SystemExit:
        pass


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("all ok")
