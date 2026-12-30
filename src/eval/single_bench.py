# -*- coding: utf-8 -*-
"""P1 单机 Python 基线：与 BenchAgg 相同规则（字段校验 + 按证券聚合）与相同输入分片。

用法：python single_bench.py <shard1.csv> [shard2.csv ...] [--out out.csv]
输出 JSON：rows, valid, bad, secs, rows_per_sec, total_amount, total_volume, n_sec
"""
import csv
import json
import sys
import time

csv.field_size_limit(10 ** 9)


def main():
    args = sys.argv[1:]
    out = None
    if "--out" in args:
        i = args.index("--out")
        out = args[i + 1]
        args = args[:i] + args[i + 2:]
    files = args
    t0 = time.perf_counter()
    agg = {}
    rows = valid = bad = 0
    amount_total = 0.0
    vol_total = 0
    for fp in files:
        with open(fp, encoding="utf-8", newline="") as f:
            r = csv.reader(f)
            for row in r:
                if row and row[0] == "source":
                    continue
                rows += 1
                if len(row) != 17:
                    bad += 1
                    continue
                src, date, code = row[0].strip(), row[1].strip(), row[2].strip()
                if src not in ("SRC_HF", "SRC_SINA") or len(code) != 6 or not code.isdigit() or len(date) != 10:
                    bad += 1
                    continue
                try:
                    o = float(row[6]); h = float(row[7]); l = float(row[8]); c = float(row[9])
                    vol = int(float(row[12].strip()))
                    amt = float(row[13].strip()) if row[13].strip() else 0.0
                    ts = int(row[14].strip()) if row[14].strip() else (1 if vol > 0 else 0)
                except ValueError:
                    bad += 1
                    continue
                if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                    bad += 1
                    continue
                if h < l or h < max(o, c) or l > min(o, c):
                    bad += 1
                    continue
                if vol < 0:
                    bad += 1
                    continue
                if ts == 0:
                    bad += 1
                    continue
                valid += 1
                amount_total += amt
                vol_total += vol
                a = agg.get(code)
                if a is None:
                    agg[code] = [1, amt, vol]
                else:
                    a[0] += 1; a[1] += amt; a[2] += vol
    if out:
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for code in sorted(agg):
                a = agg[code]
                w.writerow([code, a[0], "%.2f" % a[1], a[2]])
    t1 = time.perf_counter()
    res = {"files": len(files), "rows": rows, "valid": valid, "bad": bad,
           "secs": round(t1 - t0, 3), "rows_per_sec": int(rows / max(1e-9, t1 - t0)),
           "total_amount": round(amount_total, 2), "total_volume": vol_total, "n_sec": len(agg)}
    print(json.dumps(res))


if __name__ == "__main__":
    main()
