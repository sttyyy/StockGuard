# -*- coding: utf-8 -*-
"""拉取 baostock 证券主数据（代码、名称、上市/退市日期、类型、行业），生成 data/meta/security_master.json。
仅运行一次并缓存；用于过滤指数代码、补全证券简称与行业、评估退市/幸存者偏差。"""
import json
import os
import sys
import time
from datetime import datetime

import baostock as bs

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(BASE, "data", "meta")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    t0 = time.time()
    lg = bs.login()
    print("login", lg.error_code, lg.error_msg, flush=True)
    rs = bs.query_stock_basic()
    fields = list(rs.fields)
    basic = []
    while rs.next():
        basic.append(dict(zip(fields, rs.get_row_data())))
    print("basic", len(basic), round(time.time() - t0, 1), flush=True)

    rs2 = bs.query_stock_industry()
    f2 = list(rs2.fields)
    industry = []
    while rs2.next():
        industry.append(dict(zip(f2, rs2.get_row_data())))
    print("industry", len(industry), round(time.time() - t0, 1), flush=True)

    out = {
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "baostock query_stock_basic / query_stock_industry",
        "basic_fields": fields,
        "basic": basic,
        "industry_fields": f2,
        "industry": industry,
    }
    with open(os.path.join(OUT_DIR, "security_master.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print("saved", os.path.join(OUT_DIR, "security_master.json"), flush=True)
    bs.logout()


if __name__ == "__main__":
    main()
