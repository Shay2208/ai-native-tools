# -*- coding: utf-8 -*-
"""陈旧熔断与源表停更口径单测（W-ORDER-REFRESH 2026-12-15，含 15b 口径修正）：
①末行落后今天 >1 天 → 红 + 「⚠ 数据未更新」+ stale；②末行 source=empty → 红 +
「⚠ 源表未更新（起点）」+ 主指标「—」+ stale；③末行 zero_orders → 「当日无单 ¥0.00」不误报。
纯内存/临时目录，不碰真表、不真发。"""
import contextlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import csv as _csv
import src.push as push_mod
from src.ledger import COLUMNS
from src.push import build_payload, empty_run_start, is_stale, stale_days


def _row(date, orders="100.00", ads="10.00", source="ok"):
    return {"日期": date, "订单金额": orders, "广告花费": ads, "source": source}


def _mk_cfg(d, rows):
    cfg = {"ledger": {"path": os.path.join(d, "ledger.csv")},
           "push": {"identity": "bot", "open_id": "ou_x"}}
    with open(cfg["ledger"]["path"], "w", encoding="utf-8-sig", newline="") as f:
        w = _csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    return cfg


def test_stale_days_units():
    assert stale_days("2026-12-13", today=datetime(2026, 12, 15)) == 2
    assert stale_days("2026-12-14", today=datetime(2026, 12, 15)) == 1  # 昨天=新鲜
    assert stale_days("2026-12-15", today=datetime(2026, 12, 15)) == 0  # 今天=新鲜
    assert stale_days("2026-12-03", today="2026-12-15") == 12  # ISO 字符串也可


def test_is_stale_both_cases():
    # ① 日期落后：末行 ok 但落后 12 天
    assert is_stale([_row("2026-12-03")], today=datetime(2026, 12, 15)) is True
    # ② 源表停更：末行 empty，哪怕就是昨天
    assert is_stale([_row("2026-12-14", source="empty")], today=datetime(2026, 12, 15)) is True
    # 新鲜：末行 ok 且是昨天
    assert is_stale([_row("2026-12-14")], today=datetime(2026, 12, 15)) is False


def test_empty_run_start():
    rows = [_row("2026-12-10"), _row("2026-12-11", source="empty"),
            _row("2026-12-12", source="empty"), _row("2026-12-13", source="empty")]
    assert empty_run_start(rows) == "2026-12-11"
    assert empty_run_start([_row("2026-12-13")]) is None
    assert empty_run_start([]) is None


def test_fresh_day_no_warning():
    with tempfile.TemporaryDirectory() as d:
        cfg = _mk_cfg(d, [_row("2026-12-13", source="empty"),
                          _row("2026-12-14", orders="326.00", ads="122.17")])
        p = build_payload(cfg, today=datetime(2026, 12, 15))
        assert p["day_label"] == "2026-12-14" and p["day_state"] == "ok"
        card = json.loads(p["card_json"])
        assert card["header"]["template"] != "red"
        assert "⚠" not in card["header"]["title"]["content"]  # 标题干净；月区灰字「源表未更新」属预期


def test_two_days_behind_warns():
    with tempfile.TemporaryDirectory() as d:
        cfg = _mk_cfg(d, [_row("2026-12-03", orders="1740.00", ads="0.00", source="ads_missing"),
                          _row("2026-12-04", orders="3221.00", ads="0.00", source="ads_missing")])
        p = build_payload(cfg, today=datetime(2026, 12, 15))
        assert p["day_label"] == "2026-12-04" and p["day_state"] == "stale"
        assert p["stale_days"] == 11 and p["empty_since"] is None
        card = json.loads(p["card_json"])
        assert card["header"]["template"] == "red"
        assert "⚠ 数据未更新（台账截至 2026-12-04）" in card["header"]["title"]["content"]


def test_last_row_empty_dash_and_stale():
    with tempfile.TemporaryDirectory() as d:
        cfg = _mk_cfg(d, [_row("2026-12-10", orders="3221.00", ads="103.98"),
                          _row("2026-12-14", source="empty")])
        p = build_payload(cfg, today=datetime(2026, 12, 15))
        # 数据截至=末行（不回退 12-10）；末行 empty → stale
        assert p["day_label"] == "2026-12-14" and p["day_state"] == "stale"
        assert p["empty_since"] == "2026-12-14"
        card = json.loads(p["card_json"])
        assert card["header"]["template"] == "red"
        assert "⚠ 源表未更新（2026-12-14 起无数据）" in card["header"]["title"]["content"]
        assert p["card_json"].count("**—**") == 3  # 订单/广告/ROI 主指标全显 —
        assert "含 1 天源表未更新" in p["card_json"]
        assert "待补录" not in p["card_json"]


def test_consecutive_empty_span():
    with tempfile.TemporaryDirectory() as d:
        cfg = _mk_cfg(d, [_row("2026-12-10", orders="31.00", ads="87.33"),
                          _row("2026-12-11", source="empty"),
                          _row("2026-12-12", source="empty"),
                          _row("2026-12-13", source="empty"),
                          _row("2026-12-14", source="empty")])
        p = build_payload(cfg, today=datetime(2026, 12, 15))
        assert p["empty_since"] == "2026-12-11" and p["day_state"] == "stale"
        card = json.loads(p["card_json"])
        assert "⚠ 源表未更新（2026-12-11 起无数据）" in card["header"]["title"]["content"]
        assert "含 4 天源表未更新" in p["card_json"]


def test_zero_orders_not_flagged():
    with tempfile.TemporaryDirectory() as d:
        cfg = _mk_cfg(d, [_row("2026-12-13", source="empty"),
                          _row("2026-12-14", orders="0.00", ads="75.63")])
        p = build_payload(cfg, today=datetime(2026, 12, 15))
        # 源表有 12-14 块但订单 0 → zero_orders；是昨天 → 不误报
        assert p["day_label"] == "2026-12-14" and p["day_state"] == "zero_orders"
        assert p["stale_days"] == 1 and p["empty_since"] is None
        card = json.loads(p["card_json"])
        assert card["header"]["template"] != "red"
        assert "⚠" not in card["header"]["title"]["content"]
        assert "当日无单" in p["card_json"] and "¥0.00" in p["card_json"]
        assert "含 1 天源表未更新" in p["card_json"]  # 月区灰字仍在，日区不误报


def test_main_stdout_stale_guard():
    real_build = push_mod.build_payload
    try:
        push_mod.load_config = lambda: {}
        push_mod.send = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()
        sys.argv = ["push.py", "--dry-run", "--to", "group"]
        push_mod.build_payload = lambda cfg, today=None: {
            "card_json": "{}", "open_id": "ou_x", "day_label": "2026-12-03",
            "day_state": "stale", "stale_days": 12, "empty_since": None}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            push_mod.main()
        assert "STALE_LEDGER 台账截至 2026-12-03，落后今天 12 天" in buf.getvalue()
        push_mod.build_payload = lambda cfg, today=None: {
            "card_json": "{}", "open_id": "ou_x", "day_label": "2026-12-14",
            "day_state": "stale", "stale_days": 1, "empty_since": "2026-12-11"}
        buf1 = io.StringIO()
        with contextlib.redirect_stdout(buf1):
            push_mod.main()
        assert "STALE_LEDGER 源表自 2026-12-11 起未更新" in buf1.getvalue()
        push_mod.build_payload = lambda cfg, today=None: {
            "card_json": "{}", "open_id": "ou_x", "day_label": "2026-12-14",
            "day_state": "ok", "stale_days": 1, "empty_since": None}
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            push_mod.main()
        assert "STALE_LEDGER" not in buf2.getvalue()
    finally:
        push_mod.build_payload = real_build


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("all ok")