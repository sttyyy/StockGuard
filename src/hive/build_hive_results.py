# -*- coding: utf-8 -*-
"""把 Hive 查询输出（~/hive_out/q* 的 TSV）整理成 data/hive/hive_results.json，供大屏 Hive 页与报告使用。"""
import json
import os
import re
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HIVE = os.path.join(BASE, "data", "hive")
OUT = os.path.join(HIVE, "out")
LOGS = os.path.join(BASE, "logs")

COLS = {
    "q1_year_board": ["yr", "board", "scoreable_days", "avg_ret_pct", "up_ratio_pct", "avg_amp_pct", "avg_absz", "z3_share_pct", "avg_vol_ratio"],
    "q2_alerts_board": ["board", "alerts", "a", "b", "c", "avg_ret_pct", "avg_absz", "avg_score", "abc_share_pct"],
    "q3_industry_top": ["industry", "cnt", "stocks", "avg_ret_pct", "avg_vr", "avg_score"],
    "q4_hit_profile": ["hit", "cnt", "avg_ret_pct", "avg_amp_pct", "avg_vr", "avg_ar", "avg_absz", "avg_score"],
    "q5_month_alerts": ["ym", "cnt", "a", "b", "c", "avg_absz", "days"],
    "q6_trusted_year": ["yr", "baseline", "cnt"],
    "q7_top_stocks": ["sec_code", "nm", "industry", "cnt", "max_score", "avg_absz", "valid_days", "scoreable_days"],
    "q8_industry_features": ["industry", "scoreable_days", "stocks", "avg_absret_pct", "avg_absz", "z3_share_pct"],
    "q9_validation": ["metric", "v"],
    "q10_skip_reason": ["reason", "cnt"],
}
INT_COLS = {"scoreable_days", "alerts", "a", "b", "c", "cnt", "stocks", "days", "valid_days", "v"}
# 证券代码必须保留前导零（如 002691 / 002136）；max_score 是 0–1 之间的浮点分数，
# 不能按整数解析（否则 0.791 会被截成 0）。
CODE_COLS = {"sec_code", "code"}
FLOAT4_COLS = {"max_score"}

QUERY_META = [
    ("Q1", "q1_year_board", "年度×板块：可评分日/均涨跌/|Z|/Z>3"),
    ("Q2", "q2_alerts_board", "板块×方法告警（A/B/C）与均|Z|"),
    ("Q3", "q3_industry_top", "告警行业 Top14（条数/证券数）"),
    ("Q4", "q4_hit_profile", "命中组合画像（hit 7 组）"),
    ("Q5", "q5_month_alerts", "月度告警趋势（A/B/C）"),
    ("Q6", "q6_trusted_year", "可信底稿年度来源（DUAL vs SINGLE）"),
    ("Q7", "q7_top_stocks", "告警最多证券 Top15（join secstats）"),
    ("Q8", "q8_industry_features", "2025 行业画像（join universe）"),
    ("Q9", "q9_validation", "行数对账（Hive vs Counters）"),
    ("Q10", "q10_skip_reason", "跳过原因对账（vs Job2）"),
]


def norm_code(s):
    """把证券代码规整为 6 位字符串；兼容 Hive 导出的 002691 / 2691.0 / 002691.0。"""
    s = str(s).strip()
    m = re.fullmatch(r"(\d+)(?:\.0+)?", s)
    if m:
        return m.group(1).zfill(6)
    return s


def conv(col, s):
    if col in CODE_COLS:
        return norm_code(s)
    if col in INT_COLS:
        try:
            return int(float(s))
        except Exception:
            return s
    if col in FLOAT4_COLS:
        try:
            return round(float(s), 4)
        except Exception:
            return s
    try:
        return float(s)
    except Exception:
        return s


def read_q(name):
    cols = COLS[name]
    rows = []
    for fn in sorted(os.listdir(OUT)):
        p = os.path.join(OUT, fn)
        if not os.path.isfile(p) or not fn.startswith(name):
            continue
        # 兼容：q1_year_board.tsv 合并文件 或 q1_year_board/ 目录
        txt = open(p, encoding="utf-8", errors="replace").read() if p.endswith(".tsv") else ""
        for ln in txt.splitlines():
            if not ln.strip():
                continue
            parts = ln.split("\t")
            if len(parts) != len(cols):
                print("WARN bad width", name, len(parts), ln[:80])
                continue
            rows.append({c: conv(c, v) for c, v in zip(cols, parts)})
    return rows


def parse_query_log():
    """从 logs/hive/hive_queries.log 解析每个查询的 Time taken / job 列表。"""
    p = os.path.join(LOGS, "hive", "hive_queries.log")
    if not os.path.exists(p):
        return {}
    txt = open(p, encoding="utf-8", errors="replace").read()
    times = re.findall(r"Time taken:\s*([\d.]+)\s*seconds(?:,\s*Fetched:\s*(\d+)\s*row\(s\))?", txt)
    jobs = re.findall(r"Starting Job = (job_\S+?),", txt)
    # 第一条 "Time taken: 1.243 seconds" 对应 USE stock_dw;，其后 10 条依次为 Q1..Q10
    if len(times) == len(QUERY_META) + 1:
        times = times[1:]
    out = {}
    for i, (qid, _, _) in enumerate(QUERY_META):
        if i < len(times):
            t, fetched = times[i]
            out[qid] = {"time_sec": float(t), "fetched": int(fetched) if fetched else None}
    # 把 job 列表汇总到总览（按 job 出现顺序）
    out["_jobs"] = jobs
    return out


def validate(data):
    """写盘前的字段类型/数值断言：防止 Q7 的 max_score 归零与代码丢前导零再次回归。"""
    q7 = data["q7_top_stocks"]
    assert len(q7) == 15, "Q7 expected 15 rows, got %d" % len(q7)
    bad_code = [r for r in q7 if not (isinstance(r["sec_code"], str) and re.fullmatch(r"\d{6}", r["sec_code"]))]
    assert not bad_code, "Q7 sec_code must be 6-digit strings: %r" % bad_code[:3]
    bad_score = [r for r in q7 if isinstance(r["max_score"], bool) or not isinstance(r["max_score"], float) or r["max_score"] <= 0]
    assert not bad_score, "Q7 max_score must be a positive float: %r" % bad_score[:3]
    assert any(r["sec_code"] == "002691" for r in q7), "Q7 lost leading zeros: 002691 missing"
    assert any(r["sec_code"] == "002136" for r in q7), "Q7 lost leading zeros: 002136 missing"
    hi = max(r["max_score"] for r in q7)
    assert abs(hi - 0.811) < 1e-9, "Q7 max IF expected 0.811, got %r" % hi
    # 所有含证券代码的列：6 位字符串且不丢前导零
    for name, cols in COLS.items():
        for c in cols:
            if c in CODE_COLS or c.endswith("_code"):
                for r in data[name]:
                    assert isinstance(r[c], str) and re.fullmatch(r"\d{6}", r[c]), "%s.%s bad code: %r" % (name, c, r[c])
    # Q9 / Q10 对账不被破坏
    v = {x["metric"]: x["v"] for x in data["q9_validation"]}
    assert v == {"features": 4629734, "trusted": 4837780, "secstats": 5351, "universe": 5352, "alerts": 36302, "skip": 208046}, v
    assert all(isinstance(x["v"], int) for x in data["q9_validation"]), "Q9 counts must be int"
    assert all(isinstance(x["cnt"], int) for x in data["q10_skip_reason"]), "Q10 counts must be int"
    assert len(data["validation"]) == 6 and all(x["match"] for x in data["validation"]), data["validation"]
    assert len(data["skip_validation"]) == 5 and all(x["match"] for x in data["skip_validation"]), data["skip_validation"]
    w = {x["reason"]: x["cnt"] for x in data["q10_skip_reason"]}
    assert w == {"SHORT_HISTORY": 102929, "NO_AMOUNT": 96289, "NO_BASE": 5351, "EX_RIGHTS": 1853, "GAP": 1624}, w
    assert [len(data[k]) for k in ("q1_year_board", "q2_alerts_board", "q3_industry_top", "q4_hit_profile", "q5_month_alerts", "q6_trusted_year", "q7_top_stocks", "q8_industry_features", "q9_validation", "q10_skip_reason")] == [20, 5, 14, 7, 12, 8, 15, 16, 6, 5]


def main():
    data = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "engine": "Hive 2.1.0 · Derby embedded metastore · MapReduce (hive.execution.engine=mr)",
            "database": "stock_dw", "host": "master (master)"}
    for qid, name, desc in QUERY_META:
        data[name] = read_q(name)
    data["query_meta"] = [{"id": qid, "key": name, "desc": desc, "rows": len(data[name])} for qid, name, desc in QUERY_META]
    qlog = parse_query_log()
    for m in data["query_meta"]:
        t = qlog.get(m["id"], {})
        m["time_sec"] = t.get("time_sec")
        m["fetched"] = t.get("fetched")
    data["jobs"] = qlog.get("_jobs", [])

    # 表元数据（行数以 Hive q9 对账为准）
    v = {x["metric"]: int(x["v"]) for x in data["q9_validation"]}
    data["tables"] = [
        {"name": "ods_trusted", "rows": v.get("trusted"), "location": "/data/stock/trusted/normal", "desc": "可信底稿（有效交易日）", "cols": 12},
        {"name": "dwd_features", "rows": v.get("features"), "location": "/data/stock/features/features", "desc": "可评分证券日六维特征", "cols": 13},
        {"name": "dws_secstats", "rows": v.get("secstats"), "location": "/data/stock/features/secstats", "desc": "每证券有效交易日统计", "cols": 16},
        {"name": "dwd_skip", "rows": v.get("skip"), "location": "/data/stock/features/skip", "desc": "跳过原因明细", "cols": 3},
        {"name": "ads_alerts_2025", "rows": v.get("alerts"), "location": "/data/stock/results/alerts_2025", "desc": "2025 告警清单（22 列）", "cols": 22},
        {"name": "dim_universe", "rows": v.get("universe"), "location": "/data/stock/results/dim/universe", "desc": "股票池维度（11 列）", "cols": 11},
    ]

    # 对账：Hive 行数 vs Java Counters
    java = {"trusted": 4837780, "features": 4629734, "secstats": 5351, "skip": 208046, "alerts": 36302, "universe": 5352}
    data["validation"] = [{"metric": k, "hive": v.get(k), "java": java[k], "match": v.get(k) == java[k]} for k in ["trusted", "features", "secstats", "skip", "alerts", "universe"]]
    jskip = {"SHORT_HISTORY": 102929, "NO_AMOUNT": 96289, "NO_BASE": 5351, "EX_RIGHTS": 1853, "GAP": 1624}
    data["skip_validation"] = [{"reason": x["reason"], "hive": int(x["cnt"]), "java": jskip.get(x["reason"]), "match": int(x["cnt"]) == jskip.get(x["reason"])} for x in data["q10_skip_reason"]]

    validate(data)
    with open(os.path.join(HIVE, "hive_results.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("written", os.path.join(HIVE, "hive_results.json"), os.path.getsize(os.path.join(HIVE, "hive_results.json")))
    print("Q7 codes:", [(r["sec_code"], r["max_score"]) for r in data["q7_top_stocks"]])
    print("validation:", [(x["metric"], x["hive"], x["match"]) for x in data["validation"]])
    print("skip:", [(x["reason"], x["hive"], x["match"]) for x in data["skip_validation"]])
    print("times:", [(m["id"], m["time_sec"]) for m in data["query_meta"]])


if __name__ == "__main__":
    main()
