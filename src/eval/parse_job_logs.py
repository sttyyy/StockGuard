# -*- coding: utf-8 -*-
"""从 Job1/Job2 的 hadoop 日志解析 Counter 与耗时摘要，存档为 JSON。"""
import json
import os
import re

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOGS = os.path.join(BASE, "logs")
MD = os.path.join(BASE, "data", "model")


def parse_counters(logfile, group):
    txt = open(logfile, encoding="utf-8", errors="replace").read()
    lines = txt.splitlines()
    out = {}
    for i, ln in enumerate(lines):
        if ln.strip() == group:
            for j in range(i + 1, min(i + 80, len(lines))):
                s = lines[j].strip()
                if not s or "=" not in s:
                    if s.startswith("File ") or s.startswith("Map-Reduce") or s == "":
                        break
                    continue
                k, v = s.split("=", 1)
                try:
                    out[k.strip()] = int(v.strip())
                except ValueError:
                    out[k.strip()] = v.strip()
            break
    return out


def parse_summary(logfile):
    txt = open(logfile, encoding="utf-8", errors="replace").read()
    res = {}
    for pat, key in [
        (r"Job (job_\S+) completed successfully", "job_id"),
        (r"Map input records=(\d+)", "map_input_records"),
        (r"Map output records=(\d+)", "map_output_records"),
        (r"Reduce input records=(\d+)", "reduce_input_records"),
        (r"Reduce output records=(\d+)", "reduce_output_records"),
        (r"Spilled Records=(\d+)", "spilled_records"),
        (r"Bytes Read=(\d+)", "bytes_read"),
        (r"Map output bytes=(\d+)", "map_output_bytes"),
        (r"Map output materialized bytes=(\d+)", "map_output_materialized_bytes"),
        (r"Reduce shuffle bytes=(\d+)", "reduce_shuffle_bytes"),
        (r"CPU time spent \(ms\)=(\d+)", "cpu_time_ms"),
        (r"Total time spent by all maps in occupied slots \(ms\)=(\d+)", "map_slot_ms"),
        (r"Total time spent by all reduces in occupied slots \(ms\)=(\d+)", "reduce_slot_ms"),
        (r"Total time spent by all map tasks \(ms\)=(\d+)", "map_task_ms"),
        (r"Total time spent by all reduce tasks \(ms\)=(\d+)", "reduce_task_ms"),
        (r"Data-local map tasks=(\d+)", "data_local_maps"),
        (r"Rack-local map tasks=(\d+)", "rack_local_maps"),
        (r"Launched map tasks=(\d+)", "launched_maps"),
        (r"Launched reduce tasks=(\d+)", "launched_reduces"),
        (r"Failed map tasks=(\d+)", "failed_maps"),
        (r"Killed map tasks=(\d+)", "killed_maps"),
    ]:
        m = re.search(pat, txt)
        if m:
            v = m.group(1)
            res[key] = v if key == "job_id" else int(v)
    return res


def main():
    os.makedirs(MD, exist_ok=True)
    j1 = parse_counters(os.path.join(LOGS, "job1_trust.log"), "TRUST")
    j2 = parse_counters(os.path.join(LOGS, "job2_features.log"), "FEATURE")
    s1 = parse_summary(os.path.join(LOGS, "job1_trust.log"))
    s2 = parse_summary(os.path.join(LOGS, "job2_features.log"))
    with open(os.path.join(MD, "counters_job1.json"), "w", encoding="utf-8") as f:
        json.dump(j1, f, ensure_ascii=False, indent=1)
    with open(os.path.join(MD, "counters_job2.json"), "w", encoding="utf-8") as f:
        json.dump(j2, f, ensure_ascii=False, indent=1)
    summary = {"job1": {**s1, "counters": j1}, "job2": {**s2, "counters": j2}}
    with open(os.path.join(MD, "jobs_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print("job1 counters:", j1)
    print("job2 counters:", j2)


if __name__ == "__main__":
    main()
