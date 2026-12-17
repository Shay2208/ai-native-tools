# -*- coding: utf-8 -*-
"""回归单测（缺陷 D1）：reader 的 `[row=N]` 前缀剥离——
lark-cli 的 annotated_csv 每个字段可能带 [row=N] 前缀，
曾致山姆块漏算。全替身：patch 掉 _csv_text_via_larkcli，不碰真实接口。
"""
import io
import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import reader
from src.agg_ads import agg_ads

SAMUEL = {"date_col": "A", "cost_col": "B", "first_data_row": 7}
EGG = {"date_col": "K", "cost_col": "L", "first_data_row": 4}

ADS_CFG = {
    "spreadsheet_token": "T",
    "sheets": {"orders": "O", "ads": "A"},
    "ads": {"last_row": 40},
}
ORDERS_CFG = {
    "spreadsheet_token": "T",
    "sheets": {"orders": "O", "ads": "A"},
    "orders": {"max_rows": 10, "columns": {
        "total_price": "F", "actual_pay": "G", "pay_method": "H",
        "pay_time": "I", "order_status": "J", "order_time": "K"}},
}


def annotated(rows2d):
    """把二维网格编成 lark-cli annotated_csv 文本：每格带 [row=N] 前缀。"""
    buf = io.StringIO()
    import csv as _csv
    w = _csv.writer(buf)
    for i, row in enumerate(rows2d, start=1):
        w.writerow(["[row=%d] %s" % (i, c) for c in row])
    return buf.getvalue()


class ReaderPrefixTests(unittest.TestCase):
    def _ads_grid(self):
        g = [[""] * 19 for _ in range(40)]
        g[7][0], g[7][1] = "2026-12-01", "8.51"     # 山姆 12-01
        g[8][0], g[8][1] = "2026-12-02", "4.92"     # 山姆 12-02（曾漏算的块）
        g[4][10], g[4][11] = "2026-12-01", "137.13"  # 鸡蛋 12-01
        g[5][10], g[5][11] = "2026-12-02", "83.93"   # 鸡蛋 12-02
        g[38][0], g[38][1] = "合計（山姆）786.23", ""
        return g

    def test_ads_prefix_stripped_no_samuel_block_loss(self):
        text = annotated(self._ads_grid())
        reader._csv_text_via_larkcli = lambda cfg, sid, a1: text
        grid, fp = reader.read_ads(ADS_CFG)
        d = agg_ads(grid, SAMUEL, EGG, 2026)
        # 前缀若未剥离，日期含 "[row=8] " 将解析失败、山姆块整体丢失
        self.assertEqual(d["2026-12-02"]["samuel"], Decimal("4.92"))
        self.assertEqual(d["2026-12-02"]["egg"], Decimal("83.93"))
        self.assertEqual(d["2026-12-02"]["total"], Decimal("88.85"))
        self.assertEqual(d["2026-12-01"]["total"], Decimal("145.64"))

    def test_orders_prefix_stripped(self):
        rows2d = [["", "", "", "", "", "总价格", "实际支付", "支付方式",
                   "支付时间", "订单状态", "下单时间"],
                  ["", "", "", "", "", "100.00", "90.00", "wx",
                   "2026-12-02 08:57", "已支付", "2026-12-02 08:57:13"]]
        text = annotated(rows2d)
        reader._csv_text_via_larkcli = lambda cfg, sid, a1: text
        rows, fp = reader.read_orders(ORDERS_CFG)
        self.assertEqual(rows[0]["actual_pay"], "90.00")
        self.assertEqual(rows[0]["order_status"], "已支付")
        self.assertEqual(rows[0]["order_time"], "2026-12-02 08:57:13")


if __name__ == "__main__":
    unittest.main(verbosity=2)
