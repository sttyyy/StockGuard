# -*- coding: utf-8 -*-
"""Q 实验评估：按原始行号/缺陷类别计算检出率、误报率；并生成 quality_review.csv。"""
import csv
import json
import os
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
Q = os.path.join(BASE, "data", "eval", "quality")
OUT = os.path.join(Q, "out")
DEC = os.path.join(BASE, "data", "decision")
os.makedirs(DEC, exist_ok=True)


def read_lines(p):
    with open(p, encoding="utf-8") as f:
        return [ln.rstrip("\n") for ln in f if ln.strip()]


def load_base_keys(n=100000):
    keys = []
    for i in (1, 2):
        with open(os.path.join(BASE, "data", "shards_hf", "part-%05d.csv" % i), encoding="utf-8") as f:
            r = csv.reader(f)
            next(r)
            for row in r:
                keys.append((row[2], row[1]))
                if len(keys) >= n:
                    return keys
    return keys


def split_abn_line(ln):
    """abnormal 行：code,date,source,reason,detail,lineNo；detail 可能含逗号 → 从右切 lineNo。"""
    rest, line = ln.rsplit(",", 1)
    p = rest.split(",", 4)
    if len(p) < 5:
        return None
    return p[0], p[1], p[2], p[3], p[4], line


def main():
    gt = json.load(open(os.path.join(Q, "ground_truth.json"), encoding="utf-8"))
    entries = gt["entries"]
    abn = read_lines(os.path.join(OUT, "abnormal.txt"))
    conf = read_lines(os.path.join(OUT, "conflict.txt"))
    dup = read_lines(os.path.join(OUT, "duplicate.txt"))

    abn_by_key = {}
    for ln in abn:
        p = split_abn_line(ln)
        if p is None:
            continue
        code, date, src, reason, detail, line = p
        abn_by_key.setdefault((code, date, src), set()).add(reason)
    conf_keys = set()
    for ln in conf:
        p = ln.split(",", 3)
        if len(p) >= 3:
            conf_keys.add((p[0], p[1], p[2]))
    dup_keys = set()
    dup_by_key = {}
    for ln in dup:
        p = ln.split(",")
        if len(p) >= 4:
            k = (p[0], p[1], p[2])
            dup_keys.add(k)
            dup_by_key.setdefault(k, []).append(ln)

    want_reason = {"missing": "BAD_FIELD", "bad_price": "BAD_PRICE", "bad_ohlc": "BAD_OHLC"}
    by_type = {}
    for e in entries:
        t = e["defect"]
        code, date, src = e["sec_code"], e["trade_date"], e["source"]
        if t == "duplicate":
            det = (code, date, src) in dup_keys
        elif t in want_reason:
            det = want_reason[t] in abn_by_key.get((code, date, src), set())
        elif t == "src_conflict":
            det = (code, date, "SRC_DIFF") in conf_keys
        else:
            det = False
        d = by_type.setdefault(t, {"n": 0, "detected": 0})
        d["n"] += 1
        d["detected"] += int(det)

    n_inj = sum(v["n"] for v in by_type.values())
    tp = sum(v["detected"] for v in by_type.values())

    # 误报：干净对照行是否被误判进 abnormal / conflict / duplicate
    base_keys = load_base_keys()
    selected_idx = set(e["orig_idx"] for e in entries)
    clean_keys = set(k for i, k in enumerate(base_keys) if i not in selected_idx)
    abnormal_src_keys = set((c, d) for (c, d, s) in abn_by_key)   # 任意来源异常
    fp_keys = set()
    for k in clean_keys:
        c, d = k
        if (c, d) in abnormal_src_keys or (c, d, "SRC_DIFF") in conf_keys or (c, d, "SRC_HF") in dup_keys:
            fp_keys.add(k)
    n_clean = len(clean_keys)
    fp = len(fp_keys)

    rows = []
    for t, v in by_type.items():
        rows.append({"defect_type": t, "injected": v["n"], "detected": v["detected"],
                     "recall": round(v["detected"] / v["n"], 4) if v["n"] else None})
    overall = {
        "injected_total": n_inj, "detected_total": tp,
        "overall_recall": round(tp / n_inj, 4) if n_inj else None,
        "clean_control": n_clean, "false_positive": fp,
        "false_positive_rate": round(fp / n_clean, 6) if n_clean else None,
        "notes": "Q 实验：10 万行主源副本，互斥注入 4,500 条缺陷；检出=进入对应异常/重复/冲突分区；"
                 "误报=干净对照行被判异常。",
    }
    print(json.dumps({"by_type": rows, "overall": overall}, ensure_ascii=False, indent=1))
    out = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "seed": gt["seed"],
           "by_type": rows, "overall": overall,
           "counts_from_job": {"abnormal_rows": len(abn), "conflict_rows": len(conf), "duplicate_rows": len(dup)}}
    with open(os.path.join(Q, "quality_eval_results.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    with open(os.path.join(Q, "quality_metrics.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["defect_type", "injected", "detected", "recall"])
        for r in rows:
            w.writerow([r["defect_type"], r["injected"], r["detected"], r["recall"]])
        w.writerow(["ALL", n_inj, tp, overall["overall_recall"]])
        w.writerow(["clean_control", n_clean, fp, overall["false_positive_rate"]])

    # ---------------- quality_review.csv（真实运行的质量问题清单） ----------------
    full_abn = read_lines(os.path.join(OUT, "full_abnormal.txt"))
    full_conf = read_lines(os.path.join(OUT, "full_conflict.txt"))
    review = []
    rid = 0
    for ln in full_abn:
        p = split_abn_line(ln)
        if p is None:
            continue
        code, date, src, reason, detail, line = p
        rid += 1
        disp = "停牌/无成交→不计有效日" if reason == "SUSPENDED" else "质量异常→剔除并待核"
        review.append({"record_id": "Q%03d" % rid, "sec_code": code, "trade_date": date, "source": src,
                       "reason": reason, "evidence": detail, "line_no": line,
                       "disposition": disp, "review_status": "待人工复核"})
    for ln in full_conf:
        p = ln.split(",", 3)
        if len(p) < 3:
            continue
        rid += 1
        review.append({"record_id": "Q%03d" % rid, "sec_code": p[0], "trade_date": p[1],
                       "source": "SRC_HF+SRC_SINA", "reason": p[2], "evidence": p[3] if len(p) > 3 else "",
                       "line_no": "", "disposition": "未决冲突→不进模型，待人工裁决", "review_status": "待人工复核"})
    cols = ["record_id", "sec_code", "trade_date", "source", "reason", "evidence", "line_no", "disposition", "review_status"]
    with open(os.path.join(DEC, "quality_review.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(review)
    print("quality_review rows:", len(review), "-> data/decision/quality_review.csv")


if __name__ == "__main__":
    main()
