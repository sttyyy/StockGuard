#!/usr/bin/env bash
# Job2：可信底稿 → 有效交易日统计 + 20 日窗口时序特征（按证券分区、日期升序二次排序）
# 用法：bash ~/final_project/scripts/run_job2.sh [numReducers]
set -u
source ~/hadoop-lab/env.sh
cd ~/final_project || exit 1
REDUCERS="${1:-3}"
LOGFILE=logs/job2_features.log
sw=$(date +%s)
hadoop jar jars/featurebuilder.jar FeatureBuilder /data/stock/trusted/normal /data/stock/features "$REDUCERS" > "$LOGFILE" 2>&1
ec=$?
echo "JOB2_EXIT=$ec elapsed=$(( $(date +%s) - sw ))s"
grep -E 'completed successfully|failed with state|FEATURE|Map input records|Map output records|Reduce input records|Reduce output records|Bytes Read|Bytes Written|Spilled|Failed map tasks|Killed map tasks' "$LOGFILE" | tail -40
exit $ec
