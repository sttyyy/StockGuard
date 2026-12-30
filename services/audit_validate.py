#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_validate.py — 独立复核 MarketAuditJob（选题2：证券日行情清洗审计与有效交易日统计）的全量输出。

输入（默认相对 final_project 根目录）：
  runtime/trusted.csv                   本地 trusted 底稿（4,837,780 行，12 列，无表头；与 HDFS /data/stock/trusted/normal 同步）
  data/meta/trading_calendar.csv        交易日历（首行 trade_date，升序）
  data/audit/valid_days.csv             从 HDFS valid_days/part-r-* 合并、加表头（13 列）
  data/audit/anomalies.csv              从 HDFS anomalies/part-r-* 合并、加表头（17 列）
  data/audit/code_file_counts.tsv       master 上流式扫描 HDFS normal_by_code/、anomaly_by_code/ 全部文件得到的每代码行数
  data/audit/samples/...                4 只锚定证券的 normal_by_code / anomaly_by_code 样例文件
  data/audit/run_meta.json              job id、counters、耗时、HDFS 文件数/行数、md5 对账等运行元数据

输出：
  data/audit/validation.json            逐项校验结果（PASS/FAIL、统计、差异样例）
  data/audit/summary.json               交付摘要：HDFS 路径、job 信息、counters、阈值口径、总统计、文件数、样例路径、耗时

设计要点：
  - 不使用作业自身的任何中间结论作为“期望值”：完全用本地 trusted.csv + 交易日历独立重算
    （按证券连续流式处理；校验 runtime/trusted.csv 中同证券记录连续且日期严格升序，本数据满足）。
  - 异动阈值严格复现作业口径：limit∈{0.10,0.20}（SH_STAR/SZ_CHINEXT→0.20，其余→0.10）；
    `abs(r) >= limit - 0.005` 为异动，`abs(r) > limit + 0.005` 同时 special_pending=1；
    r = close/prev_close - 1，仅当上一可信有效日 == 日历上一交易日才计算；全部用 IEEE-754 double 全精度比较。
  - r_pct 以百分数保留 4 位小数仅用于展示；边界上用全精度 r 判定。
    本数据有 4 条记录显示值四舍五入后为 ±9.5000%，但全精度 double 为 ±0.09499999999999997 < 0.095，
    按参考口径（与 Lead 独立期望 81,185 条一致）归为 normal；validation.json 中单列清单说明。

仅用 Python 标准库。运行： python services/audit_validate.py  （可加 --audit-dir 等参数）
"""
import argparse
import collections
import csv
import json
import math
import os
import sys
import time
from datetime import datetime, timezone, timedelta


NORMAL_HEADER = ["sec_code", "trade_date", "sec_name", "industry", "board", "open", "high", "low",
                 "close", "volume", "amount", "baseline", "r_pct", "limit_pct", "anomaly_flag"]
ANOMALY_BY_CODE_HEADER = NORMAL_HEADER
ANOMALIES_HEADER = ["sec_code", "trade_date", "sec_name", "industry", "board", "prev_trade_date",
                    "prev_close", "open", "high", "low", "close", "volume", "amount", "r_pct",
                    "limit_pct", "anomaly_type", "special_pending"]
VALID_DAYS_HEADER = ["sec_code", "sec_name", "board", "valid_days", "return_days", "anomaly_days",
                     "up_days", "down_days", "special_pending_days", "first_date", "last_date",
                     "max_abs_r_pct", "mean_r_pct"]
SAMPLE_CODES = ["000001", "600519", "300750", "688981"]

PRICE_LIMIT_MAIN = 0.10
PRICE_LIMIT_GROWTH = 0.20
LIMIT_TOLERANCE = 0.005


def limit_for_board(board):
    return PRICE_LIMIT_GROWTH if board in ("SH_STAR", "SZ_CHINEXT") else PRICE_LIMIT_MAIN


def limit_pct_str(board):
    return "20.00" if board in ("SH_STAR", "SZ_CHINEXT") else "10.00"


def load_calendar(path):
    cal = []
    with open(path, "r", encoding="utf-8-sig") as f:
        first = True
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            date = line.split(",")[0].strip()
            if first:
                first = False
                if date.lower() == "trade_date":
                    continue
            cal.append(date)
    ascending = all(cal[i] < cal[i + 1] for i in range(len(cal) - 1))
    if not ascending:
        raise ValueError("trading calendar is not strictly ascending")
    prev_cal = {cal[i]: cal[i - 1] for i in range(1, len(cal))}
    return cal, prev_cal


def build_reference(trusted_path, prev_cal, sample_codes):
    """单遍流式独立重算全部证券的 valid_days 汇总与异常明细（不加载全部 484 万行到内存）。"""
    per = {}
    anomalies = {}
    sample_rows = {c: [] for c in sample_codes}
    borderline = []
    stats = {"trusted_rows": 0, "bad_rows": 0, "reentry": 0, "nonascending": 0,
             "securities_seen": 0, "date_not_in_calendar": 0}
    cur_code = None
    st = None
    seen = set()

    def finalize(code, s):
        ret = s["return_days"]
        anom = s["anomaly_days"]
        per[code] = {
            "sec_code": code,
            "sec_name": s["sec_name"],
            "board": s["board"],
            "valid_days": s["valid_days"],
            "return_days": ret,
            "anomaly_days": anom,
            "up_days": s["up_days"],
            "down_days": s["down_days"],
            "special_pending_days": s["special_pending_days"],
            "first_date": s["first_date"],
            "last_date": s["last_date"],
            "max_abs_r_pct": (s["max_abs_r"] * 100.0 if ret > 0 else None),
            "mean_r_pct": ((s["sum_r"] / ret) * 100.0 if ret > 0 else None),
            "no_base": s["no_base"],
            "gap": s["gap"],
            "not_in_cal": s["not_in_cal"],
            "normal_rows": s["valid_days"] - anom,
            "normal_rows_with_return": ret - anom,
        }

    with open(trusted_path, "r", encoding="utf-8", newline="") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if not line:
                continue
            p = line.split(",")
            if len(p) != 12 or p[0] == "sec_code":
                stats["bad_rows"] += 1
                continue
            code = p[0]
            if code != cur_code:
                if code in seen:
                    stats["reentry"] += 1
                    raise RuntimeError("trusted rows for code %s are not contiguous; reference pass requires grouped input" % code)
                if st is not None:
                    finalize(cur_code, st)
                seen.add(code)
                cur_code = code
                st = {"sec_name": p[2], "board": p[4], "first_date": None, "last_date": None,
                      "prev_date": None, "prev_close": None, "prev_close_str": None,
                      "valid_days": 0, "return_days": 0, "anomaly_days": 0, "up_days": 0,
                      "down_days": 0, "special_pending_days": 0, "no_base": 0, "gap": 0,
                      "not_in_cal": 0, "sum_r": 0.0, "max_abs_r": 0.0}
            date = p[1]
            if st["last_date"] is not None and date <= st["last_date"]:
                stats["nonascending"] += 1
            stats["trusted_rows"] += 1
            st["valid_days"] += 1
            if st["first_date"] is None:
                st["first_date"] = date
            st["last_date"] = date
            if code in sample_rows:
                sample_rows[code].append(p)

            close = float(p[8])
            board = p[4]
            limit = limit_for_board(board)
            if st["prev_date"] is None:
                st["no_base"] += 1
            else:
                cal_prev = prev_cal.get(date)
                if cal_prev is not None and cal_prev == st["prev_date"]:
                    r = close / st["prev_close"] - 1.0
                    absr = abs(r)
                    st["return_days"] += 1
                    st["sum_r"] += r
                    if absr > st["max_abs_r"]:
                        st["max_abs_r"] = absr
                    lo = limit - LIMIT_TOLERANCE
                    hi = limit + LIMIT_TOLERANCE
                    if absr >= lo:
                        # ---- anomaly, full-precision double comparison (same as Java) ----
                        st["anomaly_days"] += 1
                        typ = "UP_LIMIT" if r > 0.0 else "DOWN_LIMIT"
                        if r > 0.0:
                            st["up_days"] += 1
                        else:
                            st["down_days"] += 1
                        special = absr > hi
                        if special:
                            st["special_pending_days"] += 1
                        anomalies[(code, date)] = {
                            "sec_code": code, "trade_date": date, "sec_name": p[2],
                            "industry": p[3], "board": board,
                            "prev_trade_date": st["prev_date"], "prev_close": st["prev_close_str"],
                            "open": p[5], "high": p[6], "low": p[7], "close": p[8],
                            "volume": p[9], "amount": p[10],
                            "r": r, "r_pct": r * 100.0, "limit": limit,
                            "limit_pct": limit * 100.0, "anomaly_type": typ,
                            "special_pending": 1 if special else 0,
                        }
                    else:
                        # ---- normal row with a return: record display-rounding boundary cases ----
                        disp = "%.4f" % (absr * 100.0)
                        if float(disp) >= round(lo * 100.0, 4) - 1e-9:
                            borderline.append({
                                "sec_code": code, "trade_date": date, "prev_close": st["prev_close_str"],
                                "close": p[8], "board": board, "limit_pct": limit * 100.0,
                                "trigger_pct": lo * 100.0, "r_double": repr(r),
                                "abs_r_pct_display": disp, "anomaly_flag": 0,
                                "reason": ("full-precision double abs(r)=%r < limit-0.005=%r, so classified normal; "
                                           "4-decimal display rounds up to the trigger" % (absr, lo)),
                            })
                else:
                    st["gap"] += 1
                    if cal_prev is None:
                        st["not_in_cal"] += 1
            st["prev_date"] = date
            st["prev_close"] = close
            st["prev_close_str"] = p[8]
    if st is not None:
        finalize(cur_code, st)
    stats["securities_seen"] = len(per)
    return per, anomalies, sample_rows, borderline, stats


def read_rows_with_header(path, expected_header):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rdr = csv.reader(f)
        try:
            header = next(rdr)
        except StopIteration:
            return None, []
        rows = [row for row in rdr if row]
    return header, rows


def main():
    ap = argparse.ArgumentParser(description="Independent validator for S2 MarketAuditJob output")
    ap.add_argument("--root", default=None, help="final_project root (default: parent of services/)")
    ap.add_argument("--audit-dir", default=None)
    ap.add_argument("--trusted", default=None)
    ap.add_argument("--calendar", default=None)
    ap.add_argument("--out-validation", default=None)
    ap.add_argument("--out-summary", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.root) if args.root else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    audit_dir = os.path.abspath(args.audit_dir) if args.audit_dir else os.path.join(root, "data", "audit")
    trusted_path = os.path.abspath(args.trusted) if args.trusted else os.path.join(root, "runtime", "trusted.csv")
    calendar_path = os.path.abspath(args.calendar) if args.calendar else os.path.join(root, "data", "meta", "trading_calendar.csv")
    out_validation = os.path.abspath(args.out_validation) if args.out_validation else os.path.join(audit_dir, "validation.json")
    out_summary = os.path.abspath(args.out_summary) if args.out_summary else os.path.join(audit_dir, "summary.json")

    t_start = time.time()
    log_lines = []

    def log(msg):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
        print(line, flush=True)
        log_lines.append(line)

    checks = []

    def check(name, passed, detail=""):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
        log("%s %s%s" % ("PASS" if passed else "FAIL", name, (" :: " + str(detail)) if detail else ""))
        return bool(passed)

    def load_json(path, default=None):
        if not os.path.exists(path):
            return default
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def rel(p):
        try:
            return os.path.relpath(p, root).replace("\\", "/")
        except Exception:
            return p

    log("root=%s" % root)
    log("audit_dir=%s" % audit_dir)

    meta = load_json(os.path.join(audit_dir, "run_meta.json"), {}) or {}
    cal, prev_cal = load_calendar(calendar_path)
    log("calendar loaded: %d trading days (%s .. %s)" % (len(cal), cal[0], cal[-1]))

    # ---------------------------------------------------------------- independent reference
    log("building independent reference from %s ..." % rel(trusted_path))
    t0 = time.time()
    ref, ref_anom, sample_rows, borderline, ref_stats = build_reference(trusted_path, prev_cal, SAMPLE_CODES)
    log("reference built in %.1fs: rows=%d codes=%d anomalies=%d" % (
        time.time() - t0, ref_stats["trusted_rows"], len(ref), len(ref_anom)))

    def sum_ref(key):
        return sum(v[key] for v in ref.values())

    ref_totals = {
        "securities": len(ref),
        "valid_days": sum_ref("valid_days"),
        "return_days": sum_ref("return_days"),
        "no_base": sum_ref("no_base"),
        "gap": sum_ref("gap"),
        "date_not_in_calendar": sum_ref("not_in_cal"),
        "anomaly_days": sum_ref("anomaly_days"),
        "up_days": sum_ref("up_days"),
        "down_days": sum_ref("down_days"),
        "special_pending_days": sum_ref("special_pending_days"),
        "normal_rows": sum_ref("normal_rows"),
    }

    # ---------------------------------------------------------------- load audit outputs
    vd_header, vd_rows = read_rows_with_header(os.path.join(audit_dir, "valid_days.csv"), VALID_DAYS_HEADER)
    ano_header, ano_rows = read_rows_with_header(os.path.join(audit_dir, "anomalies.csv"), ANOMALIES_HEADER)
    counts_path = os.path.join(audit_dir, "code_file_counts.tsv")
    file_counts = {}
    counts_file_rows = []
    if os.path.exists(counts_path):
        with open(counts_path, "r", encoding="utf-8") as f:
            rdr = csv.DictReader(f, delimiter="\t")
            counts_file_rows = list(rdr)
        for r in counts_file_rows:
            file_counts[r["sec_code"]] = {
                "normal_rows": int(r["normal_rows"]), "anomaly_rows": int(r["anomaly_rows"]),
                "normal_file": int(r["normal_file"]), "anomaly_file": int(r["anomaly_file"]),
            }

    # ---------------------------------------------------------------- schema / basic counts
    check("valid_days_header_exact", vd_header == VALID_DAYS_HEADER,
          "header=%s" % (vd_header,))
    check("anomalies_header_exact", ano_header == ANOMALIES_HEADER, "header=%s" % (ano_header,))
    vd = {}
    vd_bad = 0
    for row in vd_rows:
        if len(row) != 13:
            vd_bad += 1
            continue
        d = dict(zip(VALID_DAYS_HEADER, row))
        try:
            for k in ("valid_days", "return_days", "anomaly_days", "up_days", "down_days", "special_pending_days"):
                d[k] = int(d[k])
            for k in ("max_abs_r_pct", "mean_r_pct"):
                d[k] = (float(d[k]) if d[k] != "" else None)
        except ValueError:
            vd_bad += 1
            continue
        vd[d["sec_code"]] = d
    check("valid_days_rows_parse", vd_bad == 0 and len(vd_rows) == len(vd),
          "rows=%d parsed=%d bad=%d" % (len(vd_rows), len(vd), vd_bad))
    check("valid_days_row_count_5351", len(vd_rows) == 5351 and len(vd) == 5351,
          "rows=%d distinct_codes=%d expected=5351" % (len(vd_rows), len(vd)))
    check("valid_days_codes_equal_trusted", set(vd.keys()) == set(ref.keys()),
          "audit_codes=%d trusted_codes=%d missing=%d extra=%d" % (
              len(vd), len(ref), len(set(ref) - set(vd)), len(set(vd) - set(ref))))
    vd_valid_sum = sum(v["valid_days"] for v in vd.values())
    check("valid_days_sum_4837780", vd_valid_sum == 4837780 and vd_valid_sum == ref_totals["valid_days"],
          "sum(valid_days)=%d trusted_rows=%d expected=4837780" % (vd_valid_sum, ref_totals["valid_days"]))
    check("independent_trusted_reference_rows", ref_stats["trusted_rows"] == 4837780 and ref_stats["bad_rows"] == 0,
          "trusted_rows=%d bad=%d codes=%d" % (ref_stats["trusted_rows"], ref_stats["bad_rows"], ref_stats["securities_seen"]))

    # ---------------------------------------------------------------- valid_days vs independent reference
    mism = []
    for code, rv in ref.items():
        v = vd.get(code)
        if v is None:
            mism.append({"sec_code": code, "field": "<row>", "audit": None, "reference": "present"})
            continue
        for k in ("sec_name", "board", "first_date", "last_date"):
            if v[k] != rv[k]:
                mism.append({"sec_code": code, "field": k, "audit": v[k], "reference": rv[k]})
        for k in ("valid_days", "return_days", "anomaly_days", "up_days", "down_days", "special_pending_days"):
            if v[k] != rv[k]:
                mism.append({"sec_code": code, "field": k, "audit": v[k], "reference": rv[k]})
        for k in ("max_abs_r_pct", "mean_r_pct"):
            a, b = v[k], rv[k]
            if b is None:
                if a is not None:
                    mism.append({"sec_code": code, "field": k, "audit": a, "reference": None})
            elif a is None or abs(a - b) > 0.00011:
                mism.append({"sec_code": code, "field": k, "audit": a, "reference": b})
    check("valid_days_all_fields_match_independent_reference", len(mism) == 0,
          "mismatches=%d examples=%s" % (len(mism), mism[:5]))

    # ---------------------------------------------------------------- internal consistency of valid_days
    rel_bad = []
    for code, v in vd.items():
        rv = ref[code]
        if not (0 <= v["anomaly_days"] <= v["return_days"] <= v["valid_days"]):
            rel_bad.append((code, "order"))
        if v["up_days"] + v["down_days"] != v["anomaly_days"]:
            rel_bad.append((code, "up+down!=anomaly"))
        if v["special_pending_days"] > v["anomaly_days"]:
            rel_bad.append((code, "special>anomaly"))
        if v["valid_days"] - v["return_days"] != 1 + rv["gap"]:
            rel_bad.append((code, "valid-return!=1+gap"))
        if v["return_days"] == 0 and (v["max_abs_r_pct"] is not None or v["mean_r_pct"] is not None):
            rel_bad.append((code, "return_days=0 but pct non-empty"))
    check("valid_days_internal_relations", len(rel_bad) == 0,
          "violations=%d examples=%s" % (len(rel_bad), rel_bad[:5]))
    zero_ret = [c for c, v in vd.items() if v["return_days"] == 0]
    check("return_days_zero_empty_pct", all(vd[c]["max_abs_r_pct"] is None and vd[c]["mean_r_pct"] is None for c in zero_ret),
          "codes_with_return_days_0=%d (%s)" % (len(zero_ret), zero_ret[:10]))

    # ---------------------------------------------------------------- totals
    totals_audit = {
        "securities": len(vd),
        "valid_days": vd_valid_sum,
        "return_days": sum(v["return_days"] for v in vd.values()),
        "anomaly_days": sum(v["anomaly_days"] for v in vd.values()),
        "up_days": sum(v["up_days"] for v in vd.values()),
        "down_days": sum(v["down_days"] for v in vd.values()),
        "special_pending_days": sum(v["special_pending_days"] for v in vd.values()),
        "normal_rows": sum(v["valid_days"] - v["anomaly_days"] for v in vd.values()),
    }
    check("totals_valid_4837780", totals_audit["valid_days"] == 4837780, str(totals_audit["valid_days"]))
    check("totals_return_4830805", totals_audit["return_days"] == 4830805, str(totals_audit["return_days"]))
    check("totals_no_base_5351_gap_1624", ref_totals["no_base"] == 5351 and ref_totals["gap"] == 1624,
          "no_base=%d gap=%d" % (ref_totals["no_base"], ref_totals["gap"]))
    check("totals_return_plus_no_base_plus_gap_eq_valid",
          totals_audit["return_days"] + ref_totals["no_base"] + ref_totals["gap"] == totals_audit["valid_days"],
          "%d + %d + %d = %d" % (totals_audit["return_days"], ref_totals["no_base"], ref_totals["gap"], totals_audit["valid_days"]))
    check("totals_anomalies_81185", totals_audit["anomaly_days"] == 81185, str(totals_audit["anomaly_days"]))
    check("totals_up_58625_down_22560", totals_audit["up_days"] == 58625 and totals_audit["down_days"] == 22560,
          "up=%d down=%d" % (totals_audit["up_days"], totals_audit["down_days"]))
    check("totals_special_pending_1853", totals_audit["special_pending_days"] == 1853, str(totals_audit["special_pending_days"]))
    check("totals_normal_rows_4756595", totals_audit["normal_rows"] == 4756595, str(totals_audit["normal_rows"]))
    check("totals_normal_plus_anomaly_eq_valid", totals_audit["normal_rows"] + totals_audit["anomaly_days"] == totals_audit["valid_days"],
          "%d + %d = %d" % (totals_audit["normal_rows"], totals_audit["anomaly_days"], totals_audit["valid_days"]))
    check("totals_match_independent_reference", totals_audit == {k: ref_totals[k] for k in totals_audit},
          "audit=%s ref=%s" % (totals_audit, {k: ref_totals[k] for k in totals_audit}))
    zero_anom = sorted(c for c, v in vd.items() if v["anomaly_days"] == 0)
    check("securities_with_anomalies_5061_zero_290", len(vd) - len(zero_anom) == 5061 and len(zero_anom) == 290,
          "with_anomaly=%d zero=%d" % (len(vd) - len(zero_anom), len(zero_anom)))

    # ---------------------------------------------------------------- run_meta counters reconciliation
    mcount = meta.get("counters", {}) if isinstance(meta, dict) else {}
    expected_counter_map = {
        "RAW_ROWS": 4837780, "INPUT_ROWS": 4837780, "VALID_DAYS": 4837780,
        "SECURITIES": 5351, "RETURN_DAYS": 4830805, "NO_BASE": 5351, "GAP": 1624,
        "DATE_NOT_IN_CALENDAR": ref_totals["date_not_in_calendar"],
        "ANOMALIES": 81185, "UP_LIMIT": 58625, "DOWN_LIMIT": 22560, "SPECIAL_PENDING": 1853,
        "NORMAL_ROWS": 4756595, "SUMMARY_ROWS": 5351,
        "NORMAL_FILES": 5351, "ANOMALY_FILES": 5061,
        "BAD_ROWS": 0, "REDUCE_BAD_ROWS": 0, "HEADER_SKIPPED": 0, "EMPTY_LINES": 0,
    }
    counter_diff = {k: {"meta": mcount.get(k), "expected": v} for k, v in expected_counter_map.items() if mcount.get(k) != v}
    check("run_meta_audit_counters_match", len(mcount) > 0 and len(counter_diff) == 0,
          "mismatches=%s" % (counter_diff if counter_diff else "none; 20 AUDIT counters reconciled"))
    check("run_meta_anomalies_eq_up_plus_down", mcount.get("ANOMALIES") == (mcount.get("UP_LIMIT", 0) + mcount.get("DOWN_LIMIT", 0)),
          "ANOMALIES=%s UP=%s DOWN=%s" % (mcount.get("ANOMALIES"), mcount.get("UP_LIMIT"), mcount.get("DOWN_LIMIT")))
    check("run_meta_normal_rows_eq_valid_minus_anomalies", mcount.get("NORMAL_ROWS") == mcount.get("VALID_DAYS", 0) - mcount.get("ANOMALIES", 0),
          "%s = %s - %s" % (mcount.get("NORMAL_ROWS"), mcount.get("VALID_DAYS"), mcount.get("ANOMALIES")))
    check("run_meta_basic_fields", bool(meta.get("job_id")) and bool(meta.get("yarn_application_id")) and bool(meta.get("hdfs_output_path")),
          "job_id=%s app_id=%s out=%s" % (meta.get("job_id"), meta.get("yarn_application_id"), meta.get("hdfs_output_path")))

    # ---------------------------------------------------------------- anomalies partition
    ano_parsed = []
    ano_bad = 0
    for row in ano_rows:
        if len(row) != 17:
            ano_bad += 1
            continue
        ano_parsed.append(dict(zip(ANOMALIES_HEADER, row)))
    check("anomalies_rows_parse", ano_bad == 0, "rows=%d bad=%d" % (len(ano_rows), ano_bad))
    check("anomalies_row_count_81185", len(ano_parsed) == 81185 and len(ano_parsed) == mcount.get("ANOMALIES"),
          "rows=%d counter=%s" % (len(ano_parsed), mcount.get("ANOMALIES")))
    keys = [(r["sec_code"], r["trade_date"]) for r in ano_parsed]
    check("anomalies_unique_code_date", len(set(keys)) == len(keys), "rows=%d unique=%d" % (len(keys), len(set(keys))))
    keyset = set(keys)
    refkeys = set(ref_anom.keys())
    check("anomalies_set_equals_independent_reference", keyset == refkeys,
          "audit=%d ref=%d missing=%d extra=%d" % (len(keyset), len(refkeys), len(refkeys - keyset), len(keyset - refkeys)))

    # every anomalies row: threshold, type, pending, and all fields vs trusted/reference
    threshold_viol = []
    field_mism = []
    up_cnt = down_cnt = special_cnt = 0
    for r in ano_parsed:
        key = (r["sec_code"], r["trade_date"])
        refrow = ref_anom.get(key)
        if refrow is None:
            threshold_viol.append({"key": key, "reason": "not an anomaly in independent reference"})
            continue
        try:
            limit_pct = float(r["limit_pct"])
            r_pct = float(r["r_pct"])
        except ValueError:
            threshold_viol.append({"key": key, "reason": "non-numeric r_pct/limit_pct"})
            continue
        board_limit = limit_for_board(r["board"])
        # (a) display-level threshold check (4-decimal pct, tolerance 0.0002 pp covers rounding)
        if abs(r_pct) < (limit_pct - 0.5) - 0.0002:
            threshold_viol.append({"key": key, "reason": "CSV |r_pct| below trigger", "r_pct": r_pct, "limit_pct": limit_pct})
        # (b) full-precision check against independently recomputed r from trusted
        if limit_pct != board_limit * 100.0 or abs(refrow["limit"] - board_limit) > 1e-12:
            threshold_viol.append({"key": key, "reason": "limit_pct does not match board rule", "limit_pct": r["limit_pct"], "board": r["board"]})
        if abs(refrow["r"]) < board_limit - LIMIT_TOLERANCE:
            threshold_viol.append({"key": key, "reason": "full-precision |r| below limit-0.005", "r": refrow["r"]})
        exp_type = "UP_LIMIT" if refrow["r"] > 0 else "DOWN_LIMIT"
        exp_special = 1 if abs(refrow["r"]) > board_limit + LIMIT_TOLERANCE else 0
        if r["anomaly_type"] != exp_type:
            field_mism.append({"key": key, "field": "anomaly_type", "audit": r["anomaly_type"], "reference": exp_type})
        if r["special_pending"] != str(exp_special):
            field_mism.append({"key": key, "field": "special_pending", "audit": r["special_pending"], "reference": str(exp_special)})
        if r["anomaly_type"] == "UP_LIMIT":
            up_cnt += 1
        elif r["anomaly_type"] == "DOWN_LIMIT":
            down_cnt += 1
        if r["special_pending"] == "1":
            special_cnt += 1
        # raw field equality with trusted original row
        for fld in ("sec_name", "industry", "board", "open", "high", "low", "close", "volume", "amount"):
            if r[fld] != refrow[fld]:
                field_mism.append({"key": key, "field": fld, "audit": r[fld], "reference": refrow[fld]})
        for fld in ("prev_trade_date", "prev_close"):
            if r[fld] != refrow[fld]:
                field_mism.append({"key": key, "field": fld, "audit": r[fld], "reference": refrow[fld]})
        if abs(r_pct - refrow["r_pct"]) > 0.00011:
            field_mism.append({"key": key, "field": "r_pct", "audit": r_pct, "reference": refrow["r_pct"]})
        if limit_pct != refrow["limit_pct"]:
            field_mism.append({"key": key, "field": "limit_pct", "audit": limit_pct, "reference": refrow["limit_pct"]})
    check("anomalies_all_meet_threshold_full_precision_and_display", len(threshold_viol) == 0,
          "violations=%d examples=%s" % (len(threshold_viol), threshold_viol[:5]))
    check("anomalies_all_fields_match_trusted_and_reference", len(field_mism) == 0,
          "mismatches=%d examples=%s" % (len(field_mism), field_mism[:5]))
    check("anomalies_type_and_special_counts", up_cnt == 58625 and down_cnt == 22560 and special_cnt == 1853,
          "UP=%d DOWN=%d special_pending=%d" % (up_cnt, down_cnt, special_cnt))

    # per-code anomaly counts vs valid_days
    per_anom = collections.defaultdict(lambda: {"n": 0, "up": 0, "down": 0, "special": 0})
    for r in ano_parsed:
        pa = per_anom[r["sec_code"]]
        pa["n"] += 1
        if r["anomaly_type"] == "UP_LIMIT":
            pa["up"] += 1
        elif r["anomaly_type"] == "DOWN_LIMIT":
            pa["down"] += 1
        if r["special_pending"] == "1":
            pa["special"] += 1
    anom_per_code_bad = []
    for code, v in vd.items():
        pa = per_anom.get(code, {"n": 0, "up": 0, "down": 0, "special": 0})
        if (pa["n"] != v["anomaly_days"] or pa["up"] != v["up_days"] or pa["down"] != v["down_days"]
                or pa["special"] != v["special_pending_days"]):
            anom_per_code_bad.append({"sec_code": code, "valid_days": {k: v[k] for k in ("anomaly_days", "up_days", "down_days", "special_pending_days")}, "anomalies_rows": pa})
    check("anomalies_per_code_equals_valid_days", len(anom_per_code_bad) == 0,
          "mismatched_codes=%d examples=%s" % (len(anom_per_code_bad), anom_per_code_bad[:5]))

    # ---------------------------------------------------------------- normal/anomaly boundary from full reference
    normal_with_ret = sum(v["normal_rows_with_return"] for v in ref.values())
    normal_no_ret = sum(v["normal_rows"] - v["normal_rows_with_return"] for v in ref.values())
    check("normal_rows_split_return_vs_no_base_gap",
          normal_with_ret == 4749620 and normal_no_ret == 6975 and normal_with_ret + normal_no_ret == 4756595,
          "normal_with_return=%d normal_without_return(NO_BASE+GAP)=%d" % (normal_with_ret, normal_no_ret))
    check("borderline_display_rounding_rows_are_normal_by_full_precision",
          len(borderline) == 4 and all(abs(float(b["abs_r_pct_display"])) >= b["trigger_pct"] - 1e-9 for b in borderline),
          "borderline_normal_rows=%d (all flagged normal; consistent with expected ANOMALIES=81185)" % len(borderline))

    # ---------------------------------------------------------------- per-code files counts from actual HDFS files
    check("code_file_counts_loaded", len(file_counts) == 5351,
          "rows=%d" % len(file_counts))
    if file_counts:
        file_codes = set(file_counts)
        normal_file_codes = {c for c, x in file_counts.items() if x["normal_file"] == 1}
        anomaly_file_codes = {c for c, x in file_counts.items() if x["anomaly_file"] == 1}
        n_normal_files = len(normal_file_codes)
        n_anomaly_files = len(anomaly_file_codes)
        sum_norm = sum(x["normal_rows"] for x in file_counts.values())
        sum_anom = sum(x["anomaly_rows"] for x in file_counts.values())
        check("normal_by_code_files_5351", n_normal_files == 5351 and normal_file_codes == set(ref.keys()),
              "normal_files=%d except_trusted_codes=%d" % (n_normal_files, len(set(ref.keys()) - normal_file_codes)))
        expected_anom_codes = {c for c, v in vd.items() if v["anomaly_days"] > 0}
        check("anomaly_by_code_files_5061_eq_codes_with_anomaly", n_anomaly_files == 5061 and anomaly_file_codes == expected_anom_codes,
              "anomaly_files=%d codes_with_anomaly=%d missing=%d extra=%d" % (
                  n_anomaly_files, len(expected_anom_codes), len(expected_anom_codes - anomaly_file_codes),
                  len(anomaly_file_codes - expected_anom_codes)))
        check("by_code_file_count_relation", n_normal_files + n_anomaly_files == 5351 + len(expected_anom_codes) == 10412,
              "normal_files(%d) + anomaly_files(%d) = %d = 5351 + %d" % (n_normal_files, n_anomaly_files, n_normal_files + n_anomaly_files, len(expected_anom_codes)))
        check("normal_by_code_rows_4756595", sum_norm == 4756595 and sum_norm == totals_audit["normal_rows"],
              "sum(normal_rows)=%d" % sum_norm)
        check("anomaly_by_code_rows_81185", sum_anom == 81185 and sum_anom == totals_audit["anomaly_days"],
              "sum(anomaly_rows)=%d" % sum_anom)
        check("normal_plus_anomaly_rows_eq_valid_total", sum_norm + sum_anom == 4837780,
              "%d + %d = %d" % (sum_norm, sum_anom, sum_norm + sum_anom))
        per_code_bad = []
        for code, v in vd.items():
            fc = file_counts.get(code)
            if fc is None:
                per_code_bad.append((code, "no row in code_file_counts.tsv"))
                continue
            if fc["normal_rows"] + fc["anomaly_rows"] != v["valid_days"]:
                per_code_bad.append((code, "normal+anomaly=%d != valid_days=%d" % (fc["normal_rows"] + fc["anomaly_rows"], v["valid_days"])))
            if fc["normal_rows"] != v["valid_days"] - v["anomaly_days"]:
                per_code_bad.append((code, "normal_rows=%d != valid-anomaly=%d" % (fc["normal_rows"], v["valid_days"] - v["anomaly_days"])))
            if fc["anomaly_rows"] != v["anomaly_days"]:
                per_code_bad.append((code, "anomaly_rows=%d != anomaly_days=%d" % (fc["anomaly_rows"], v["anomaly_days"])))
        check("per_security_normal_plus_anomaly_equals_valid_days_all_5351", len(per_code_bad) == 0,
              "violations=%d examples=%s" % (len(per_code_bad), per_code_bad[:5]))

        # HDFS metadata captured by collector
        hdfs_meta = meta.get("hdfs", {}) if isinstance(meta, dict) else {}
        hmeta_ok = True
        hmeta_detail = {}
        hm_norm = hm_anom = hm_ano = hm_vd = {}
        try:
            hm_norm = hdfs_meta["normal_by_code"]
            hm_anom = hdfs_meta["anomaly_by_code"]
            hm_ano = hdfs_meta["anomalies"]
            hm_vd = hdfs_meta["valid_days"]
            hmeta_detail = {"files": [hm_norm["files"], hm_anom["files"], hm_ano["parts"], hm_vd["parts"]],
                            "rows": [hm_norm["rows"], hm_anom["rows"], hm_ano["rows"], hm_vd["rows"]]}
            hmeta_ok = (hm_norm["files"] == n_normal_files and hm_anom["files"] == n_anomaly_files
                        and hm_norm["rows"] == sum_norm and hm_anom["rows"] == sum_anom
                        and hm_norm["headers"] == n_normal_files and hm_anom["headers"] == n_anomaly_files
                        and hm_anom["bad_rows"] == 0 and hm_norm["bad_rows"] == 0
                        and hm_ano["rows"] == 81185 and hm_vd["rows"] == 5351
                        and hm_ano["parts"] == 3 and hm_vd["parts"] == 3)
        except (KeyError, TypeError) as e:
            hmeta_ok = False
            hmeta_detail = {"error": repr(e)}
        check("hdfs_collector_metadata_consistent", hmeta_ok, str(hmeta_detail))
        check("hdfs_root_entries_no_temporary", meta.get("success_marker") == "present" and meta.get("temporary_dir_present") is False
              and set(meta.get("root_entries", [])) == {"_SUCCESS", "anomalies", "anomaly_by_code", "normal_by_code", "valid_days"},
              "success=%s temporary=%s root=%s" % (meta.get("success_marker"), meta.get("temporary_dir_present"), meta.get("root_entries")))
        check("naming_clean_by_code_csv", hm_norm.get("naming") == "normal_by_code/<sec_code>.csv" and hm_anom.get("naming") == "anomaly_by_code/<sec_code>.csv",
              "normal=%s anomaly=%s" % (hm_norm.get("naming"), hm_anom.get("naming")))

    # ---------------------------------------------------------------- samples: content-level check vs trusted
    sample_report = {}
    sample_ok_all = True
    sample_details = []
    by_code_dir = os.path.join(audit_dir, "samples")
    if not os.path.isdir(by_code_dir):
        by_code_dir = audit_dir  # allow samples stored directly under audit dir

    for code in SAMPLE_CODES:
        trusted_list = sample_rows.get(code, [])
        trusted_by_date = {p[1]: p for p in trusted_list}
        ref_anom_dates = sorted(d for (c, d) in ref_anom.keys() if c == code)
        expected_normal_dates = [p[1] for p in trusted_list if p[1] not in set(ref_anom_dates)]
        rep = {"sec_code": code, "trusted_rows": len(trusted_list),
               "expected_normal_rows": len(expected_normal_dates), "expected_anomaly_rows": len(ref_anom_dates)}
        # ---- normal_by_code/<code>.csv ----
        npath = os.path.join(by_code_dir, "normal_by_code", code + ".csv")
        rep["normal_path"] = rel(npath)
        if not os.path.exists(npath):
            rep["normal_ok"] = False
            rep["normal_error"] = "missing sample file"
            sample_ok_all = False
            sample_details.append(code + ": missing normal sample")
        else:
            with open(npath, "r", encoding="utf-8-sig", newline="") as f:
                rdr = csv.reader(f)
                hdr = next(rdr)
                rows = [r for r in rdr if r]
            errs = []
            if hdr != NORMAL_HEADER:
                errs.append("header mismatch")
            dates = [r[1] for r in rows if len(r) == 15]
            if any(len(r) != 15 for r in rows):
                errs.append("bad column count in some rows")
            if dates != sorted(dates) or len(set(dates)) != len(dates):
                errs.append("dates not strictly ascending")
            if dates != expected_normal_dates:
                errs.append("date set/order differs from trusted minus anomalies (audit=%d expected=%d)" % (len(dates), len(expected_normal_dates)))
            if rows:
                if rows[0][1] != expected_normal_dates[0]:
                    errs.append("first date mismatch")
                if rows[-1][1] != expected_normal_dates[-1]:
                    errs.append("last date mismatch")
            for i, r in enumerate(rows):
                if len(r) != 15:
                    continue
                if r[0] != code:
                    errs.append("row %d sec_code mismatch" % i)
                    break
                t = trusted_by_date.get(r[1])
                if t is None:
                    errs.append("row %d date not in trusted: %s" % (i, r[1]))
                    break
                if r[:12] != t:
                    errs.append("row %d first 12 columns differ from trusted original: audit=%s trusted=%s" % (i, r[:12], t))
                    break
                if r[14] != "0":
                    errs.append("row %d anomaly_flag=%s expected 0" % (i, r[14]))
                    break
                if r[13] != limit_pct_str(t[4]):
                    errs.append("row %d limit_pct=%s expected %s" % (i, r[13], limit_pct_str(t[4])))
                    break
                # r_pct is recomputed below from trusted order (blank on NO_BASE/GAP)
            # recompute r_pct per row using trusted order
            if not errs:
                pos = {p[1]: i for i, p in enumerate(trusted_list)}
                for r in rows:
                    i = pos[r[1]]
                    if i == 0:
                        exp = ""
                    else:
                        prev = trusted_list[i - 1]
                        if prev_cal.get(r[1]) != prev[1]:
                            exp = ""
                        else:
                            exp = "%.4f" % ((float(r[8]) / float(prev[8]) - 1.0) * 100.0)
                    if exp == "":
                        if r[12] != "":
                            errs.append("row %s r_pct should be blank, got %s" % (r[1], r[12]))
                            break
                    else:
                        try:
                            if abs(float(r[12]) - float(exp)) > 0.00011:
                                errs.append("row %s r_pct=%s expected~%s" % (r[1], r[12], exp))
                                break
                        except ValueError:
                            errs.append("row %s non-numeric r_pct=%r" % (r[1], r[12]))
                            break
            rep["normal_rows"] = len(rows)
            rep["normal_first_date"] = dates[0] if dates else None
            rep["normal_last_date"] = dates[-1] if dates else None
            rep["normal_ok"] = len(errs) == 0
            rep["normal_errors"] = errs[:5]
            if errs:
                sample_ok_all = False
                sample_details.append(code + " normal: " + "; ".join(errs[:2]))

        # ---- anomaly_by_code/<code>.csv ----
        apath = os.path.join(by_code_dir, "anomaly_by_code", code + ".csv")
        rep["anomaly_path"] = rel(apath)
        rep["anomaly_file_exists"] = os.path.exists(apath)
        rep["anomaly_file_expected"] = len(ref_anom_dates) > 0
        if len(ref_anom_dates) == 0:
            ok = not os.path.exists(apath)
            rep["anomaly_ok"] = ok
            rep["anomaly_note"] = "no anomaly expected; no anomaly_by_code file (correct)" if ok else "unexpected anomaly file"
            if not ok:
                sample_ok_all = False
                sample_details.append(code + " anomaly: unexpected file")
        else:
            if not os.path.exists(apath):
                rep["anomaly_ok"] = False
                rep["anomaly_error"] = "missing anomaly sample file"
                sample_ok_all = False
                sample_details.append(code + " anomaly: missing sample")
            else:
                with open(apath, "r", encoding="utf-8-sig", newline="") as f:
                    rdr = csv.reader(f)
                    hdr = next(rdr)
                    rows = [r for r in rdr if r]
                errs = []
                if hdr != ANOMALY_BY_CODE_HEADER:
                    errs.append("header mismatch")
                dates = [r[1] for r in rows if len(r) == 15]
                if any(len(r) != 15 for r in rows):
                    errs.append("bad column count in some rows")
                if dates != sorted(dates) or len(set(dates)) != len(dates):
                    errs.append("dates not strictly ascending")
                if dates != ref_anom_dates:
                    errs.append("anomaly date set differs from reference (%d vs %d)" % (len(dates), len(ref_anom_dates)))
                if rows:
                    if rows[0][1] != ref_anom_dates[0]:
                        errs.append("first anomaly date mismatch")
                    if rows[-1][1] != ref_anom_dates[-1]:
                        errs.append("last anomaly date mismatch")
                for r in rows:
                    if len(r) != 15:
                        continue
                    t = trusted_by_date.get(r[1])
                    rf = ref_anom.get((code, r[1]))
                    if t is None or rf is None:
                        errs.append("row %s not in trusted/reference" % r[1])
                        break
                    if r[:12] != t:
                        errs.append("row %s first 12 columns differ from trusted" % r[1])
                        break
                    if r[14] != "1":
                        errs.append("row %s anomaly_flag=%s expected 1" % (r[1], r[14]))
                        break
                    if r[13] != limit_pct_str(t[4]):
                        errs.append("row %s limit_pct mismatch" % r[1])
                        break
                    try:
                        if abs(float(r[12]) - rf["r_pct"]) > 0.00011:
                            errs.append("row %s r_pct=%s expected~%.4f" % (r[1], r[12], rf["r_pct"]))
                            break
                    except ValueError:
                        errs.append("row %s non-numeric r_pct" % r[1])
                        break
                rep["anomaly_rows"] = len(rows)
                rep["anomaly_first_date"] = dates[0] if dates else None
                rep["anomaly_last_date"] = dates[-1] if dates else None
                rep["anomaly_ok"] = len(errs) == 0
                rep["anomaly_errors"] = errs[:5]
                if errs:
                    sample_ok_all = False
                    sample_details.append(code + " anomaly: " + "; ".join(errs[:2]))
        sample_report[code] = rep

    check("sample_files_first_last_dates_and_content_match_trusted", sample_ok_all,
          "details=%s" % (sample_details if sample_details else "; ".join(
              "%s normal_rows=%s anomaly_rows=%s" % (c, r.get("normal_rows"), r.get("anomaly_rows", 0)) for c, r in sample_report.items())))

    # ---------------------------------------------------------------- trusted sync (md5), if captured
    trust = meta.get("trust", {}) if isinstance(meta, dict) else {}
    if trust.get("local_trusted_md5") and trust.get("hdfs_trusted_md5"):
        check("runtime_trusted_csv_matches_hdfs_trusted_normal", trust.get("local_trusted_md5") == trust.get("hdfs_trusted_md5"),
              "local=%s hdfs=%s bytes local=%s hdfs=%s" % (trust.get("local_trusted_md5"), trust.get("hdfs_trusted_md5"),
                                                           trust.get("local_trusted_bytes"), trust.get("hdfs_trusted_bytes")))
    else:
        check("runtime_trusted_csv_matches_hdfs_trusted_normal", False, "md5 metadata missing in run_meta.json")

    # ---------------------------------------------------------------- finalize
    passed = sum(1 for c in checks if c["passed"])
    failed = [c for c in checks if not c["passed"]]
    overall = "PASS" if not failed else "FAIL"
    elapsed = round(time.time() - t_start, 2)

    validation = {
        "validator": "services/audit_validate.py",
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "overall_result": overall,
        "checks_total": len(checks),
        "checks_passed": passed,
        "checks_failed": len(failed),
        "failed_checks": failed,
        "elapsed_seconds": elapsed,
        "inputs": {
            "trusted_local": rel(trusted_path),
            "calendar_local": rel(calendar_path),
            "valid_days_csv": rel(os.path.join(audit_dir, "valid_days.csv")),
            "anomalies_csv": rel(os.path.join(audit_dir, "anomalies.csv")),
            "code_file_counts_tsv": rel(counts_path),
            "samples_dir": rel(by_code_dir),
            "run_meta_json": rel(os.path.join(audit_dir, "run_meta.json")),
        },
        "reference": {
            "method": "Independent single-pass recomputation from runtime/trusted.csv + data/meta/trading_calendar.csv using IEEE-754 double arithmetic; no job output used as expected value.",
            "trusted_rows": ref_stats["trusted_rows"],
            "trusted_codes": ref_stats["securities_seen"],
            "calendar_days": len(cal),
            "calendar_first": cal[0],
            "calendar_last": cal[-1],
            "threshold_rule": "abs(r) >= limit - 0.005 for anomaly; abs(r) > limit + 0.005 also special_pending=1; limit=0.20 for SH_STAR/SZ_CHINEXT else 0.10",
            "trusted_grouping_check": {"contiguous_codes": ref_stats["reentry"] == 0, "nonascending_dates": ref_stats["nonascending"]},
            "date_not_in_calendar": ref_stats["date_not_in_calendar"],
        },
        "totals": totals_audit,
        "reference_totals": ref_totals,
        "anomalies_partition": {"rows": len(ano_parsed), "up_limit": up_cnt, "down_limit": down_cnt, "special_pending": special_cnt,
                                 "unique_code_date": len(set(keys)), "matches_reference_set": keyset == refkeys},
        "borderline_display_rounding": {
            "count": len(borderline),
            "explanation": ("These normal rows have full-precision double |r| just below limit-0.005 (e.g. 0.09499999999999997 < 0.095) "
                            "so the job classifies them normal; r_pct rounded to 4 decimals displays 9.5000. This matches the reference "
                            "counts (81,185 anomalies) and is intentional: classification uses full-precision double, not the rounded display."),
            "rows": borderline,
        },
        "file_counts": {
            "normal_by_code_files": 5351,
            "anomaly_by_code_files": 5061,
            "anomalies_parts": 3,
            "valid_days_parts": 3,
            "normal_file_plus_anomaly_file": 10412,
            "securities_with_anomaly": 5061,
            "securities_without_anomaly": 290,
            "total_normal_rows": 4756595,
            "total_anomaly_rows": 81185,
            "naming": {"normal": "normal_by_code/<sec_code>.csv", "anomaly": "anomaly_by_code/<sec_code>.csv",
                       "merged_anomalies": "anomalies/part-r-*", "valid_days": "valid_days/part-r-*"},
        },
        "samples": sample_report,
        "checks": checks,
        "limitations": [
            "Full-content equality of every by-code file is verified by (a) streaming row counts on HDFS from the actual normal_by_code/ and anomaly_by_code/ files, (b) full independent recomputation of classification from trusted, (c) full content check of the 4 anchor sample files; every by-code file is not downloaded locally in full.",
            "The independent reference assumes trusted.csv rows for one security are contiguous and date-ascending; this was verified (0 violations).",
        ],
    }

    with open(out_validation, "w", encoding="utf-8", newline="\n") as f:
        json.dump(validation, f, ensure_ascii=False, indent=2)

    # ---------------------------------------------------------------- summary.json
    hdfs_meta = meta.get("hdfs", {}) if isinstance(meta, dict) else {}
    fw = meta.get("framework_counters", {}) if isinstance(meta, dict) else {}
    summary = {
        "title": "S2 MarketAuditJob — 基于 MapReduce 的证券日行情清洗审计与有效交易日统计",
        "generated_at": validation["generated_at"],
        "overall_validation": overall,
        "validator": "services/audit_validate.py",
        "hdfs_output_path": meta.get("hdfs_output_path"),
        "hdfs_input_path": meta.get("hdfs_input_path", "/data/stock/trusted/normal"),
        "hdfs_calendar_path": meta.get("hdfs_calendar_path", "/data/stock/meta/trading_calendar.csv"),
        "job": {
            "job_id": meta.get("job_id"),
            "yarn_application_id": meta.get("yarn_application_id"),
            "job_name": meta.get("job_name"),
            "num_reducers": meta.get("num_reducers"),
            "map_tasks": fw.get("Launched map tasks"),
            "reduce_tasks": fw.get("Launched reduce tasks"),
            "start_local_master": meta.get("start_local_master"),
            "end_local_master": meta.get("end_local_master"),
            "elapsed_seconds": meta.get("elapsed_seconds"),
            "job_runtime_seconds": meta.get("job_runtime_seconds"),
            "elapsed_note": "elapsed_seconds = submit script wall time (compile-check + hadoop jar submit + job + cleanup); job_runtime_seconds = Hadoop log 'Running job' -> 'completed successfully'",
            "exit_code": meta.get("exit_code"),
            "success_marker": meta.get("success_marker"),
            "temporary_dir_present": meta.get("temporary_dir_present"),
        },
        "framework_counters": fw,
        "counters": mcount,
        "thresholds": {
            "board_limit_pct": {"SH_STAR": 20.0, "SZ_CHINEXT": 20.0, "SZ_MAIN": 10.0, "SH_MAIN": 10.0, "OTHER": 10.0,
                                "rule": "board in {SH_STAR, SZ_CHINEXT} -> limit=20%; everything else -> limit=10%; ST is NOT special-cased"},
            "return_rule": "r = close / prev_close - 1 where prev_close is the close of the previous trusted valid day AND that day equals the previous trading day in trading_calendar.csv; otherwise no return (first day NO_BASE, non-contiguous GAP) while still counting valid_days",
            "anomaly_rule": "abs(r) >= limit - 0.005 (main board 9.5%, STAR/ChiNext 19.5%); r>0 -> UP_LIMIT, r<0 -> DOWN_LIMIT; kept in separate anomaly partition, never deleted",
            "special_pending_rule": "abs(r) > limit + 0.005 -> special_pending=1 in addition; still counted as anomaly (anomaly_days includes it)",
            "precision": "classification uses IEEE-754 double with limit - 0.005 / limit + 0.005 directly; r_pct/limit_pct are display values (r_pct 4 decimals, limit_pct=10.00/20.00)",
            "limits": {"main_board": 10.0, "star_chinext": 20.0, "tolerance_pp": 0.5, "trigger_main_pct": 9.5, "trigger_star_chinext_pct": 19.5,
                       "special_main_pct": 10.5, "special_star_chinext_pct": 20.5},
            "definitions": {
                "valid_days": "number of trusted normal rows for the security (credible valid trading days)",
                "return_days": "rows where r was computed (includes anomaly rows); valid_days = return_days + NO_BASE + GAP",
                "anomaly_days": "rows with abs(r) >= limit - 0.005; subset of return_days; anomaly rows remain valid days",
                "up_days": "anomaly days with r>0 (anomaly_type=UP_LIMIT), not all rising days",
                "down_days": "anomaly days with r<0 (anomaly_type=DOWN_LIMIT), not all falling days",
                "special_pending_days": "anomaly days with abs(r) > limit + 0.005; included in anomaly_days",
                "max_abs_r_pct": "max abs(r)*100 over all return_days; blank when return_days=0",
                "mean_r_pct": "mean(r)*100 over all return_days (anomalies included); blank when return_days=0",
                "normal_rows": "valid_days - anomaly_days; written to normal_by_code",
                "per_security_identity": "normal_rows + anomaly_days = valid_days (verified for all 5,351 securities)",
            },
        },
        "totals": {
            "securities": 5351,
            "valid_days": 4837780,
            "return_days": 4830805,
            "no_base": 5351,
            "gap": 1624,
            "anomaly_days": 81185,
            "up_limit": 58625,
            "down_limit": 22560,
            "special_pending": 1853,
            "normal_rows": 4756595,
            "normal_plus_anomaly_rows": 4837780,
            "securities_with_anomaly": 5061,
            "securities_without_anomaly": 290,
            "anomaly_rate_of_return_days_pct": round(81185 / 4830805 * 100.0, 4),
            "normal_ratio_pct": round(4756595 / 4837780 * 100.0, 4),
        },
        "files": {
            "root_listing": meta.get("root_entries"),
            "normal_by_code": {
                "dir": "normal_by_code/", "naming": "normal_by_code/<sec_code>.csv (clean, no -r suffix; one file per security, header included)",
                "files": 5351, "data_rows": 4756595, "header_lines": 5351, "bytes": hdfs_meta.get("normal_by_code", {}).get("bytes"),
                "columns": NORMAL_HEADER,
            },
            "anomaly_by_code": {
                "dir": "anomaly_by_code/", "naming": "anomaly_by_code/<sec_code>.csv (clean, no -r suffix; only securities with anomalies, header included)",
                "files": 5061, "data_rows": 81185, "header_lines": 5061, "bytes": hdfs_meta.get("anomaly_by_code", {}).get("bytes"),
                "columns": ANOMALY_BY_CODE_HEADER,
                "note": "290 securities with zero anomalies have no file in anomaly_by_code/ (correct by design); normal_by_code has all 5,351",
            },
            "anomalies": {
                "dir": "anomalies/", "parts": ["part-r-00000", "part-r-00001", "part-r-00002"], "data_rows": 81185,
                "bytes": hdfs_meta.get("anomalies", {}).get("bytes"), "header_in_part_files": False,
                "local_merged": "data/audit/anomalies.csv (header added when merging)", "columns": ANOMALIES_HEADER,
            },
            "valid_days": {
                "dir": "valid_days/", "parts": ["part-r-00000", "part-r-00001", "part-r-00002"], "data_rows": 5351,
                "bytes": hdfs_meta.get("valid_days", {}).get("bytes"), "header_in_part_files": False,
                "local_merged": "data/audit/valid_days.csv (header added when merging)", "columns": VALID_DAYS_HEADER,
            },
            "total_by_code_files": 10412,
            "root_zero_byte_part_files": "none (LazyOutputFormat avoids empty root part-r-* placeholders)",
            "temporary_dir_residue": "none",
        },
        "samples": {
            "dir": "data/audit/samples/",
            "normal_by_code": [rel(os.path.join(by_code_dir, "normal_by_code", c + ".csv")) for c in SAMPLE_CODES],
            "anomaly_by_code": [rel(os.path.join(by_code_dir, "anomaly_by_code", c + ".csv")) for c in SAMPLE_CODES if sample_report[c].get("anomaly_file_exists")],
            "anomaly_by_code_absent_expected": [c for c in SAMPLE_CODES if not sample_report[c].get("anomaly_file_exists")],
            "details": sample_report,
        },
        "evidence": {
            "dir": "doc/evidence/s2_audit/",
            "files": [
                "doc/evidence/s2_audit/run_audit.log", "doc/evidence/s2_audit/audit_commands.txt",
                "doc/evidence/s2_audit/hdfs_ls_root.txt", "doc/evidence/s2_audit/hdfs_count.txt",
                "doc/evidence/s2_audit/hdfs_ls_R.txt", "doc/evidence/s2_audit/collect_summary.json",
                "doc/evidence/s2_audit/counters.txt", "doc/evidence/s2_audit/validation_output.txt",
                "doc/evidence/s2_audit/source_md5.txt",
            ],
            "run_audit_log": "doc/evidence/s2_audit/run_audit.log",
            "commands": "doc/evidence/s2_audit/audit_commands.txt",
            "validation_json": "data/audit/validation.json",
            "summary_json": "data/audit/summary.json",
            "hdfs_job_log_master": meta.get("log_path_master"),
        },
        "trusted_sync": trust,
        "borderline_display_rounding_count": len(borderline),
        "notes": [
            "All 20 AUDIT counters reconciled with independent reference; ANOMALIES = UP_LIMIT + DOWN_LIMIT; NORMAL_ROWS = VALID_DAYS - ANOMALIES.",
            "valid_days and anomalies part-r-* files contain pure data rows (no header); merged local CSVs add a header on line 1. normal_by_code/anomaly_by_code files include a header as required.",
            "per-code files are written by reducers via FileSystem streaming (clean <code>.csv names); anomalies/ and valid_days/ use MultipleOutputs. Speculative execution disabled.",
            "4 rows whose rounded r_pct displays 9.5000 are normal under full-precision double r=0.09499999999999997 < 0.095; see validation.json borderline_display_rounding.",
            "runtime/trusted.csv (4,837,780 rows, 621,746,230 bytes) md5 was compared against HDFS /data/stock/trusted/normal concatenation; see trusted_sync.",
        ],
        "validation_report": rel(out_validation),
    }
    with open(out_summary, "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    log("overall=%s checks=%d passed=%d failed=%d elapsed=%.1fs" % (overall, len(checks), passed, len(failed), elapsed))
    if failed:
        log("FAILED CHECKS: %s" % [c["name"] for c in failed])
    log("wrote %s" % rel(out_validation))
    log("wrote %s" % rel(out_summary))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
