# -*- coding: utf-8 -*-
"""从 HuggingFace 公开数据集 zcxi/suju（merged_stock.parquet）构建 V2.0 主源行情分片。

输入：
  data/hf/merged_stock.parquet            公开 A 股日线数据（8,327,981 行 / 8,827 证券）
  data/meta/security_master.json          baostock 证券主数据（类型/上市退市日期/简称/行业）
输出：
  data/meta/universe.csv                  2022–2025 A 股股票池（含 2022 后退市；5,351 只）
  data/meta/trading_calendar.csv          交易日历（由 000001 上证指数交易日派生，969 日）
  data/meta/index_collided_codes.csv      HF 数据中与指数代码冲突的股票代码（其行情改由新浪补）
  data/shards_hf/part-XXXXX.csv           主源原始分片（100 只/片，17 列标准 schema）
  data/hf_manifest.json                   切片清单（sha256、行数、日期、覆盖）

重要质量发现：
  HF 数据集中 000xxx 段的若干代码（000001 上证指数、000002 上证A指、000016 上证50 等 26 个）
  实际为指数序列，与深市股票代码冲突。本项目按“000xxx 且中位收盘价 > 500 元”识别并剔除这些
  “指数冲突行”，对应股票（平安银行、万科A 等）的行情改由新浪辅源补齐（标记 SINGLE）。
"""
import csv
import hashlib
import json
import os
import sys
from datetime import datetime

import pandas as pd

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HF = os.path.join(BASE, "data", "hf", "merged_stock.parquet")
META = os.path.join(BASE, "data", "meta", "security_master.json")
OUT_SHARDS = os.path.join(BASE, "data", "shards_hf")
OUT_META = os.path.join(BASE, "data", "meta")
os.makedirs(OUT_SHARDS, exist_ok=True)

START = "2022-01-01"
END = "2025-12-31"

CSV_HEADER = ["source", "trade_date", "sec_code", "sec_name", "industry", "board",
              "open", "high", "low", "close", "pre_close", "pct_chg",
              "volume", "amount", "tradestatus", "batch_id", "fetched_at"]


def board_of(code):
    if code.startswith(("600", "601", "603", "605")):
        return "SH_MAIN"
    if code.startswith("688"):
        return "SH_STAR"
    if code.startswith(("000", "001", "002", "003")):
        return "SZ_MAIN"
    if code.startswith(("300", "301")):
        return "SZ_CHINEXT"
    return "OTHER"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    m = json.load(open(META, encoding="utf-8"))
    basic = m["basic"]
    ind_map = {}
    for it in m["industry"]:
        code = it.get("code", "")
        if code.startswith(("sh.", "sz.")):
            ind_map[code.split(".")[1]] = it.get("industry", "") or ""

    # ---- 股票池：type=1 股票，2022–2025 期间有交易可能（含 2022 后退市）----
    uni = []
    for b in basic:
        if b.get("type") != "1":
            continue
        pref, code = b["code"].split(".")
        ipo = b.get("ipoDate", "") or ""
        out = b.get("outDate", "") or ""
        if ipo and ipo > END:
            continue
        if b.get("status") == "0" and out and out < START:
            continue
        name = b.get("code_name", "") or ""
        uni.append({
            "sec_code": code,
            "sec_name": name,
            "industry": ind_map.get(code, ""),
            "board": board_of(code),
            "ipoDate": ipo,
            "outDate": out,
            "status_at_fetch": b.get("status", ""),
            "is_st": 1 if ("ST" in name.upper()) else 0,
            "exchange": "SH" if pref == "sh" else "SZ",
        })
    uni = sorted(uni, key=lambda x: x["sec_code"])
    uni_codes = set(u["sec_code"] for u in uni)
    print("universe:", len(uni), "listed:", sum(1 for u in uni if u["status_at_fetch"] == "1"),
          "delisted:", sum(1 for u in uni if u["status_at_fetch"] == "0"), flush=True)

    # ---- 读 HF 数据、过滤到窗口 ----
    df = pd.read_parquet(HF, columns=["Date", "Open", "High", "Low", "Close", "Amount", "Vol", "StockCode"])
    df["sec_code"] = df["StockCode"].astype(str).str.zfill(6)
    df["trade_date"] = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")
    df = df[(df["trade_date"] >= START) & (df["trade_date"] <= END)]
    print("window rows all securities:", len(df), flush=True)

    # ---- 交易日历：HF 的 000001 为上证指数（Close 3000+），以其交易日作为日历 ----
    cal = sorted(df.loc[df["sec_code"] == "000001", "trade_date"].drop_duplicates().tolist())
    print("calendar days:", len(cal), cal[0] if cal else None, cal[-1] if cal else None, flush=True)

    df = df[df["sec_code"].isin(uni_codes)].copy()
    print("window rows in universe (raw):", len(df), "codes:", df["sec_code"].nunique(), flush=True)

    # ---- 识别指数代码冲突行：000xxx 中位收盘价 > 500 元 → 指数序列，不是股票 ----
    med = df.groupby("sec_code")["Close"].median()
    collided = sorted([c for c, v in med.items() if c.startswith("000") and v > 500])
    print("index-collided codes:", len(collided), collided, flush=True)
    with open(os.path.join(OUT_META, "index_collided_codes.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sec_code", "median_close", "handling"])
        for c in collided:
            w.writerow([c, round(float(med[c]), 2), "HF 行剔除（实为指数）；该股票行情由新浪源补齐"])
    if collided:
        df = df[~df["sec_code"].isin(collided)].copy()

    # ---- 统计（剔除指数冲突后的可信主源原始行）----
    stats = {
        "window_rows_raw": int(len(df)),
        "window_codes": int(df["sec_code"].nunique()),
        "zero_volume_rows": int((df["Vol"] == 0).sum()),
        "bad_ohlc_rows": int(((df["High"] < df["Low"]) |
                              (df["High"] < df[["Open", "Close"]].max(axis=1)) |
                              (df["Low"] > df[["Open", "Close"]].min(axis=1))).sum()),
        "nonpositive_price_rows": int((df[["Open", "High", "Low", "Close"]] <= 0).any(axis=1).sum()),
        "null_rows": int(df[["Open", "High", "Low", "Close", "Amount", "Vol"]].isna().any(axis=1).sum()),
        "duplicated_code_date": int(df.duplicated(subset=["sec_code", "trade_date"]).sum()),
        "date_min": str(df["trade_date"].min()),
        "date_max": str(df["trade_date"].max()),
        "rows_by_year": {str(k): int(v) for k, v in df["trade_date"].str[:4].value_counts().sort_index().items()},
    }
    print(json.dumps(stats, ensure_ascii=False), flush=True)

    cnt = df.groupby("sec_code").size().to_dict()
    for u in uni:
        u["hf_rows"] = int(cnt.get(u["sec_code"], 0))
        u["has_hf"] = 1 if u["hf_rows"] > 0 else 0
    missing = [u["sec_code"] for u in uni if u["has_hf"] == 0]
    print("universe with HF rows:", sum(u["has_hf"] for u in uni), "missing:", len(missing), missing[:20], flush=True)

    # ---- 写 universe.csv ----
    ucols = ["sec_code", "sec_name", "industry", "board", "exchange", "ipoDate", "outDate",
             "status_at_fetch", "is_st", "hf_rows", "has_hf"]
    with open(os.path.join(OUT_META, "universe.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ucols)
        w.writeheader()
        for u in uni:
            w.writerow({k: u.get(k, "") for k in ucols})

    # ---- 写交易日历 ----
    with open(os.path.join(OUT_META, "trading_calendar.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["trade_date", "seq"])
        for i, d in enumerate(cal, 1):
            w.writerow([d, i])

    # ---- 写 HF 原始分片 (100 只/片) ----
    umap = {u["sec_code"]: u for u in uni}
    df = df.sort_values(["sec_code", "trade_date"]).reset_index(drop=True)
    fetched_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    codes = sorted(df["sec_code"].unique().tolist())
    shard_size = 100
    shards = []
    for si in range(0, len(codes), shard_size):
        scodes = codes[si:si + shard_size]
        part = df[df["sec_code"].isin(scodes)]
        fname = "part-%05d.csv" % (si // shard_size + 1)
        fpath = os.path.join(OUT_SHARDS, fname)
        with open(fpath, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(CSV_HEADER)
            for r in part.itertuples(index=False):
                u = umap[r.sec_code]
                ts = "1" if r.Vol > 0 else "0"
                w.writerow(["SRC_HF", r.trade_date, r.sec_code, u["sec_name"], u["industry"], u["board"],
                            "%.4f" % r.Open, "%.4f" % r.High, "%.4f" % r.Low, "%.4f" % r.Close,
                            "", "", int(r.Vol), "%.2f" % r.Amount, ts,
                            (si // shard_size + 1), fetched_at])
        shards.append({
            "file": fname, "stocks": len(scodes), "rows": int(len(part)),
            "bytes": os.path.getsize(fpath), "sha256": sha256_file(fpath),
            "date_min": str(part["trade_date"].min()), "date_max": str(part["trade_date"].max()),
        })
    print("shards written:", len(shards), "rows:", len(df), flush=True)

    manifest = {
        "dataset": "zcxi/suju merged_stock.parquet",
        "source_url": "https://huggingface.co/datasets/zcxi/suju",
        "license": "CC-BY-4.0",
        "dataset_downloaded_at": "2026-12-19 02:50 (Asia/Shanghai)",
        "hf_file_bytes": os.path.getsize(HF),
        "hf_file_sha256": sha256_file(HF),
        "window_start": START, "window_end": END,
        "generated_at": fetched_at,
        "universe": {"stocks": len(uni), "listed_at_fetch": sum(1 for u in uni if u["status_at_fetch"] == "1"),
                     "delisted_included": sum(1 for u in uni if u["status_at_fetch"] == "0"),
                     "with_hf_rows": sum(u["has_hf"] for u in uni), "missing_hf": missing,
                     "index_collided": collided},
        "calendar_days": len(cal),
        "stats": stats,
        "total_rows": int(len(df)),
        "shards": shards,
        "shard_count": len(shards),
        "note": "主源为公开数据集（东方财富口径不复权日线，数值已与东方财富接口抽样核对一致）；"
                "000xxx 指数冲突代码 26 个已剔除（对应股票由新浪源补齐，见 index_collided_codes.csv）；"
                "tradestatus 由成交量派生（Vol>0→1，否则 0）；pre_close/pct_chg 由 Job2 用上一交易日收盘价派生，"
                "除权/停牌复牌等不可比情形标记待核。",
    }
    with open(os.path.join(BASE, "data", "hf_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("saved manifest", flush=True)


if __name__ == "__main__":
    main()
