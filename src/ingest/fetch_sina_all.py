# -*- coding: utf-8 -*-
"""新浪财经公开历史日线采集（辅源，用于双源一致性校验）。

输入：data/meta/universe.csv（5,352 只 2022–2025 股票池）
输出：data/shards_sina/part-XXXXX.csv（100 只/片，与主源同一 17 列 schema）
      data/sina_manifest.json（sha256/行数/覆盖/失败清单）
字段：新浪接口仅提供 day/open/high/low/close/volume（股），amount/pre_close/pct_chg 留空，
      tradestatus 留空由 Job1 按来源字典处理（volume>0 视为交易）。
"""
import argparse
import csv
import hashlib
import json
import os
import random
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UNIVERSE = os.path.join(BASE, "data", "meta", "universe.csv")
OUT_DIR = os.path.join(BASE, "data", "shards_sina")
OUT_MANIFEST = os.path.join(BASE, "data", "sina_manifest.json")

START = "2022-01-01"
END = "2025-12-31"
API = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
       "CN_MarketData.getKLineData")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

CSV_HEADER = ["source", "trade_date", "sec_code", "sec_name", "industry", "board",
              "open", "high", "low", "close", "pre_close", "pct_chg",
              "volume", "amount", "tradestatus", "batch_id", "fetched_at"]

_lock = threading.Lock()
DONE = [0]


def log(msg):
    with _lock:
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_get(url, timeout=20, retries=4):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn/"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.0 * (attempt + 1) + random.random())
    raise RuntimeError("GET failed: %s (%s)" % (url, last))


def fetch_one(stock, fetched_at):
    sym = ("sh" if stock["exchange"] == "SH" else "sz") + stock["sec_code"]
    url = API + "?" + urllib.parse.urlencode({"symbol": sym, "scale": 240, "ma": "no", "datalen": 1500})
    txt = http_get(url).strip()
    if not txt or txt in ("null", "[]"):
        return stock, [], "no_data"
    try:
        js = json.loads(txt)
    except Exception as e:  # noqa: BLE001
        return stock, [], "bad_json: %s" % e
    rows = []
    for it in js:
        d = it.get("day", "")
        if d < START or d > END:
            continue
        try:
            rows.append((d, float(it["open"]), float(it["high"]), float(it["low"]),
                         float(it["close"]), int(float(it["volume"]))))
        except (KeyError, ValueError):
            continue
    time.sleep(random.uniform(0.03, 0.10))
    return stock, rows, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--shard-size", type=int, default=100)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--manifest", default=OUT_MANIFEST)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    with open(UNIVERSE, encoding="utf-8") as f:
        stocks = list(csv.DictReader(f))
    if args.limit:
        stocks = stocks[:args.limit]
    stocks = sorted(stocks, key=lambda s: s["sec_code"])
    log("universe %d, shard_size %d, workers %d" % (len(stocks), args.shard_size, args.workers))

    fetched_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    shards = []
    failed = {}
    nodata = []
    t0 = time.time()

    for si in range(0, len(stocks), args.shard_size):
        batch = stocks[si:si + args.shard_size]
        shard_no = si // args.shard_size + 1
        fname = "part-%05d.csv" % shard_no
        fpath = os.path.join(args.out_dir, fname)
        recs = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(fetch_one, s, fetched_at): s for s in batch}
            for fut in as_completed(futs):
                stock, rows, err = fut.result()
                if err == "no_data":
                    nodata.append(stock["sec_code"])
                    continue
                if err:
                    failed[stock["sec_code"]] = err
                    continue
                for (d, op, hi, lo, cl, vol) in rows:
                    recs.append(["SRC_SINA", d, stock["sec_code"], stock["sec_name"], stock["industry"],
                                 stock["board"], "%.4f" % op, "%.4f" % hi, "%.4f" % lo, "%.4f" % cl,
                                 "", "", vol, "", "", shard_no, fetched_at])
        recs.sort(key=lambda r: (r[2], r[1]))
        with open(fpath, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(CSV_HEADER)
            w.writerows(recs)
        shards.append({"file": fname, "stocks": len(batch), "rows": len(recs),
                       "bytes": os.path.getsize(fpath), "sha256": sha256_file(fpath)})
        DONE[0] += len(batch)
        log("shard %s: rows=%d  done stocks=%d/%d  elapsed=%.0fs" %
            (fname, len(recs), DONE[0], len(stocks), time.time() - t0))

    manifest = {
        "source": "新浪财经公开历史日线接口 CN_MarketData.getKLineData",
        "source_url": API,
        "fetched_at": fetched_at,
        "window": [START, END],
        "universe_stocks": len(stocks),
        "with_data": len(stocks) - len(nodata) - len(failed),
        "no_data": len(nodata), "no_data_sample": nodata[:50],
        "failed": failed,
        "rows": sum(s["rows"] for s in shards),
        "shards": shards, "shard_count": len(shards),
        "note": "新浪接口仅提供 OHLC 与成交量（股），amount/pre_close/pct_chg 留空；tradestatus 留空，由 Job1 按来源字典处理。",
    }
    with open(args.manifest, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    log("DONE rows=%d nodata=%d failed=%d elapsed=%.0fs" %
        (manifest["rows"], len(nodata), len(failed), time.time() - t0))


if __name__ == "__main__":
    main()
