# -*- coding: utf-8 -*-
"""故障恢复演练（采集侧）：
1) 复制一份新浪分片目录，删除 2 个分片模拟“采集中断/缺失分片”；
2) 按 sina_manifest 校验 → 检出缺失分片及覆盖股票；
3) 仅对这些股票重新采集（复用 fetch_sina_all.fetch_one），补写缺失分片；
4) 与 manifest 的行数、代码集合、逐行内容（除 fetched_at）核对。
输出 data/eval/recovery/recovery_report.json 与 terminal 文本。
"""
import csv
import hashlib
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "src", "ingest"))
import fetch_sina_all as F  # noqa: E402

SINA_DIR = os.path.join(BASE, "data", "shards_sina")
MANIFEST = os.path.join(BASE, "data", "sina_manifest.json")
WORK = os.path.join(BASE, "data", "eval", "recovery")
CSV_HEADER = ["source", "trade_date", "sec_code", "sec_name", "industry", "board",
              "open", "high", "low", "close", "pre_close", "pct_chg",
              "volume", "amount", "tradestatus", "batch_id", "fetched_at"]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_dir(manifest, d):
    missing = []
    rows = {}
    for s in manifest["shards"]:
        fp = os.path.join(d, s["file"])
        if not os.path.exists(fp):
            missing.append(s["file"])
        else:
            n = sum(1 for _ in open(fp, encoding="utf-8")) - 1
            rows[s["file"]] = n
    return missing, rows


def main():
    if os.path.exists(WORK):
        shutil.rmtree(WORK)
    os.makedirs(WORK)
    d = os.path.join(WORK, "sina_partial")
    shutil.copytree(SINA_DIR, d)
    manifest = json.load(open(MANIFEST, encoding="utf-8"))
    universe = list(csv.DictReader(open(os.path.join(BASE, "data", "meta", "universe.csv"), encoding="utf-8")))
    universe.sort(key=lambda x: x["sec_code"])
    shard_size = 100

    # 模拟：删除 2 个分片（对应“采集中断，分片丢失”）
    targets = ["part-00003.csv", "part-00017.csv"]
    t0 = time.time()
    for f in targets:
        os.remove(os.path.join(d, f))
    missing, _ = check_dir(manifest, d)
    print("step1 模拟缺失后校验：missing =", missing)

    # 缺失分片 -> 股票
    shard_no = {s["file"]: i for i, s in enumerate(manifest["shards"])}
    refill = []
    for f in missing:
        k = shard_no[f]
        batch = universe[k * shard_size:(k + 1) * shard_size]
        refill.append((f, k, batch, manifest["shards"][k]["rows"]))
    n_stocks = sum(len(b) for _, _, b, _ in refill)
    print("需补采股票数:", n_stocks)

    # 仅对缺失股票重新采集
    t1 = time.time()
    for f, k, batch, expect_rows in refill:
        recs = []
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = {ex.submit(F.fetch_one, s, datetime.now().strftime("%Y-%m-%d %H:%M:%S")): s for s in batch}
            for fut in as_completed(futs):
                stock, rows, err = fut.result()
                if err:
                    raise RuntimeError("refill failed: %s %s" % (stock["sec_code"], err))
                for (dt, op, hi, lo, cl, vol) in rows:
                    recs.append(["SRC_SINA", dt, stock["sec_code"], stock["sec_name"], stock["industry"],
                                 stock["board"], "%.4f" % op, "%.4f" % hi, "%.4f" % lo, "%.4f" % cl,
                                 "", "", vol, "", "", k + 1, datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
        recs.sort(key=lambda r: (r[2], r[1]))
        out = os.path.join(d, f)
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow(CSV_HEADER); w.writerows(recs)
        print("refill", f, "rows", len(recs), "expect", expect_rows)

    # 核对：行数、代码集合、逐行内容（除 fetched_at）
    checks = []
    for f, k, batch, expect_rows in refill:
        new_rows = list(csv.reader(open(os.path.join(d, f), encoding="utf-8")))[1:]
        old_rows = list(csv.reader(open(os.path.join(SINA_DIR, f), encoding="utf-8")))[1:]
        # 内容比较：忽略最后一列 fetched_at
        new_cmp = [r[:-1] for r in new_rows]
        old_cmp = [r[:-1] for r in old_rows]
        checks.append({"file": f, "new_rows": len(new_rows), "manifest_rows": expect_rows,
                       "codes": len(set(r[2] for r in new_rows)),
                       "content_equal_ex_fetched_at": new_cmp == old_cmp})
    missing2, _ = check_dir(manifest, d)
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "simulated_missing": targets, "detected_missing": missing, "stocks_refetched": n_stocks,
        "checks": checks, "missing_after_refill": missing2,
        "seconds": round(time.time() - t1, 1),
        "status": "PASS" if not missing2 and all(c["content_equal_ex_fetched_at"] for c in checks) else "FAIL",
    }
    with open(os.path.join(WORK, "recovery_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=1))

    # 终端证据文本
    txt = []
    txt.append("$ python src/eval/recovery_drill.py    # 模拟采集中断：删除 2 个新浪分片后按 manifest 校验并补采")
    txt.append("step1 模拟缺失后校验：missing = %s" % missing)
    txt.append("需补采股票数: %d" % n_stocks)
    for idx, (f, k, batch, expect_rows) in enumerate(refill):
        txt.append("refill %s rows=%d expect=%d" % (f, checks[idx]["new_rows"], expect_rows))
    txt.append("step2 补采后校验：missing = %s" % missing2)
    txt.append("content_equal_ex_fetched_at = %s" % [c["content_equal_ex_fetched_at"] for c in checks])
    txt.append("STATUS = %s   (补采耗时 %.1fs)" % (report["status"], report["seconds"]))
    open(os.path.join(WORK, "recovery_terminal.txt"), "w", encoding="utf-8").write("\n".join(txt) + "\n")


if __name__ == "__main__":
    main()
