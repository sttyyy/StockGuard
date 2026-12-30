#!/usr/bin/env bash
# Job1：全量原始分片（HF 主源 + 新浪辅源）→ 可信底稿 + 异常/重复/冲突分流
# 用法：bash ~/final_project/scripts/run_job1.sh [numReducers] [extra hadoop args...]
set -u
source ~/hadoop-lab/env.sh
cd ~/final_project || exit 1
REDUCERS="${1:-3}"
OUT="${2:-/data/stock/trusted}"
LOGFILE=logs/job1_trust.log
IN="/data/stock/raw/src=SRC_HF,/data/stock/raw/src=SRC_SINA"
sw=$(date +%s)
hadoop jar jars/trustbuilder.jar TrustBuilder "$IN" "$OUT" "$REDUCERS" > "$LOGFILE" 2>&1
ec=$?
echo "JOB1_EXIT=$ec elapsed=$(( $(date +%s) - sw ))s"
grep -E 'completed successfully|failed with state|TRUST|Map input records|Map output records|Reduce input records|Reduce output records|Bytes Read|Bytes Written|Spilled|Failed map tasks|Killed map tasks' "$LOGFILE" | tail -40
exit $ec
