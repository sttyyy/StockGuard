#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
证券行情数据采集脚本（多源公开行情接口）
=========================================
数据来源（均为公开市场行情，不含个人信息）：
  - 主源 SRC_EM   : 东方财富 公开日K线接口（不复权 fqt=0）
                    https://push2his.eastmoney.com/api/qt/stock/kline/get
  - 辅源 SRC_SINA : 新浪财经 公开历史日线接口（不复权，datalen 取最近 N 个交易日）
                    https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData

输出：按批次分片的 CSV 文件（每 shard-size 只股票一个分片），便于 HDFS 分片存储与 MapReduce 并行。
字段：source, trade_date, sec_code, sec_name, industry, board,
      open, high, low, close, pre_close, pct_chg, volume, amount, tradestatus, batch_id, fetched_at
      （V2.0：tradestatus 对主源有行情记录记为 1；辅源留空；停牌日无记录，由交易日历在清洗阶段补齐状态）

统一口径：
  - 价格单位：元；成交量统一为“股”（东财接口为“手”，×100）；成交额为“元”。
  - 主源含 pre_close/pct_chg/amount；辅源仅有 OHLCV，其余字段留空，供清洗阶段做“源间一致性校验”。
  - 时间范围默认 2021-01-01 ~ 2026-12-31（可配置）。

依赖：仅 Python 标准库（Python 3.7+），可在宿主机或虚拟机内直接运行。
用法示例：
  python fetch_ashare.py --start 2021-01-01 --end 2026-12-31 --out-root data/raw
  python fetch_ashare.py --limit 30 --shard-size 10 --out-root data/pilot   # 小样本验证
"""

import argparse
import csv
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

# ----------------------------- 常量配置 -----------------------------
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

LIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
EM_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
SINA_KLINE_URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                  "CN_MarketData.getKLineData")

# 沪深A股：深主板/创业板/沪主板/科创板
FS = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"

CSV_HEADER = ["source", "trade_date", "sec_code", "sec_name", "industry", "board",
              "open", "high", "low", "close", "pre_close", "pct_chg",
              "volume", "amount", "tradestatus", "batch_id", "fetched_at"]

_print_lock = threading.Lock()


def log(msg):
    with _print_lock:
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def http_get(url, timeout=20, retries=3):
    """带重试的 GET，返回解码后的文本。"""
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://quote.eastmoney.com/",
                "Accept": "*/*",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            return raw.decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(0.6 * (attempt + 1) + random.random() * 0.4)
    raise RuntimeError("GET failed after %d tries: %s (%s)" % (retries, url, last_err))


# ----------------------------- 股票列表 -----------------------------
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


def fetch_stock_list(workers=4):
    """分页拉取全部 A 股列表：code/market/name/industry。"""
    page_size = 100
    first = _fetch_list_page(1, page_size)
    total = int(first["data"]["total"])
    pages = (total + page_size - 1) // page_size
    stocks = []

    def page_items(page):
        js = first if page == 1 else _fetch_list_page(page, page_size)
        out = []
        for it in js["data"]["diff"]:
            code = str(it.get("f12", "")).strip()
            if len(code) != 6:
                continue
            out.append({
                "code": code,
                "market": int(it.get("f13", 0)),   # 1=沪, 0=深
                "name": str(it.get("f14", "")).strip(),
                "industry": str(it.get("f100", "") or "").strip(),
                "board": board_of(code),
            })
        return out

    stocks.extend(page_items(1))
    if pages > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(page_items, p) for p in range(2, pages + 1)]
            for f in as_completed(futs):
                stocks.extend(f.result())
    # 去重（极端情况下翻页重复）
    uniq = {}
    for s in stocks:
        uniq[s["code"]] = s
    stocks = [uniq[k] for k in sorted(uniq)]
    log("股票列表获取完成：total=%d pages=%d unique=%d" % (total, pages, len(stocks)))
    return stocks


def _fetch_list_page(page, page_size):
    params = {
        "pn": page, "pz": page_size, "po": 1, "np": 1, "fltt": 2, "invt": 2,
        "fid": "f12", "fs": FS, "fields": "f12,f13,f14,f100",
    }
    txt = http_get(LIST_URL + "?" + urllib.parse.urlencode(params))
    js = json.loads(txt)
    if not js.get("data") or not js["data"].get("diff"):
        raise RuntimeError("股票列表返回为空 page=%s" % page)
    return js


# ----------------------------- 行情拉取 -----------------------------
def fetch_em_kline(stock, start, end):
    """东方财富不复权日K。返回 [(date, open, high, low, close, pre_close, pct_chg, volume_share, amount)]"""
    params = {
        "secid": "%d.%s" % (stock["market"], stock["code"]),
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": 101, "fqt": 0,
        "beg": start.replace("-", ""), "end": end.replace("-", ""),
    }
    txt = http_get("%s?%s" % (EM_KLINE_URL, urllib.parse.urlencode(params)))
    js = json.loads(txt)
    data = js.get("data") or {}
    klines = data.get("klines") or []
    rows = []
    for line in klines:
        p = line.split(",")
        if len(p) < 11:
            continue
        try:
            date, op, cl, hi, lo, vol_hand, amount, _amp, pct, chg, _turn = p[:11]
            close = float(cl)
            change = float(chg)
            rows.append((
                date, float(op), float(hi), float(lo), close,
                round(close - change, 4), float(pct),
                int(round(float(vol_hand) * 100)), float(amount),
            ))
        except (ValueError, IndexError):
            continue
    return rows


def fetch_sina_kline(stock, start, end, datalen=1500):
    """新浪不复权日线（最近 datalen 个交易日，按需过滤到区间）。"""
    prefix = "sh" if stock["market"] == 1 else "sz"
    params = {"symbol": prefix + stock["code"], "scale": 240, "ma": "no", "datalen": datalen}
    txt = http_get(SINA_KLINE_URL + "?" + urllib.parse.urlencode(params))
    txt = txt.strip()
    if not txt or txt in ("null", "[]"):
        return []
    js = json.loads(txt)
    rows = []
    for it in js:
        date = it.get("day", "")
        if date < start or date > end:
            continue
        try:
            rows.append((
                date, float(it["open"]), float(it["high"]), float(it["low"]),
                float(it["close"]), int(float(it["volume"])),
            ))
        except (KeyError, ValueError):
            continue
    return rows


def fetch_stock(stock, start, end, sources, fetched_at):
    """拉取单只股票的全部来源数据，返回 (stock, em_rows, sina_rows, error)"""
    em_rows, sina_rows = [], []
    try:
        if "em" in sources:
            em_rows = fetch_em_kline(stock, start, end)
            time.sleep(random.uniform(0.02, 0.08))
        if "sina" in sources:
            sina_rows = fetch_sina_kline(stock, start, end)
            time.sleep(random.uniform(0.02, 0.08))
        return stock, em_rows, sina_rows, None
    except Exception as e:  # noqa: BLE001
        return stock, em_rows, sina_rows, str(e)


# ----------------------------- 分片写出 -----------------------------
def write_shard(path, batch_id, fetched_at, records):
    """records: list of tuples in CSV_HEADER order"""
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in records:
            w.writerow(r)
    os.replace(tmp, path)


def build_records(stock, em_rows, sina_rows, batch_id, fetched_at):
    recs = []
    base = [stock["code"], stock["name"], stock["industry"], stock["board"]]
    for (date, op, hi, lo, cl, pre, pct, vol, amount) in em_rows:
        # 东财日K只返回有行情的交易日：存在记录且量>0 视为 tradestatus=1
        recs.append(["SRC_EM", date] + base + [op, hi, lo, cl, pre, pct, vol, amount, "1", batch_id, fetched_at])
    for (date, op, hi, lo, cl, vol) in sina_rows:
        recs.append(["SRC_SINA", date] + base + [op, hi, lo, cl, "", "", vol, "", "", batch_id, fetched_at])
    return recs


# ----------------------------- 主流程 -----------------------------
def main():
    ap = argparse.ArgumentParser(description="A股日行情多源采集（东方财富 + 新浪）")
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--out-root", default="data/raw")
    ap.add_argument("--sources", default="em,sina", help="em,sina 可单选或多选")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--shard-size", type=int, default=100, help="每个分片包含的股票数")
    ap.add_argument("--limit", type=int, default=0, help="仅采集前 N 只（小样本验证用），0=全部")
    ap.add_argument("--datalen-sina", type=int, default=1500, help="新浪接口回溯交易日数")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的分片")
    args = ap.parse_args()

    sources = set(s.strip().lower() for s in args.sources.split(",") if s.strip())
    if not sources or not sources <= {"em", "sina"}:
        raise SystemExit("--sources 只能是 em / sina 的组合")

    out_root = os.path.abspath(args.out_root)
    shard_dir = os.path.join(out_root, "shards")
    os.makedirs(shard_dir, exist_ok=True)
    fetched_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    stocks = fetch_stock_list()
    if args.limit and args.limit > 0:
        stocks = stocks[:args.limit]
        log("小样本模式：仅采集前 %d 只股票" % len(stocks))

    shards = [stocks[i:i + args.shard_size] for i in range(0, len(stocks), args.shard_size)]
    log("计划生成 %d 个分片（每片 %d 只股票），来源=%s，区间=%s~%s"
        % (len(shards), args.shard_size, ",".join(sorted(sources)), args.start, args.end))

    manifest = {
        "created_at": fetched_at, "start": args.start, "end": args.end,
        "sources": sorted(sources), "workers": args.workers,
        "shard_size": args.shard_size, "total_stocks": len(stocks),
        "shards": [], "failed": {},
    }
    t0 = time.time()
    total_rows = 0
    done = 0

    for bi, batch in enumerate(shards, start=1):
        shard_name = "part-%05d.csv" % bi
        shard_path = os.path.join(shard_dir, shard_name)
        if (not args.force) and os.path.exists(shard_path):
            log("跳过已存在分片 %s" % shard_name)
            done += len(batch)
            continue
        records = []
        errors = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(fetch_stock, s, args.start, args.end, sources, fetched_at): s
                    for s in batch}
            for fut in as_completed(futs):
                stock, em_rows, sina_rows, err = fut.result()
                if err:
                    errors.append((stock["code"], err))
                    log("失败 %s %s: %s" % (stock["code"], stock["name"], err))
                    continue
                records.extend(build_records(stock, em_rows, sina_rows, bi, fetched_at))
        if records:
            write_shard(shard_path, bi, fetched_at, records)
        total_rows += len(records)
        done += len(batch)
        manifest["shards"].append({
            "shard": shard_name, "batch": bi, "stocks": len(batch),
            "rows": len(records), "bytes": os.path.getsize(shard_path) if os.path.exists(shard_path) else 0,
        })
        for code, err in errors:
            manifest["failed"][code] = err
        log("分片 %s 完成：stocks=%d rows=%d 累计股票=%d/%d 已用 %.0fs"
            % (shard_name, len(batch), len(records), done, len(stocks), time.time() - t0))
        # 每条分片完成即写一次 manifest，便于中断恢复
        with open(os.path.join(out_root, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

    manifest["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    manifest["elapsed_sec"] = round(time.time() - t0, 1)
    manifest["total_rows"] = total_rows
    with open(os.path.join(out_root, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    if manifest["failed"]:
        with open(os.path.join(out_root, "failed_stocks.txt"), "w", encoding="utf-8") as f:
            for code, err in sorted(manifest["failed"].items()):
                f.write("%s\t%s\n" % (code, err))
    log("全部完成：分片=%d 行数=%d 失败股票=%d 耗时=%.0fs 输出=%s"
        % (len(manifest["shards"]), total_rows, len(manifest["failed"]),
           time.time() - t0, out_root))


if __name__ == "__main__":
    sys.exit(main())
