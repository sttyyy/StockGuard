# -*- coding: utf-8 -*-
"""Q 实验：从干净主源数据抽 10 万行副本，按 V2.0 表6 互斥注入质量缺陷，生成 ground truth。

缺陷与占比（互斥选行）：
  重复报送  2.0%  → 追加一条完全相同的行
  字段缺失  1.0%  → 将 close 置空（字段数仍 17）
  非法价格  0.5%  → 四价置 0
  逻辑冲突  0.5%  → 将 high 置为 low*0.9（high<low）
  源间不一致 0.5% → 追加一条同键新浪行，四价×1.02（仍 OHLC 合法）
其余 95,500 行为干净对照。

输出：
  data/eval/quality/input/part-00000.csv   （含表头，标准 17 列 schema）
  data/eval/quality/ground_truth.json     （orig_idx、行号、代码、日期、缺陷类型、行偏移）
  data/eval/quality/ground_truth.csv
"""
import csv
import json
import os
from datetime import datetime

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHARDS = os.path.join(BASE, "data", "shards_hf")
OUT = os.path.join(BASE, "data", "eval", "quality")
os.makedirs(os.path.join(OUT, "input"), exist_ok=True)

N = 100000
SEED = 42
RATES = {"duplicate": 0.02, "missing": 0.01, "bad_price": 0.005, "bad_ohlc": 0.005, "src_conflict": 0.005}


def main():
    rows = []
    header = None
    for i in range(1, 3):
        fp = os.path.join(SHARDS, "part-%05d.csv" % i)
        with open(fp, encoding="utf-8") as f:
            r = csv.reader(f)
            h = next(r)
            if header is None:
                header = h
            for row in r:
                rows.append(row)
                if len(rows) >= N:
                    break
        if len(rows) >= N:
            break
    rows = rows[:N]
    print("base rows:", len(rows), "header:", header)

    rng = np.random.default_rng(SEED)
    sel = rng.permutation(N)
    counts = {k: int(round(N * v)) for k, v in RATES.items()}
    print("counts:", counts, "total", sum(counts.values()))
    pos = 0
    assignment = {}   # orig idx -> defect type
    for k, c in counts.items():
        for idx in sel[pos:pos + c]:
            assignment[int(idx)] = k
        pos += c
    assert pos == len(set(sel[:pos]))

    # 构造评估文件：base 行（被选中的原地修改）+ 追加行（duplicate / src_conflict）
    eval_rows = []   # list of (line_bytes, meta)
    gt = []
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def enc(row):
        return (",".join(row) + "\n").encode("utf-8")

    # 先写 base 行（顺序保持原样），记录行偏移
    buf = bytearray()
    buf += enc(header)
    orig_offsets = {}
    for i, row in enumerate(rows):
        d = assignment.get(i)
        out = list(row)
        meta = None
        if d == "missing":
            out[9] = ""          # close 置空 → BAD_FIELD
            meta = {"defect": "missing", "field": "close"}
        elif d == "bad_price":
            out[6] = out[7] = out[8] = out[9] = "0.0"  # → BAD_PRICE
            meta = {"defect": "bad_price", "detail": "open/high/low/close=0"}
        elif d == "bad_ohlc":
            lo = float(out[8])
            out[7] = "%.4f" % (lo * 0.9)   # high<low → BAD_OHLC
            meta = {"defect": "bad_ohlc", "detail": "high=low*0.9"}
        orig_offsets[i] = len(buf)
        buf += enc(out)
        if meta:
            gt.append({"orig_idx": i, "sec_code": row[2], "trade_date": row[1], "source": row[0],
                       "line_offset": orig_offsets[i], **meta})

    # 追加行：duplicate / src_conflict
    for i in sel[:sum(counts.values())]:
        d = assignment[int(i)]
        row = rows[i]
        if d == "duplicate":
            off = len(buf)
            buf += enc(row)     # 完全相同的副本
            gt.append({"orig_idx": int(i), "sec_code": row[2], "trade_date": row[1], "source": row[0],
                       "line_offset": off, "defect": "duplicate", "detail": "exact copy"})
        elif d == "src_conflict":
            out = list(row)
            out[0] = "SRC_SINA"
            for j in (6, 7, 8, 9):  # open/high/low/close ×1.02，保持 OHLC 合法
                out[j] = "%.4f" % (float(out[j]) * 1.02)
            out[10] = out[11] = ""   # pre_close, pct_chg 留空（辅源字典）
            out[13] = ""             # amount 留空
            out[14] = ""             # tradestatus 留空（Job1 按 volume 派生）
            off = len(buf)
            buf += enc(out)
            gt.append({"orig_idx": int(i), "sec_code": row[2], "trade_date": row[1], "source": "SRC_HF",
                       "line_offset": orig_offsets[int(i)], "defect": "src_conflict",
                       "detail": "injected SINA counterpart at +2% OHLC"})

    in_path = os.path.join(OUT, "input", "part-00000.csv")
    with open(in_path, "wb") as f:
        f.write(buf)
    print("eval file:", in_path, "bytes:", len(buf), "data rows:", len(rows) + sum(1 for _ in [] ))

    gt_sorted = sorted(gt, key=lambda x: x["orig_idx"])
    with open(os.path.join(OUT, "ground_truth.json"), "w", encoding="utf-8") as f:
        json.dump({"seed": SEED, "n_base": N, "counts": counts, "total_injected": len(gt),
                   "clean_control": N - sum(counts.values()), "entries": gt_sorted,
                   "generated_at": ts}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "ground_truth.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["orig_idx", "sec_code", "trade_date", "source", "defect", "detail", "line_offset"])
        w.writeheader()
        for g in gt_sorted:
            w.writerow({k: g.get(k, "") for k in w.fieldnames})
    print("ground truth entries:", len(gt))


if __name__ == "__main__":
    main()
