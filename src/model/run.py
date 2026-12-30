# -*- coding: utf-8 -*-
"""V2.0 建模与评估：固定阈值 / 滚动 Z 分数 / 孤立森林 对比 + 扰动实验 + 等预算 Top-K + 复核清单。

输入（Job2 输出，位于 data/model/features/part-*.csv）：
  sec_code,trade_date,board,r,amplitude,vol_ratio,amount_ratio,hist_std,abs_z,close,volume,amount,z
时间切分：2022–2023 训练；2024 校准（IF 阈值=验证期分数第99百分位）；2025 只做最终测试。
输出（data/model/）：
  iforest.joblib, model_meta.json
  test_scores_2025.parquet
  metrics.csv                 全部评估指标（base / M 扰动 / 等预算 / R 复核）
  perturbation_detail.csv    按扰动类型与强度的召回 / 精确率 / F1
  equal_budget.csv           每日 Top-20 中注入样本占比（三种方法）
  review_sheet.csv           真实复核抽样清单（含证据）
  summary.json               大屏/文档用汇总
  daily_alerts.csv           2025 每日告警统计
  market_alert.csv           2025 命中任一种方法的证券日清单（供交付）
"""
import json
import os
import sys
import time
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn import __version__ as sklearn_version

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MD = os.path.join(BASE, "data", "model")
FEAT_DIR = os.path.join(MD, "features")
os.makedirs(MD, exist_ok=True)

FEATS = ["r", "amplitude", "vol_ratio", "amount_ratio", "hist_std", "abs_z"]
# Job2 输出无表头（MapReduce TextOutputFormat），列顺序固定：
FEATURE_COLS = ["sec_code", "trade_date", "board", "r", "amplitude", "vol_ratio", "amount_ratio",
                "hist_std", "abs_z", "close", "volume", "amount", "z"]
SECSTATS_COLS = ["sec_code", "sec_name", "board", "valid_days", "scoreable_days", "skip_no_base",
                 "skip_gap", "skip_ex_rights", "skip_short_history", "skip_no_amount", "skip_zero_std",
                 "first_date", "last_date", "mean_ret", "std_ret", "max_abs_ret"]
SEED = 42
A_THRESHOLD = 0.11
B_THRESHOLD = 3.0
K = 20
SAMPLE_TRAIN = 200000
BATCH = 50000
IF_PARAMS = dict(n_estimators=200, max_samples=256, contamination="auto", random_state=SEED, n_jobs=-1)


def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def load_features():
    files = sorted([os.path.join(FEAT_DIR, f) for f in os.listdir(FEAT_DIR) if f.endswith(".csv")])
    log("feature files: %d" % len(files))
    dfs = []
    for fp in files:
        d = pd.read_csv(fp, header=None, names=FEATURE_COLS,
                        dtype={"sec_code": str, "trade_date": str, "board": str})
        dfs.append(d)
    df = pd.concat(dfs, ignore_index=True)
    log("features rows=%d cols=%s" % (len(df), list(df.columns)))
    df["year"] = df["trade_date"].str[:4].astype(int)
    return df


def stratified_train_sample(train, n_total=SAMPLE_TRAIN, seed=SEED):
    """按年份和板块比例抽取至多 n_total 行训练样本。"""
    frac = min(1.0, n_total / len(train))
    parts = []
    for (yr, bd), g in train.groupby(["year", "board"], sort=True):
        n = max(1, int(round(len(g) * frac)))
        n = min(n, len(g))
        parts.append(g.sample(n=n, random_state=seed))
    out = pd.concat(parts, ignore_index=True)
    if len(out) > n_total:
        out = out.sample(n=n_total, random_state=seed).reset_index(drop=True)
    return out


def score_in_batches(model, X, batch=BATCH):
    out = np.empty(len(X), dtype=np.float64)
    for i in range(0, len(X), batch):
        out[i:i + batch] = -model.score_samples(X[i:i + batch])
    return out


def main():
    t0 = time.time()
    df = load_features()
    df = df.sort_values(["trade_date", "sec_code"]).reset_index(drop=True)

    # ---------------- 基础统计 / 覆盖率 ----------------
    n_all = len(df)
    year_counts = df["year"].value_counts().sort_index().to_dict()
    log("year counts: %s" % year_counts)

    train_df = df[df["year"].isin([2022, 2023])]
    valid_df = df[df["year"] == 2024]
    test_df = df[df["year"] == 2025].reset_index(drop=True)
    log("split: train=%d valid=%d test=%d" % (len(train_df), len(valid_df), len(test_df)))

    # ---------------- 训练 IsolationForest ----------------
    train_sample = stratified_train_sample(train_df)
    log("train sample=%d" % len(train_sample))
    Xtr = train_sample[FEATS].to_numpy(dtype=np.float64)
    model = IsolationForest(**IF_PARAMS)
    t1 = time.time()
    model.fit(Xtr)
    log("IF fit done %.1fs" % (time.time() - t1))

    # ---------------- 校准（2024 第99百分位） ----------------
    Xva = valid_df[FEATS].to_numpy(dtype=np.float64)
    s_valid = score_in_batches(model, Xva)
    threshold = float(np.quantile(s_valid, 0.99))
    log("validation score q99 threshold=%.6f (2024 n=%d)" % (threshold, len(s_valid)))

    # ---------------- 2025 测试 ----------------
    Xte = test_df[FEATS].to_numpy(dtype=np.float64)
    s_test = score_in_batches(model, Xte)
    flagA = np.abs(test_df["r"].to_numpy()) > A_THRESHOLD
    flagB = test_df["abs_z"].to_numpy() > B_THRESHOLD
    flagC = s_test > threshold
    log("2025 flags: A=%d B=%d C=%d (n=%d)" % (flagA.sum(), flagB.sum(), flagC.sum(), len(test_df)))

    test_out = test_df[["sec_code", "trade_date", "board", "r", "amplitude", "vol_ratio",
                        "amount_ratio", "hist_std", "abs_z", "z", "close", "volume", "amount"]].copy()
    test_out["if_score"] = s_test
    test_out["flag_A"] = flagA.astype(int)
    test_out["flag_B"] = flagB.astype(int)
    test_out["flag_C"] = flagC.astype(int)
    test_out.to_parquet(os.path.join(MD, "test_scores_2025.parquet"), index=False)

    # 模型与元数据
    joblib.dump(model, os.path.join(MD, "iforest.joblib"))
    meta = {
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "seed": SEED,
        "features": FEATS,
        "iforest_params": {k: v for k, v in IF_PARAMS.items() if k != "n_jobs"},
        "threshold": threshold,
        "threshold_rule": "2024 验证期 anomaly score 的第 99 百分位（阈值冻结，测试期不再调整）",
        "threshold_quantile": 0.99,
        "train_period": "2022-2023", "valid_period": "2024", "test_period": "2025",
        "train_sample_rows": int(len(train_sample)),
        "train_rows_available": int(len(train_df)),
        "valid_rows": int(len(valid_df)), "test_rows": int(len(test_df)),
        "valid_score_q50_q95_q99_max": [float(np.quantile(s_valid, q)) for q in (0.5, 0.95, 0.99)] + [float(s_valid.max())],
        "test_score_q50_q99_max": [float(np.quantile(s_test, 0.5)), float(np.quantile(s_test, 0.99)), float(s_test.max())],
        "sklearn_version": sklearn_version, "python_version": sys.version.split()[0],
        "numpy_version": np.__version__, "pandas_version": pd.__version__,
        "method_A": "|r| > 0.11",
        "method_B": "abs_z > 3",
        "method_C": "if_score > threshold",
        "year_counts": {str(k): int(v) for k, v in year_counts.items()},
        "rows_total_scoreable": int(n_all),
    }
    with open(os.path.join(MD, "model_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    # ---------------- 基础 2025 告警统计 ----------------
    metrics_rows = []
    base = {"experiment": "base_2025", "subset": "all_scoreable_2025", "method": ""}
    for name, fl in (("A_fixed_0.11", flagA), ("B_absZ_3", flagB), ("C_iforest_q99", flagC)):
        metrics_rows.append({
            "experiment": "base_2025", "method": name, "subset": "all_scoreable_2025",
            "threshold": {"A_fixed_0.11": A_THRESHOLD, "B_absZ_3": B_THRESHOLD, "C_iforest_q99": threshold}[name],
            "n_samples": int(len(test_df)), "n_injected": "", "TP": "", "FP": "", "FN": "",
            "precision": "", "recall": "", "F1": "", "flag_count": int(fl.sum()),
            "flag_rate": round(float(fl.mean()), 6), "notes": "2025 真实数据（无注入，仅报告警量与命中率）",
        })
    # 方法间重叠
    overlap = {
        "A": int(flagA.sum()), "B": int(flagB.sum()), "C": int(flagC.sum()),
        "A_and_B": int((flagA & flagB).sum()), "A_and_C": int((flagA & flagC).sum()),
        "B_and_C": int((flagB & flagC).sum()), "all_three": int((flagA & flagB & flagC).sum()),
        "any": int((flagA | flagB | flagC).sum()),
        "jaccard_A_B": round(float((flagA & flagB).sum() / max(1, (flagA | flagB).sum())), 4),
        "jaccard_A_C": round(float((flagA & flagC).sum() / max(1, (flagA | flagC).sum())), 4),
        "jaccard_B_C": round(float((flagB & flagC).sum() / max(1, (flagB | flagC).sum())), 4),
    }

    # ---------------- M：量价扰动实验 ----------------
    log("building perturbation experiment ...")
    rng = np.random.default_rng(SEED)
    n = len(test_df)
    n_inj = int(round(0.01 * n))
    sel = np.sort(rng.choice(n, size=n_inj, replace=False))
    perm = rng.permutation(n_inj)
    n1 = n_inj // 3
    idx_price = sel[perm[:n1]]
    idx_vol = sel[perm[n1:2 * n1]]
    idx_joint = sel[perm[2 * n1:]]
    p_types = np.array(["none"] * n, dtype=object)
    p_types[idx_price] = "price"
    p_types[idx_vol] = "volume"
    p_types[idx_joint] = "joint"
    y = (p_types != "none")

    r = test_df["r"].to_numpy(); amp = test_df["amplitude"].to_numpy()
    vr = test_df["vol_ratio"].to_numpy(); ar = test_df["amount_ratio"].to_numpy()
    hs = test_df["hist_std"].to_numpy(); az = test_df["abs_z"].to_numpy()
    zs = test_df["z"].to_numpy(); close = test_df["close"].to_numpy()

    p_choices = np.array([1.04, 1.08, 0.96, 0.92])
    v_choices = np.array([3.0, 6.0])
    pf = np.ones(n); vf = np.ones(n)
    pf[idx_price] = rng.choice(p_choices, size=len(idx_price))
    vf[idx_vol] = rng.choice(v_choices, size=len(idx_vol))
    pf[idx_joint] = rng.choice(p_choices, size=len(idx_joint))
    vf[idx_joint] = rng.choice(v_choices, size=len(idx_joint))

    r2 = (1.0 + r) * pf - 1.0
    amp2 = amp * pf
    vr2 = vr * vf
    ar2 = ar * pf * vf
    mean = r - zs * hs
    z2 = (r2 - mean) / hs
    az2 = np.abs(z2)
    X2 = np.column_stack([r2, amp2, vr2, ar2, hs, az2])
    s2 = s_test.copy()
    s2[sel] = -model.score_samples(X2[sel])
    flagA2 = np.abs(r2) > A_THRESHOLD
    flagB2 = az2 > B_THRESHOLD
    flagC2 = s2 > threshold

    # 扰动类型/强度标签
    strength = np.array([""] * n, dtype=object)
    strength[idx_price] = ["p%+d" % int(round((x - 1) * 100)) for x in pf[idx_price]]
    strength[idx_vol] = ["v%dx" % int(round(x)) for x in vf[idx_vol]]
    strength[idx_joint] = ["p%+d_v%dx" % (int(round((x - 1) * 100)), int(round(y_))) for x, y_ in zip(pf[idx_joint], vf[idx_joint])]

    pert_rows = []
    for mname, fl in (("A_fixed_0.11", flagA2), ("B_absZ_3", flagB2), ("C_iforest_q99", flagC2)):
        tp = int((fl & y).sum()); fn = int((~fl & y).sum()); fp = int((fl & ~y).sum())
        prec = tp / (tp + fp) if tp + fp else float("nan")
        rec = tp / (tp + fn) if tp + fn else float("nan")
        f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else float("nan")
        pert_rows.append({"experiment": "M_perturb", "method": mname, "subset": "all_injected_1pct",
                          "n_samples": n, "n_injected": int(y.sum()), "TP": tp, "FP": fp, "FN": fn,
                          "precision": round(prec, 4), "recall": round(rec, 4), "F1": round(f1, 4),
                          "flag_count": int(fl.sum()), "flag_rate": round(float(fl.mean()), 6),
                          "notes": "2025 测试集随机 1% 合格日注入量价扰动（三组等分）"})
        # 分类型
        for tname in ("price", "volume", "joint"):
            tm = (p_types == tname)
            tp_t = int((fl & tm).sum()); n_t = int(tm.sum())
            fp_all = fp
            prec_t = tp_t / (tp_t + fp_all) if tp_t + fp_all else float("nan")
            rec_t = tp_t / n_t if n_t else float("nan")
            f1_t = 2 * prec_t * rec_t / (prec_t + rec_t) if tp_t and prec_t == prec_t and rec_t == rec_t and prec_t + rec_t > 0 else float("nan")
            pert_rows.append({"experiment": "M_perturb", "method": mname, "subset": "type_" + tname,
                              "n_samples": n, "n_injected": n_t, "TP": tp_t, "FP": fp_all, "FN": n_t - tp_t,
                              "precision": round(prec_t, 4), "recall": round(rec_t, 4), "F1": round(f1_t, 4),
                              "flag_count": int(fl.sum()), "flag_rate": round(float(fl.mean()), 6),
                              "notes": "分类型（该类型注入样本的召回；精确率按全测试集 FP 计）"})
        # 分强度
        for st in sorted(set(strength[sel].tolist())):
            sm = (strength == st)
            tp_s = int((fl & sm).sum()); n_s = int(sm.sum())
            rec_s = tp_s / n_s if n_s else float("nan")
            pert_rows.append({"experiment": "M_perturb", "method": mname, "subset": "strength_" + st,
                              "n_samples": n, "n_injected": n_s, "TP": tp_s, "FP": "", "FN": n_s - tp_s,
                              "precision": "", "recall": round(rec_s, 4), "F1": "",
                              "flag_count": int(fl.sum()), "flag_rate": round(float(fl.mean()), 6),
                              "notes": "分层强度召回（扰动强度：" + st + "）"})
    metrics_rows.extend(pert_rows)

    # ---------------- 等预算 Top-K 对比 ----------------
    log("equal-budget top-%d ..." % K)
    scoreA = np.where(y, np.abs(r2), np.abs(r))
    scoreB = np.where(y, az2, az)
    scoreC = np.where(y, s2, s_test)
    dates = test_df["trade_date"].to_numpy()
    eq_rows = []
    for mname, sc in (("A_fixed_0.11", scoreA), ("B_absZ_3", scoreB), ("C_iforest_q99", scoreC)):
        shares = []
        per_day = {}
        order = np.lexsort((test_df["sec_code"].to_numpy(), -sc, dates))
        # 按日期分组取前 K
        df_tmp = pd.DataFrame({"date": dates, "score": sc, "code": test_df["sec_code"].to_numpy(), "y": y.astype(int)})
        df_tmp = df_tmp.sort_values(["date", "score", "code"], ascending=[True, False, True])
        top = df_tmp.groupby("date", sort=False).head(K)
        g = top.groupby("date")["y"].agg(["sum", "count"])
        shares = (g["sum"] / g["count"]).to_numpy()
        eq_rows.append({"experiment": "M_equal_budget_top20", "method": mname, "subset": "daily_top20",
                        "n_samples": int(len(g)), "n_injected": int(n_inj), "TP": int(g["sum"].sum()),
                        "FP": int(K * len(g) - g["sum"].sum()), "FN": "",
                        "precision": round(float(shares.mean()), 4), "recall": "",
                        "F1": "", "flag_count": int(K * len(g)), "flag_rate": round(float(shares.mean()), 4),
                        "notes": "每日按方法分数取 Top-20（等预算），指标=每日 Top-20 中注入样本占比的均值；随机基线≈1%"})
    metrics_rows.extend(eq_rows)

    # ---------------- R：真实复核抽样（2025 原始数据，无注入） ----------------
    log("review sheet ...")
    te = test_df
    sel_sets = {}
    idxA = np.lexsort((te["sec_code"].to_numpy(), -np.abs(te["r"].to_numpy())))[:50]
    idxB = np.lexsort((te["sec_code"].to_numpy(), -te["abs_z"].to_numpy()))[:50]
    idxC = np.lexsort((te["sec_code"].to_numpy(), -s_test))[:50]
    flagged_any = flagA | flagB | flagC
    non_alert_idx = np.where(~flagged_any)[0]
    rr = np.random.default_rng(SEED)
    idxR = rr.choice(non_alert_idx, size=min(50, len(non_alert_idx)), replace=False)
    sel_sets = {"A_top50": idxA, "B_top50": idxB, "C_top50": idxC, "random50_non_alert": idxR}
    union = {}
    for k, arr in sel_sets.items():
        for i in arr:
            union.setdefault(int(i), set()).add(k)
    uni = pd.read_csv(os.path.join(BASE, "data", "meta", "universe.csv"), dtype={"sec_code": str})
    name_map = uni.set_index("sec_code")[["sec_name", "industry"]].to_dict("index")
    rev = []
    for i, ks in union.items():
        row = te.iloc[i]
        nm = name_map.get(row["sec_code"], {"sec_name": "", "industry": ""})
        rev.append({
            "sec_code": row["sec_code"], "trade_date": row["trade_date"], "sec_name": nm["sec_name"],
            "industry": nm["industry"], "board": row["board"],
            "r_pct": round(float(row["r"]) * 100, 2), "amplitude_pct": round(float(row["amplitude"]) * 100, 2),
            "vol_ratio": round(float(row["vol_ratio"]), 2), "amount_ratio": round(float(row["amount_ratio"]), 2),
            "hist_std_pct": round(float(row["hist_std"]) * 100, 2), "abs_z": round(float(row["abs_z"]), 2),
            "if_score": round(float(s_test[i]), 4), "if_threshold": round(threshold, 4),
            "hit_A": int(flagA[i]), "hit_B": int(flagB[i]), "hit_C": int(flagC[i]),
            "sampled_by": "|".join(sorted(ks)),
            "evidence": "涨跌幅 %+.2f%%，振幅 %.2f%%，量比 %.2f，额比 %.2f，历史波动 %.2f%%，|Z|=%.2f，IF 分数 %.4f（阈值 %.4f）"
                        % (round(float(row["r"]) * 100, 2), round(float(row["amplitude"]) * 100, 2),
                           float(row["vol_ratio"]), float(row["amount_ratio"]), float(row["hist_std"]) * 100,
                           float(row["abs_z"]), float(s_test[i]), threshold),
            "review_status": "待人工复核",
            "desk_check": ("超出涨跌停幅度/异动待核" if abs(float(row["r"])) > 0.095 else
                           ("放量异动（量比≥3）" if float(row["vol_ratio"]) >= 3 else
                            ("高波动（|Z|≥4.5）" if float(row["abs_z"]) >= 4.5 else "待人工结合公告复核"))),
        })
    rev_df = pd.DataFrame(rev).sort_values(["sampled_by", "if_score"], ascending=[True, False])
    rev_df.to_csv(os.path.join(MD, "review_sheet.csv"), index=False, encoding="utf-8-sig")
    review_summary = {
        "selected_total": int(len(rev_df)), "union_unique": int(len(rev_df)),
        "counts": {k: int(len(v)) for k, v in sel_sets.items()},
        "overlap": {k: int(sum(1 for s in union.values() if k in s)) for k in sel_sets},
        "review_status_counts": rev_df["review_status"].value_counts().to_dict(),
        "desk_check_counts": rev_df["desk_check"].value_counts().to_dict(),
        "note": "真实复核为人工盲审环节：本表已完成抽样、去重、证据整理与案头初筛；最终确认/误报/待定由人工复核回填。",
    }
    metrics_rows.append({"experiment": "R_review", "method": "A/B/C_top50+random50", "subset": "review_sample",
                         "n_samples": int(len(rev_df)), "n_injected": "", "TP": "", "FP": "", "FN": "",
                         "precision": "", "recall": "", "F1": "", "flag_count": int(flagged_any.sum()),
                         "flag_rate": round(float(flagged_any.mean()), 6),
                         "notes": "真实复核抽样：待人工复核 %d 条（确认/误报/待定待回填）" % len(rev_df)})

    # ---------------- 日度告警 / 清单 ----------------
    daily = pd.DataFrame({
        "trade_date": test_df["trade_date"], "r": test_df["r"], "flagA": flagA.astype(int),
        "flagB": flagB.astype(int), "flagC": flagC.astype(int), "if_score": s_test,
        "abs_z": test_df["abs_z"].to_numpy(), "vol_ratio": test_df["vol_ratio"].to_numpy(),
    })
    dg = daily.groupby("trade_date").agg(
        n_stocks=("r", "size"), mean_r=("r", "mean"), up_ratio=("r", lambda x: float((x > 0).mean())),
        alerts_A=("flagA", "sum"), alerts_B=("flagB", "sum"), alerts_C=("flagC", "sum"),
        mean_absz=("abs_z", "mean"), mean_score=("if_score", "mean"),
    ).reset_index()
    dg["mean_r"] = dg["mean_r"].round(6); dg["up_ratio"] = dg["up_ratio"].round(4)
    dg["mean_absz"] = dg["mean_absz"].round(4); dg["mean_score"] = dg["mean_score"].round(4)
    dg.to_csv(os.path.join(MD, "daily_alerts.csv"), index=False, encoding="utf-8-sig")

    anyflag = flagA | flagB | flagC
    ma = test_out.loc[anyflag].copy()
    ma["sec_name"] = ma["sec_code"].map(lambda c: name_map.get(c, {}).get("sec_name", ""))
    ma["industry"] = ma["sec_code"].map(lambda c: name_map.get(c, {}).get("industry", ""))
    ma["hit"] = np.where(flagA[anyflag], "A", "") + np.where(flagB[anyflag], "B", "") + np.where(flagC[anyflag], "C", "")
    ma["event"] = np.where(ma["r"].abs() > 0.095, "大幅波动",
                           np.where(ma["vol_ratio"] > 3, "放量异动",
                                    np.where(ma["abs_z"] > 4.5, "高波动", "量价异动待核")))
    ma["review_status"] = "待人工复核"
    ma = ma.sort_values("if_score", ascending=False)
    ma.to_csv(os.path.join(MD, "market_alert_2025.csv"), index=False, encoding="utf-8-sig")

    # ---------------- 写 metrics / summary ----------------
    mdf = pd.DataFrame(metrics_rows)
    mdf.to_csv(os.path.join(MD, "metrics.csv"), index=False, encoding="utf-8-sig")
    pd.DataFrame(pert_rows).to_csv(os.path.join(MD, "perturbation_detail.csv"), index=False, encoding="utf-8-sig")
    pd.DataFrame(eq_rows).to_csv(os.path.join(MD, "equal_budget.csv"), index=False, encoding="utf-8-sig")

    # 覆盖率：从 Job2 secstats 汇总（若已下载）
    sec_path = os.path.join(MD, "secstats.csv")
    coverage = {}
    if os.path.exists(sec_path):
        ss = pd.read_csv(sec_path, header=None, names=SECSTATS_COLS, dtype={"sec_code": str})
        coverage = {
            "securities": int(len(ss)),
            "valid_days_total": int(ss["valid_days"].sum()),
            "scoreable_days_total": int(ss["scoreable_days"].sum()),
            "scoreable_rate": round(float(ss["scoreable_days"].sum() / max(1, ss["valid_days"].sum())), 4),
            "skip_no_base": int(ss["skip_no_base"].sum()), "skip_gap": int(ss["skip_gap"].sum()),
            "skip_ex_rights": int(ss["skip_ex_rights"].sum()), "skip_short_history": int(ss["skip_short_history"].sum()),
            "skip_no_amount": int(ss["skip_no_amount"].sum()), "skip_zero_std": int(ss["skip_zero_std"].sum()),
        }

    summary = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "seed": SEED,
        "rows": {"total_scoreable": int(n_all), "train_2022_2023": int(len(train_df)),
                 "valid_2024": int(len(valid_df)), "test_2025": int(len(test_df))},
        "year_counts": meta["year_counts"],
        "threshold": threshold, "iforest_params": meta["iforest_params"],
        "flags_2025": {"A": int(flagA.sum()), "B": int(flagB.sum()), "C": int(flagC.sum()),
                       "any": int((flagA | flagB | flagC).sum())},
        "overlap": overlap,
        "coverage": coverage,
        "perturbation": {"n_injected": int(y.sum()), "n_price": int((p_types == "price").sum()),
                         "n_volume": int((p_types == "volume").sum()), "n_joint": int((p_types == "joint").sum())},
        "equal_budget_top20": {r["method"]: r["precision"] for r in eq_rows},
        "review": review_summary,
        "files": ["iforest.joblib", "model_meta.json", "test_scores_2025.parquet", "metrics.csv",
                  "perturbation_detail.csv", "equal_budget.csv", "review_sheet.csv",
                  "daily_alerts.csv", "market_alert_2025.csv"],
    }
    with open(os.path.join(MD, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    log("ALL DONE %.1fs" % (time.time() - t0))
    print(json.dumps({k: summary[k] for k in ("flags_2025", "equal_budget_top20")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
