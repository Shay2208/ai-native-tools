# -*- coding: utf-8 -*-
"""读表层：lark-cli（用户身份，只读）/ 未来机器人身份的开关。
凭据不在此层出现：lark-cli 自己管 token，代码、日志、台账均不含任何密钥。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import tempfile


def _run(cmd, timeout=90):
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    out = p.stdout.decode("utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError("reader failed rc=%s err=%s" % (p.returncode, p.stderr.decode("utf-8", errors="replace")[:300]))
    return out


def _parse_lark_json(out: str):
    """lark-cli 输出可能带 _notice 等前缀，取最后一个 JSON 对象。"""
    s = out.strip()
    start = s.rfind("\n{")
    if start == -1:
        start = 0 if s.startswith("{") else s.find("{")
    return json.loads(s[start:])


def _csv_text_via_larkcli(cfg, sheet_id, a1_range=None):
    """a1_range=None 读整表（接口裁到实际网格边界），用于不受行数上限约束的读取。"""
    with tempfile.TemporaryDirectory(prefix="larkcsv_") as td:
        out_path = os.path.join(td, "sheet.csv")
        cmd = [
            cfg["reader"]["command"], "sheets", "+csv-get",
            "--spreadsheet-token", cfg["spreadsheet_token"],
            "--sheet-id", sheet_id,
            "--output-path", out_path,
        ]
        if a1_range is not None:
            cmd += ["--range", a1_range]
        out = _run(cmd)
        data = _parse_lark_json(out)
        if not data.get("ok"):
            raise RuntimeError("lark-cli not ok: %s" % str(data)[:300])
        if data.get("truncated"):
            raise RuntimeError("sheet %s read truncated: %s" % (sheet_id, str(data)[:300]))
        with open(out_path, "r", encoding="utf-8", errors="replace") as f:
            payload = _parse_lark_json(f.read())
        return payload["annotated_csv"]


_ROW_PREFIX = re.compile(r"\[row=\d+\]\s*")
# 远大于任何实际表行数；接口按实际网格边界裁剪，只用来保留列限定。
_ROW_CAP = 100000


def parse_orders_text(text):
    """annotated_csv 文本 -> [{total_price,actual_pay,order_status,order_time}]（纯函数，供单测替身）。"""
    rows = []
    for rec in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        clean = {}
        for k, v in rec.items():
            if k is None:
                continue
            k = _ROW_PREFIX.sub("", k).strip()
            clean[k] = _ROW_PREFIX.sub("", v).strip() if isinstance(v, str) else v
        rows.append(
            {
                "total_price": clean.get("总价格"),
                "actual_pay": clean.get("实际支付"),
                "order_status": clean.get("订单状态"),
                "order_time": clean.get("下单时间"),
            }
        )
    return rows


def parse_ads_text(text):
    """annotated_csv 文本 -> 二维字符串表（纯函数，供单测替身）。"""
    return [
        [_ROW_PREFIX.sub("", c).strip() for c in row]
        for row in csv.reader(io.StringIO(text.lstrip("\ufeff")))
    ]


def read_orders(cfg):
    """只读非隐私列：F..K（总价格/实际支付/支付方式/支付时间/订单状态/下单时间）。
    返回 (rows, fingerprint)。rows: [{order_time,total_price,actual_pay,order_status}]。
    """
    o = cfg["orders"]["columns"]
    # 行上限只用于限列（F..K 非隐私列）；行数交给接口裁到实际边界，不再读 cfg max_rows
    # （2026-12-15 教训：写死上限把运营追加的行截掉，误判「源表无数据」）。
    a1 = f"{o['total_price']}1:{o['order_time']}{_ROW_CAP}"
    text = _csv_text_via_larkcli(cfg, cfg["sheets"]["orders"], a1)
    return parse_orders_text(text), text


def read_ads(cfg):
    """广告页整表（不传 range，接口裁到实际网格边界），返回 (二维rows, fingerprint)。
    不再读 cfg ads.last_row：2026-12-15 写死 45 行把运营追加的行截掉，误判「源表无数据」。"""
    text = _csv_text_via_larkcli(cfg, cfg["sheets"]["ads"], None)
    return parse_ads_text(text), text


def read_identity(cfg) -> str:
    return cfg["reader"].get("identity", "user")
