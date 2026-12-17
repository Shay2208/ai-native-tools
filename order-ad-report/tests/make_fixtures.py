# -*- coding: utf-8 -*-
"""重新生成 tests/fixtures 下的合成样本（全部假数据，确定性输出）。

样本结构与 lark-cli 的 annotated_csv 完全一致（每格带 [row=N] 前缀），
数字为任意合成的基线值，与任何真实业务数据无关；改动基线数字时
需同步更新 test_agg.py 里 RekongTests 的断言。

用法: python tests/make_fixtures.py
"""
import csv
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fixtures")


def annotated(rows2d):
    """把二维网格编成 annotated_csv 文本：每格带 [row=N] 前缀。"""
    buf = io.StringIO()
    w = csv.writer(buf)
    for i, row in enumerate(rows2d, start=1):
        w.writerow(["[row=%d] %s" % (i, c) for c in row])
    return buf.getvalue()


def make_ads():
    """广告页合成样本：40 行 × 19 列，K/L(索引10/11) 为示例活动块。"""
    g = [[""] * 19 for _ in range(40)]
    g[2][10] = "示例活动A（合成）"
    g[3][10], g[3][11] = "日期", "花费(MOP)"
    # 月度基线：10月 1×100.00；11月 5×100.00；12月 4×30.00 → 全期 720.00
    rows = [("2026-10-31", "100.00")]
    rows += [("2026-11-%02d" % d, "100.00") for d in range(1, 6)]
    rows += [("2026-12-%02d" % d, "30.00") for d in range(1, 5)]
    for k, (d, v) in enumerate(rows):
        g[4 + k][10], g[4 + k][11] = d, v
    g[37][0] = "合計（合成样本）720.00"   # 汇总行：应被聚合层忽略
    g[38][0] = "备注：合成占位行"
    return annotated(g)


def make_orders():
    """订单页合成样本：F..K 六列；50 行已支付 ×1000.00 = 全期 50,000.00。"""
    header = ["", "", "", "", "", "总价格", "实际支付", "支付方式", "支付时间", "订单状态", "下单时间"]
    rows = [header]
    dates = (["2026-10-%02d" % d for d in range(2, 32)]   # 10-02..10-31，30 行
             + ["2026-11-%02d" % d for d in range(1, 21)])  # 11-01..11-20，20 行
    for d in dates:
        rows.append(["", "", "", "", "", "1000.00", "1000.00", "示例支付",
                     d + " 10:00", "已支付", d + " 10:00:00"])
    for d in ("2026-12-05", "2026-12-06"):   # 未支付：不进合计
        rows.append(["", "", "", "", "", "800.00", "800.00", "示例支付",
                     d + " 11:00", "未支付", d + " 11:00:00"])
    rows.append(["", "", "", "", "", "850.00", "800.00", "示例支付",
                 "2026-12-07 12:00", "已退款", "2026-12-07 12:00:00"])
    return annotated(rows)


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, text in (("ads_sample.csv", make_ads()), ("orders_sample.csv", make_orders())):
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print(name, "->", len(text.splitlines()), "lines")


if __name__ == "__main__":
    main()
