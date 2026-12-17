# -*- coding: utf-8 -*-
"""单测：全替身固定样本，不碰真实飞书接口（判定表 A11）。"""
import csv
import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agg_ads import agg_ads
from src.agg_orders import agg_orders, parse_order_time, to_amount, data_fingerprint
from src.ledger import build_row, merge_day
from src.reader import parse_ads_text, parse_orders_text

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

# 与 config.json 一致：first_data_row 为工作表行号（1 基）
SAMUEL = {"date_col": "A", "cost_col": "B", "first_data_row": 8}   # 工作表行号 1 基（表头在第7行）
EGG = {"date_col": "K", "cost_col": "L", "first_data_row": 5}      # 工作表行号 1 基（表头在第4行）

UNPAID = "未支付"


def base_row(**kw):
    r = {"total_price": "100.00", "actual_pay": "90.00",
         "order_status": "已支付", "order_time": "2026-12-02 08:57:13"}
    r.update(kw)
    return r


def ads_grid(pairs):
    """pairs: [(date_text, amount, row_index0, date_col0, cost_col0)]"""
    g = [[""] * 19 for _ in range(40)]
    for date, amt, ri, dc, cc in pairs:
        g[ri][dc] = date
        g[ri][cc] = amt
    return g


class AggOrdersTests(unittest.TestCase):
    def test_parse_text_time(self):
        self.assertEqual(parse_order_time("2026-12-02 08:57:13").strftime("%Y-%m-%d"), "2026-12-02")

    def test_parse_slash_time(self):
        self.assertEqual(parse_order_time("2026/12/2 8:57").strftime("%Y-%m-%d"), "2026-12-02")

    def test_parse_empty_or_bad(self):
        self.assertIsNone(parse_order_time(""))
        self.assertIsNone(parse_order_time(None))
        self.assertIsNone(parse_order_time("not a date"))

    def test_amount_decimal_two(self):
        self.assertEqual(to_amount("90.5"), Decimal("90.50"))
        self.assertEqual(to_amount("1,234.5"), Decimal("1234.50"))
        self.assertEqual(to_amount(""), None)
        self.assertEqual(to_amount("abc"), None)

    def test_normal_row_counts(self):
        d = agg_orders([base_row()])
        self.assertEqual(d["2026-12-02"]["order_amount"], Decimal("90.00"))
        self.assertEqual(d["2026-12-02"]["order_rows"], 1)
        self.assertEqual(d["2026-12-02"]["excluded_rows"], 0)

    def test_unpaid_excluded(self):
        d = agg_orders([base_row(order_status=UNPAID)])
        day = d["2026-12-02"]
        self.assertEqual(day["order_rows"], 0)
        self.assertEqual(day["order_amount"], Decimal("0.00"))
        self.assertEqual(day["excluded_rows"], 1)

    def test_refunded_excluded_and_refund_amount(self):
        d = agg_orders([base_row(order_status="已退款")])
        day = d["2026-12-02"]
        self.assertEqual(day["order_rows"], 0)
        self.assertEqual(day["excluded_rows"], 1)
        self.assertEqual(day["refund_amount"], Decimal("90.00"))

    def test_bad_amount_counts_defect_only_when_active(self):
        rows = [base_row(actual_pay=""), base_row(actual_pay="abc"), base_row(order_time=None)]
        d = agg_orders(rows)
        # 缺金额的已支付行计 defect；缺时间的行整行跳过不计任何桶
        self.assertEqual(d["2026-12-02"]["defect_rows"], 2)
        self.assertEqual(d["2026-12-02"]["order_rows"], 0)

    def test_defect_row_counted(self):
        d = agg_orders([base_row(actual_pay="abc")])
        self.assertEqual(d["2026-12-02"]["defect_rows"], 1)

    def test_cross_month_split(self):
        d = agg_orders([
            base_row(order_time="2026-11-30 23:59:59"),
            base_row(order_time="2026-12-01 00:00:01"),
        ])
        self.assertIn("2026-11-30", d)
        self.assertIn("2026-12-01", d)

    def test_single_day_filter(self):
        d = agg_orders([base_row(), base_row(order_time="2026-12-01 10:00:00")], day="2026-12-02")
        self.assertEqual(d["order_rows"], 1)

    def test_refund_amount_from_refunded_rows(self):
        d = agg_orders([
            base_row(),
            base_row(order_status="已退款", total_price="50.00", actual_pay="45.00"),
        ])
        day = d["2026-12-02"]
        self.assertEqual(day["refund_amount"], Decimal("45.00"))
        self.assertEqual(day["excluded_rows"], 1)
        self.assertEqual(day["order_amount"], Decimal("90.00"))
        self.assertEqual(day["total_price_sum"], Decimal("100.00"))

    def test_fingerprint_stable(self):
        self.assertEqual(data_fingerprint("x"), data_fingerprint("x"))
        self.assertEqual(len(data_fingerprint("x")), 12)


class AggAdsTests(unittest.TestCase):
    def test_two_blocks(self):
        g = ads_grid([
            ("2026-12-01", "10.00", 7, 0, 1),
            ("2026-12-02", "4.92", 8, 0, 1),
            ("2026-12-01", "20.00", 4, 10, 11),
            ("2026-12-02", "83.93", 5, 10, 11),
        ])
        d = agg_ads(g, SAMUEL, EGG, 2026)
        self.assertEqual(d["2026-12-02"]["total"], Decimal("88.85"))
        self.assertEqual(d["2026-12-02"]["samuel"], Decimal("4.92"))
        self.assertEqual(d["2026-12-02"]["egg"], Decimal("83.93"))

    def test_mmdd_gets_year_hint(self):
        g = ads_grid([
            ("2026-12-01", "10.00", 7, 0, 1),
            ("12-02", "5.00", 8, 0, 1),
        ])
        d = agg_ads(g, SAMUEL, EGG, 2026)
        self.assertIn("2026-12-02", d)

    def test_bad_amount_ignored(self):
        g = ads_grid([("2026-12-02", "abc", 7, 0, 1)])
        d = agg_ads(g, SAMUEL, EGG, 2026)
        self.assertNotIn("2026-12-02", d)

    def test_first_block_row_not_dropped(self):
        """回归：块首行（表头行下一行）的数据不能被当表头跳过。
        鸡蛋块表头在第4行（1基），数据从第5行起；2026-10-31 那行 77.96 曾被 0 基 off-by-one 吞掉。
        """
        g = ads_grid([
            ("2026-10-31", "77.96", 4, 10, 11),   # grid 索引4 = 工作表第5行 = first_data_row
            ("2026-11-01", "12.00", 5, 10, 11),
        ])
        d = agg_ads(g, SAMUEL, EGG, 2026)
        self.assertEqual(d["2026-10-31"]["egg"], Decimal("77.96"))
        self.assertEqual(d["2026-11-01"]["egg"], Decimal("12.00"))

    def test_samuel_first_row_not_dropped(self):
        """山姆块表头在第7行（1基），first_data_row=8 → grid 索引7 必须参与。"""
        g = ads_grid([("2026-11-03", "25.32", 7, 0, 1)])
        d = agg_ads(g, SAMUEL, EGG, 2026)
        self.assertEqual(d["2026-11-03"]["samuel"], Decimal("25.32"))

    def test_summary_and_junk_rows_ignored(self):
        g = ads_grid([
            ("合計", "999", 38, 0, 1),
            ("备注xx", "", 39, 0, 1),
            ("2026-12-02", "3.00", 7, 0, 1),
        ])
        d = agg_ads(g, SAMUEL, EGG, 2026)
        self.assertEqual(d["2026-12-02"]["total"], Decimal("3.00"))


class LedgerTests(unittest.TestCase):
    def test_build_row_ok(self):
        od = {"order_amount": Decimal("237.50"), "total_price_sum": Decimal("250.00"),
              "refund_amount": Decimal("0.00"), "order_rows": 6, "excluded_rows": 0, "defect_rows": 0}
        ad = {"total": Decimal("88.85"), "samuel": Decimal("4.92"), "egg": Decimal("83.93")}
        r = build_row("2026-12-02", od, ad, "fp1234567890")
        self.assertEqual(r["订单金额"], "237.50")
        self.assertEqual(r["广告花费"], "88.85")
        self.assertEqual(r["source"], "ok")

    def test_source_ads_missing(self):
        od = {"order_amount": Decimal("10.00"), "total_price_sum": Decimal("10.00"),
              "refund_amount": Decimal("0.00"), "order_rows": 1, "excluded_rows": 0, "defect_rows": 0}
        self.assertEqual(build_row("2026-12-02", od, None, "fp")["source"], "ads_missing")

    def test_source_empty_day(self):
        od = {"order_amount": Decimal("0.00"), "total_price_sum": Decimal("0.00"),
              "refund_amount": Decimal("0.00"), "order_rows": 0, "excluded_rows": 0, "defect_rows": 0}
        self.assertEqual(build_row("2026-12-02", od, None, "fp")["source"], "empty")

    def test_merge_keeps_other_days(self):
        a = {"2026-12-01": {"日期": "2026-12-01"}}
        b = merge_day(a, {"日期": "2026-12-02"})
        self.assertIn("2026-12-01", b)
        self.assertIn("2026-12-02", b)


class RekongTests(unittest.TestCase):
    """勾稽断言：固定样本替身（真实表一次性导出的 fixtures），运行时不碰真实飞书接口。

    基线：合成样本（由 tests/make_fixtures.py 重新生成），广告全期合计 720.00；订单全期合计 50,000.00。
    """

    def _load(self, name):
        with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
            return f.read()

    def test_ads_full_period_total(self):
        grid = parse_ads_text(self._load("ads_sample.csv"))
        d = agg_ads(grid, SAMUEL, EGG, 2026)
        total = sum((v["total"] for v in d.values()), Decimal("0.00"))
        self.assertEqual(total, Decimal("720.00"))

    def test_ads_month_split(self):
        grid = parse_ads_text(self._load("ads_sample.csv"))
        d = agg_ads(grid, SAMUEL, EGG, 2026)
        by_month = {}
        for day, v in d.items():
            by_month[day[:7]] = by_month.get(day[:7], Decimal("0.00")) + v["total"]
        self.assertEqual(by_month.get("2026-10"), Decimal("100.00"))
        self.assertEqual(by_month.get("2026-11"), Decimal("500.00"))
        self.assertEqual(by_month.get("2026-12"), Decimal("120.00"))

    def test_orders_full_period_total(self):
        rows = parse_orders_text(self._load("orders_sample.csv"))
        d = agg_orders(rows)
        total = sum((v["order_amount"] for v in d.values()), Decimal("0.00"))
        self.assertEqual(total, Decimal("50000.00"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
