# -*- coding: utf-8 -*-
"""汇总所有结果 → src/web/data/data.js（window.DASH），供 ECharts 大屏使用。"""
import json
import os
import re
from datetime import datetime

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MD = os.path.join(BASE, "data", "model")
DEC = os.path.join(BASE, "data", "decision")
WEB = os.path.join(BASE, "src", "web", "data")
PUBLIC = os.path.join(BASE, "frontend", "public")
os.makedirs(WEB, exist_ok=True)


def rd(p, **kw):
    return pd.read_csv(p, **kw)


REASON_CN = {
    "BAD_PRICE": "开盘价异常",
    "SUSPENDED": "停牌/无成交",
    "SRC_DIFF": "源间成交量冲突",
}


def fmt_int_str(s):
    """行号在 CSV 里可能被读成 220622.0 / 空串 / nan；统一输出整数字符串，空值用 —。"""
    s = "" if s is None else str(s).strip()
    if s in ("", "nan", "NaN", "None"):
        return "—"
    try:
        f = float(s)
        return str(int(f)) if f == int(f) else s
    except Exception:
        return s


def evidence_text(reason, raw):
    """把质量复核的原始证据串转成可读说明（保留原始串在 evidence 字段供 tooltip 使用）。"""
    raw = "" if raw is None else str(raw).strip()
    if raw in ("", "nan", "NaN"):
        return "—"
    if reason == "SUSPENDED":
        return "交易状态=0（停牌），成交量=0"
    if reason == "BAD_PRICE":
        m = re.search(r"o=([\d.]+),h=([\d.]+),l=([\d.]+),c=([\d.]+)", raw)
        if m:
            o, h, l, c = m.groups()
            return "开=%s 高=%s 低=%s 收=%s（开盘/最高/最低价为 0，价格非法）" % (o, h, l, c)
        return raw
    if reason == "SRC_DIFF":
        m = re.search(r"hf=(\d+)\s+sina=(\d+)\s+rel=([\d.]+)", raw)
        if m:
            hf, sina = int(m.group(1)), int(m.group(2))
            diff = abs(sina - hf * 100)
            rel_pct = diff / sina * 100 if sina else 0.0
            tail = "×100 归一后完全一致" if diff == 0 else "×100 归一后仅差 %s 股（相对差 %.7f%%），属单位差异而非数据错误" % (format(diff, ","), rel_pct)
            return "成交量 HF %s 手 vs 新浪 %s 股（约 ×100 单位差）；%s" % (format(hf, ","), format(sina, ","), tail)
        return raw
    return raw


def main():
    summary = json.load(open(os.path.join(MD, "summary.json"), encoding="utf-8"))
    meta = json.load(open(os.path.join(MD, "model_meta.json"), encoding="utf-8"))
    state = json.load(open(os.path.join(MD, "state_summary.json"), encoding="utf-8"))
    qeval = json.load(open(os.path.join(BASE, "data", "eval", "quality", "quality_eval_results.json"), encoding="utf-8"))
    daily = rd(os.path.join(MD, "daily_alerts.csv"))
    qsheet = rd(os.path.join(DEC, "quality_review.csv"), dtype={"sec_code": str, "line_no": str}, keep_default_na=False)
    rev = rd(os.path.join(MD, "review_sheet.csv"), dtype={"sec_code": str})
    alert = rd(os.path.join(MD, "market_alert_2025.csv"), dtype={"sec_code": str})
    pert = rd(os.path.join(MD, "perturbation_detail.csv"))
    eq = rd(os.path.join(MD, "equal_budget.csv"))
    metrics = rd(os.path.join(MD, "metrics.csv"))
    bench = None
    bp = os.path.join(MD, "bench_summary.json")
    if os.path.exists(bp):
        bench = json.load(open(bp, encoding="utf-8"))

    # ---------- overview ----------
    cnt = state["state"]
    sc = state["source_consistency"]
    kpis = [
        {"label": "原始行情行数（双源）", "value": "957.9万", "sub": "主源 474.1万 + 辅源 483.8万", "accent": "cyan"},
        {"label": "可信底稿（有效交易日）", "value": "483.8万", "sub": "覆盖 5,351 只证券 · 969 个交易日", "accent": "blue"},
        {"label": "可评分证券日", "value": "463.0万", "sub": "覆盖率 95.7% · 六维特征齐全", "accent": "green"},
        {"label": "双源一致率", "value": "99.9999%", "sub": "4,740,960 / 4,740,964 可比对", "accent": "gold"},
        {"label": "2025 告警（任一方法）", "value": "36,302", "sub": "A 7,382 · B 30,511 · C 8,051", "accent": "pink"},
        {"label": "2025 异常评分证券日", "value": "1,236,800", "sub": "训练 2022–23 · 校准 2024 · 测试 2025", "accent": "purple"},
    ]
    funnel = [
        {"name": "原始行（双源）", "value": 9578764},
        {"name": "可信底稿", "value": 4837780},
        {"name": "可评分证券日", "value": 4629734},
    ]
    skip = [
        {"name": "前史不足20日", "value": cnt["skip_short_history"]},
        {"name": "辅源无成交额", "value": cnt["skip_no_amount"]},
        {"name": "首日无基准", "value": cnt["skip_no_base"]},
        {"name": "除权/特殊日待核", "value": cnt["skip_ex_rights"]},
        {"name": "停牌复牌缺口", "value": cnt["skip_gap"]},
    ]
    baseline = [
        {"name": "DUAL_OK 双源一致", "value": sc["dual_ok"]},
        {"name": "SINGLE_SINA 单源", "value": sc["single_sina"]},
        {"name": "SRC_DIFF 源间冲突", "value": sc["src_diff"]},
    ]
    yearly = [{"name": k, "value": v} for k, v in summary["year_counts"].items()]
    daily_list = [{
        "date": r.trade_date, "n": int(r.n_stocks), "mean_r": round(float(r.mean_r) * 100, 3),
        "up_ratio": round(float(r.up_ratio) * 100, 1), "a": int(r.alerts_A), "b": int(r.alerts_B),
        "c": int(r.alerts_C), "absz": round(float(r.mean_absz), 3), "score": round(float(r.mean_score), 3),
    } for r in daily.itertuples(index=False)]

    # 2025 涨跌幅分布（直方图）+ 高级图表所需数据
    ts = pd.read_parquet(os.path.join(MD, "test_scores_2025.parquet"),
                         columns=["r", "board", "amplitude", "vol_ratio", "abs_z", "if_score", "flag_A", "flag_B", "flag_C"])
    rr = ts["r"].to_numpy() * 100
    hist, edges = np.histogram(np.clip(rr, -21, 21), bins=84, range=(-21, 21))
    r_hist = [{"x": round(float(edges[i]), 2), "y": int(hist[i])} for i in range(len(hist))]

    # 月份 × 方法 告警热力图
    mm = daily.copy()
    mm["ym"] = mm["trade_date"].str[5:7]
    g = mm.groupby("ym")[["alerts_A", "alerts_B", "alerts_C"]].sum()
    month_heat = [[int(i), j, int(g.iloc[i, j])] for i in range(len(g)) for j in range(3)]
    month_labels = list(g.index)
    method_short = ["A 固定阈值", "B 滚动 Z", "C 孤立森林"]

    # Sankey：从来源结构到 2025 告警的数据流（各层数值守恒）
    sankey = {
        "nodes": ["DUAL_OK 4,740,960", "SINGLE_SINA 96,820", "可信底稿 4,837,780", "跳过 208,046", "可评分 4,629,734",
                  "训练 2,179,887", "校准 1,213,047", "测试 1,236,800", "未告警 1,200,498", "任一方法告警 36,302"],
        "links": [
            {"source": "DUAL_OK 4,740,960", "target": "可信底稿 4,837,780", "value": 4740960},
            {"source": "SINGLE_SINA 96,820", "target": "可信底稿 4,837,780", "value": 96820},
            {"source": "可信底稿 4,837,780", "target": "可评分 4,629,734", "value": 4629734},
            {"source": "可信底稿 4,837,780", "target": "跳过 208,046", "value": 208046},
            {"source": "可评分 4,629,734", "target": "训练 2,179,887", "value": 2179887},
            {"source": "可评分 4,629,734", "target": "校准 1,213,047", "value": 1213047},
            {"source": "可评分 4,629,734", "target": "测试 1,236,800", "value": 1236800},
            {"source": "测试 1,236,800", "target": "未告警 1,200,498", "value": 1200498},
            {"source": "测试 1,236,800", "target": "任一方法告警 36,302", "value": 36302},
        ],
    }

    # 质量：跳过原因 × 板块 热力图
    sk = rd(os.path.join(MD, "skip.csv"), header=None, names=["sec_code", "trade_date", "reason"], dtype={"sec_code": str})
    uni = rd(os.path.join(BASE, "data", "meta", "universe.csv"), dtype={"sec_code": str})
    skb = sk.merge(uni[["sec_code", "board"]], on="sec_code", how="left")
    reason_order = ["SHORT_HISTORY", "NO_AMOUNT", "NO_BASE", "EX_RIGHTS", "GAP"]
    board_order = ["SH_MAIN", "SZ_MAIN", "SH_STAR", "SZ_CHINEXT"]
    skh = skb.groupby(["reason", "board"]).size()
    skip_heat = []
    for i, rs in enumerate(reason_order):
        for j, bd in enumerate(board_order):
            skip_heat.append([j, i, int(skh.get((rs, bd), 0))])
    skip_heat_meta = {"boards": board_order,
                      "reasons": ["前史不足20日", "辅源无成交额", "首日无基准", "除权/特殊日待核", "停牌复牌缺口"]}

    # 质量：2025 各板块日收益分布（箱线图，须线取 P1–P99，缩尾）
    box_ret = []
    for bd in board_order:
        v = ts.loc[ts["board"] == bd, "r"].to_numpy() * 100
        if len(v) == 0:
            continue
        q1, med, q3 = np.quantile(v, [0.25, 0.5, 0.75])
        lo, hi = np.quantile(v, [0.01, 0.99])
        box_ret.append({"board": bd, "value": [round(float(lo), 2), round(float(q1), 2), round(float(med), 2),
                                                round(float(q3), 2), round(float(hi), 2)],
                        "n": int(len(v)), "mean": round(float(v.mean()), 3)})

    # 异常检测：散点（r × 量比，按方法命中着色；随机抽 6,500 点）
    smp = ts.sample(n=6500, random_state=42)
    scatter = [{
        "r": round(float(x.r) * 100, 2), "vr": round(min(float(x.vol_ratio), 15.0), 2),
        "az": round(float(x.abs_z), 2), "sc": round(float(x.if_score), 3),
        "amp": round(float(x.amplitude) * 100, 2),
        "a": int(x.flag_A), "b": int(x.flag_B), "c": int(x.flag_C),
    } for x in smp.itertuples(index=False)]

    # 告警：行业 treemap（按告警数；含平均 |r|）
    ag = alert.assign(absr=alert["r"].abs() * 100).groupby("industry").agg(n=("sec_code", "size"), absr=("absr", "mean")).sort_values("n", ascending=False)
    treemap = [{"name": (k if isinstance(k, str) and k else "未分类"), "value": int(v["n"]), "absr": round(float(v["absr"]), 2)}
               for k, v in ag.head(20).iterrows()]

    # 告警：月份 × 星期 热力图
    ad = alert.copy()
    ad["d"] = pd.to_datetime(ad["trade_date"])
    ad["wd"] = ad["d"].dt.weekday
    ad["mo"] = ad["d"].dt.month
    wh = ad.groupby(["mo", "wd"]).size()
    wd_heat = [[int(mo) - 1, int(wd), int(wh.get((mo, wd), 0))] for mo in range(1, 13) for wd in range(5)]

    # 行业告警 Top12
    ind = alert.groupby("industry").size().sort_values(ascending=False).head(12)
    ind_list = [{"name": (k if isinstance(k, str) and k else "未分类"), "value": int(v)} for k, v in ind.items()]

    # 事件类型
    ev = alert["event"].value_counts().to_dict()
    event_list = [{"name": k, "value": int(v)} for k, v in ev.items()]

    overview = {
        "kpis": kpis, "funnel": funnel, "skip": skip, "baseline": baseline,
        "yearly": yearly, "daily": daily_list, "r_hist": r_hist,
        "industry_alerts": ind_list, "event_types": event_list,
        "state": cnt,
        "counts": {"input_lines": 9578764, "hf_rows": 4740964, "sina_rows": 4837800},
        "sankey": sankey, "month_heat": month_heat, "month_labels": month_labels, "method_short": method_short,
    }

    # ---------- quality ----------
    uni_map = {}
    for u in uni.itertuples(index=False):
        uni_map[str(u.sec_code)] = ("" if pd.isna(u.sec_name) else str(u.sec_name),
                                    "" if pd.isna(u.industry) else str(u.industry))
    q_abn = []
    for r in qsheet.itertuples(index=False):
        code = str(r.sec_code).strip().zfill(6) if str(r.sec_code).strip().isdigit() else str(r.sec_code).strip()
        nm, ind = uni_map.get(code, ("", ""))
        raw_ev = "" if pd.isna(r.evidence) else str(r.evidence)[:180]
        q_abn.append({
            "record_id": r.record_id, "sec_code": code, "sec_name": nm, "industry": ind,
            "trade_date": r.trade_date, "source": r.source, "reason": r.reason,
            "reason_cn": "%s（%s）" % (REASON_CN.get(r.reason, r.reason), r.reason),
            "evidence": raw_ev, "evidence_text": evidence_text(r.reason, raw_ev),
            "line_no": fmt_int_str(r.line_no), "disposition": r.disposition,
        })
    assert all(isinstance(x["sec_code"], str) and len(x["sec_code"]) == 6 for x in q_abn), "quality sec_code must keep leading zeros"
    assert all(x["reason_cn"] for x in q_abn)
    assert not any(v == "nan" for x in q_abn for v in (x["evidence"], x["evidence_text"], x["line_no"])), "quality rows still contain nan"
    assert all(re.fullmatch(r"\d+|—", x["line_no"]) for x in q_abn), [x["line_no"] for x in q_abn]
    quality = {
        "consistency": sc,
        "state": cnt,
        "qeval": qeval,
        "qreview": q_abn,
        "skip": skip,
        "baseline": baseline,
        "r_hist": r_hist,
        "skip_heat": skip_heat, "skip_heat_meta": skip_heat_meta, "box_ret": box_ret,
    }

    # ---------- anomaly ----------
    pv = pert[pert["experiment"] == "M_perturb"].copy()
    type_rows = pv[pv["subset"].str.startswith("type_")].copy()
    str_rows = pv[pv["subset"].str.startswith("strength_")].copy()
    overall_rows = pv[pv["subset"] == "all_injected_1pct"].copy()
    methods = ["A_fixed_0.11", "B_absZ_3", "C_iforest_q99"]
    mshort = {"A_fixed_0.11": "A 固定阈值", "B_absZ_3": "B 滚动Z", "C_iforest_q99": "C 孤立森林"}

    type_table = []
    for t in ("price", "volume", "joint"):
        row = {"type": {"price": "价格跳变", "volume": "放量", "joint": "量价联合"}[t]}
        for m in methods:
            x = type_rows[(type_rows["method"] == m) & (type_rows["subset"] == "type_" + t)]
            row[mshort[m]] = round(float(x["recall"].iloc[0]) * 100, 1) if len(x) else None
        type_table.append(row)

    str_table = []
    for s in sorted(str_rows["subset"].str.replace("strength_", "", regex=False).unique()):
        row = {"strength": s}
        for m in methods:
            x = str_rows[(str_rows["method"] == m) & (str_rows["subset"] == "strength_" + s)]
            row[mshort[m]] = round(float(x["recall"].iloc[0]) * 100, 1) if len(x) else None
        str_table.append(row)

    overall_table = []
    for m in methods:
        x = overall_rows[overall_rows["method"] == m].iloc[0]
        overall_table.append({"method": mshort[m], "precision": round(float(x["precision"]) * 100, 1),
                              "recall": round(float(x["recall"]) * 100, 1), "F1": round(float(x["F1"]) * 100, 1),
                              "TP": int(x["TP"]), "FP": int(x["FP"]), "FN": int(x["FN"])})
    eq_table = [{"method": mshort[m], "share": round(float(eq[eq["method"] == m]["precision"].iloc[0]) * 100, 2)}
                for m in methods]
    # 雷达：三方法六维（单位 %，同轴 0–45）
    radar_axes = ["精确率", "召回率", "F1", "价格类召回", "联合类召回", "等预算Top20占比"]
    radar_series = []
    for i, m in enumerate(mshort.values()):
        row = next(x for x in overall_table if x["method"] == m)
        tp_ = next(x for x in type_table if x["type"] == "价格跳变").get(m) or 0
        tj_ = next(x for x in type_table if x["type"] == "量价联合").get(m) or 0
        radar_series.append({"name": m, "value": [row["precision"], row["recall"], row["F1"], tp_, tj_, eq_table[i]["share"]]})
    radar = {"indicators": [{"name": a, "max": 45} for a in radar_axes], "series": radar_series}
    anomaly = {
        "flags": summary["flags_2025"], "overlap": summary["overlap"],
        "threshold": round(summary["threshold"], 4),
        "method_names": {"A": "固定阈值 |r|>11%", "B": "滚动 Z 分数 |Z|>3", "C": "孤立森林（2024 校准 q99）"},
        "type_table": type_table, "strength_table": str_table, "overall_table": overall_table,
        "equal_budget": eq_table,
        "perturbation": summary["perturbation"],
        "coverage": summary["coverage"],
        "daily": daily_list,
        "scatter": scatter, "radar": radar,
        "month_heat": month_heat, "month_labels": month_labels, "method_short": method_short,
    }

    # ---------- alerts ----------
    top = alert.sort_values("if_score", ascending=False).head(200)
    top_list = []
    for r in top.itertuples(index=False):
        top_list.append({
            "code": r.sec_code, "name": r.sec_name if isinstance(r.sec_name, str) else "",
            "date": r.trade_date, "board": r.board, "industry": r.industry if isinstance(r.industry, str) else "",
            "r_pct": round(float(r.r) * 100, 2), "amp": round(float(r.amplitude) * 100, 2),
            "vol_ratio": round(float(r.vol_ratio), 2), "amount_ratio": round(float(r.amount_ratio), 2),
            "abs_z": round(float(r.abs_z), 2), "if_score": round(float(r.if_score), 4),
            "hit": r.hit, "event": r.event, "review_status": r.review_status,
        })
    review = summary["review"]
    desk_counts = review.get("desk_check_counts") or {}
    review_desk = [{"name": re.split(r"[（(]", str(k))[0].strip(), "value": int(v)}
                   for k, v in sorted(desk_counts.items(), key=lambda kv: -int(kv[1]))]
    assert sum(x["value"] for x in review_desk) == int(review["union_unique"]) == 190, \
        "review desk_check_counts must sum to the 190 deduplicated samples"
    alerts = {
        "total": int(len(alert)), "top": top_list,
        "event_types": event_list, "industry_alerts": ind_list,
        "review_summary": review,
        "review_desk": review_desk,
        "review_sample": [{
            "code": r.sec_code, "name": r.sec_name, "date": r.trade_date,
            "r_pct": float(r.r_pct), "abs_z": float(r.abs_z), "if_score": float(r.if_score),
            "sampled_by": r.sampled_by, "desk_check": r.desk_check, "evidence": r.evidence,
        } for r in rev.head(60).itertuples(index=False)],
        "treemap": treemap, "wd_heat": wd_heat,
    }

    # ---------- performance ----------
    performance = {"available": bench is not None}
    if bench is not None:
        performance.update(bench)
        performance["per_million"] = [
            {"config": x["config"],
             "mr": round(x["mr_median"] / (x["actual_rows"] / 1e6), 1),
             "py": round(x.get("py_median", 0) / (x["actual_rows"] / 1e6), 2)}
            for x in bench["p1"]["rows"]]

    # ---------- hive 结果层 ----------
    hive = {"available": False}
    hpath = os.path.join(BASE, "data", "hive", "hive_results.json")
    if os.path.exists(hpath):
        hive = json.load(open(hpath, encoding="utf-8"))
        hive["available"] = True
        quality["trusted_year"] = hive.get("q6_trusted_year", [])

    dash = {"meta": {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     "title": "多源证券行情数据治理与自适应异常波动检测",
                     "subtitle": "Hadoop 三节点集群 · 公开行情数据集 zcxi/suju + 新浪财经 · 2022–2025"},
            "overview": overview, "quality": quality, "anomaly": anomaly,
            "alerts": alerts, "performance": performance, "hive": hive}
    with open(os.path.join(WEB, "data.js"), "w", encoding="utf-8") as f:
        f.write("window.DASH = " + json.dumps(dash, ensure_ascii=False) + ";\n")
    # 新版 SPA 的质量清单来自 DB（DB 的 quality 行没有证券名/行业），用同一份 universe 维度补名称；
    # 仅作为前端只读展示资产，不写数据库。
    os.makedirs(PUBLIC, exist_ok=True)
    qnames = {x["sec_code"]: {"name": x["sec_name"] or x["sec_code"], "industry": x["industry"]} for x in q_abn}
    assert all(x["sec_code"] in qnames for x in q_abn) and all(v["name"] for v in qnames.values())
    with open(os.path.join(PUBLIC, "quality_names.json"), "w", encoding="utf-8") as f:
        json.dump(qnames, f, ensure_ascii=False, indent=1)
    print("dashboard data written", os.path.getsize(os.path.join(WEB, "data.js")), "bytes")
    print("quality_names written", os.path.getsize(os.path.join(PUBLIC, "quality_names.json")), "bytes;", len(qnames), "codes")
    print("review_desk:", review_desk, "sum =", sum(x["value"] for x in review_desk))


if __name__ == "__main__":
    main()
