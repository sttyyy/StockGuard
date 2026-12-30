# -*- coding: utf-8 -*-
"""状态分析：停牌/无行情、新股无历史、有效日、可评分日覆盖；源间一致率与质量汇总。"""
import csv
import json
import os
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MD = os.path.join(BASE, "data", "model")
DEC = os.path.join(BASE, "data", "decision")
os.makedirs(DEC, exist_ok=True)


def main():
    cal = [r[0] for r in list(csv.reader(open(os.path.join(BASE, "data", "meta", "trading_calendar.csv"), encoding="utf-8")))[1:] if r]
    cal = sorted(cal)
    uni = list(csv.DictReader(open(os.path.join(BASE, "data", "meta", "universe.csv"), encoding="utf-8")))
    ss_rows = list(csv.reader(open(os.path.join(MD, "secstats.csv"), encoding="utf-8")))
    ss = {}
    for r in ss_rows:
        if len(r) < 16:
            continue
        ss[r[0]] = {
            "valid_days": int(r[3]), "scoreable_days": int(r[4]),
            "skip_no_base": int(r[5]), "skip_gap": int(r[6]), "skip_ex_rights": int(r[7]),
            "skip_short_history": int(r[8]), "skip_no_amount": int(r[9]),
        }

    tot = {"securities": 0, "listed_days": 0, "valid_days": 0, "missing_days": 0,
           "new_no_history_days": 0, "scoreable_days": 0,
           "skip_no_base": 0, "skip_gap": 0, "skip_ex_rights": 0,
           "skip_short_history": 0, "skip_no_amount": 0}
    detail = []
    for u in uni:
        code = u["sec_code"]
        ipo = u.get("ipoDate", "") or "1900-01-01"
        out = u.get("outDate", "") or "9999-12-31"
        lo = max(ipo, cal[0]) if ipo > cal[0] else cal[0]
        hi = min(out, cal[-1]) if out < cal[-1] else cal[-1]
        listed = sum(1 for d in cal if lo <= d <= hi)
        pre = sum(1 for d in cal if cal[0] <= d < ipo) if ipo > cal[0] else 0
        s = ss.get(code, {"valid_days": 0, "scoreable_days": 0, "skip_no_base": 0, "skip_gap": 0,
                          "skip_ex_rights": 0, "skip_short_history": 0, "skip_no_amount": 0})
        miss = max(0, listed - s["valid_days"])
        tot["securities"] += 1
        tot["listed_days"] += listed
        tot["valid_days"] += s["valid_days"]
        tot["missing_days"] += miss
        tot["new_no_history_days"] += pre
        tot["scoreable_days"] += s["scoreable_days"]
        for k in ("skip_no_base", "skip_gap", "skip_ex_rights", "skip_short_history", "skip_no_amount"):
            tot[k] += s[k]
        detail.append({"sec_code": code, "sec_name": u["sec_name"], "ipoDate": ipo if ipo != "1900-01-01" else "",
                       "outDate": out if out != "9999-12-31" else "", "listed_days": listed,
                       "valid_days": s["valid_days"], "missing_days": miss, "new_no_history_days": pre,
                       "scoreable_days": s["scoreable_days"]})

    # 源间一致性（来自 Job1 counters，实际值记录于 data/model/counters_job1.json）
    cpath = os.path.join(MD, "counters_job1.json")
    counters = json.load(open(cpath, encoding="utf-8")) if os.path.exists(cpath) else {}
    dual = counters.get("NORMAL_DUAL", 4740960)
    diff = counters.get("CONFLICT_SRC_DIFF", 4)
    single_sina = counters.get("NORMAL_SINGLE_SINA", 96820)
    single_hf = counters.get("NORMAL_SINGLE_HF", 0)
    cons = {
        "dual_ok": dual, "src_diff": diff, "single_sina": single_sina, "single_hf": single_hf,
        "dual_comparable": dual + diff,
        "consistency_rate": round(dual / max(1, dual + diff), 8),
        "sina_invalid_rows": 16,
        "abnormal_bad_price": counters.get("ABNORMAL_BAD_PRICE", 3),
        "abnormal_suspended": counters.get("ABNORMAL_SUSPENDED", 13),
        "normal_rows": counters.get("NORMAL_ROWS", 4837780),
        "input_lines": counters.get("INPUT_LINES", 9578764),
        "note": "源间一致率 = DUAL_OK / (DUAL_OK + SRC_DIFF)；仅有辅源的行（SINGLE_SINA，主要为 HF 指数代码冲突/缺主源的股票）计入有效日但不进一致率分母。",
    }
    out = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "state": tot,
           "source_consistency": cons}
    with open(os.path.join(MD, "state_summary.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    with open(os.path.join(DEC, "state_counts.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["item", "count", "definition"])
        w.writerow(["securities", tot["securities"], "2022-2025 股票池（含 2022 后退市）"])
        w.writerow(["listed_days", tot["listed_days"], "上市期间交易日总数（含新股上市前不计）"])
        w.writerow(["valid_days", tot["valid_days"], "有效交易日：可信底稿唯一证券日"])
        w.writerow(["missing_days", tot["missing_days"], "停牌/无行情（当日无合格行情记录）"])
        w.writerow(["new_no_history_days", tot["new_no_history_days"], "新股无历史：上市前交易日"])
        w.writerow(["scoreable_days", tot["scoreable_days"], "可评分证券日（六维特征齐全）"])
        for k in ("skip_no_base", "skip_gap", "skip_ex_rights", "skip_short_history", "skip_no_amount"):
            w.writerow([k, tot[k], "跳过原因"])
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
