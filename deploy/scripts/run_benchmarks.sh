#!/usr/bin/env bash
# V2.0 性能实验驱动：P1 规模对照 / P2 并行度 / P4 压缩 / P3 输入布局（BenchAgg 同一基准作业）
# 设计：每个配置 预热 1 次 + 正式 3 次（rep 0..3）；记录 wall time 与 job id；JHS REST 用于取每任务耗时。
set -u
source ~/hadoop-lab/env.sh
cd ~/final_project || exit 1
mkdir -p data/bench logs

R=data/bench/runs.csv
if [ ! -f "$R" ]; then
  echo "phase,config,rep,job_id,wall_start_ms,wall_end_ms,wall_ms,exit_code" > "$R"
fi

hf_paths() {
  local n=$1 s=""
  for i in $(seq 1 "$n"); do
    local p=$(printf "/data/stock/raw/src=SRC_HF/part-%05d.csv" "$i")
    s="${s:+$s,}$p"
  done
  echo "$s"
}

run_one() {
  local phase=$1 cfg=$2 rep=$3 inp=$4 red=$5
  shift 5
  local out="/data/stock/bench/out_${phase}_${cfg}_${rep}"
  local log="logs/bench_${phase}_${cfg}_${rep}.log"
  local sw=$(date +%s%3N)
  hadoop jar jars/benchagg.jar BenchAgg "$inp" "$out" "$red" "$@" > "$log" 2>&1
  local ec=$?
  local ew=$(date +%s%3N)
  local jid=$(grep -m1 -oE 'Running job: job_[0-9_]+' "$log" | awk '{print $3}')
  echo "${phase},${cfg},${rep},${jid},${sw},${ew},$((ew-sw)),${ec}" >> "$R"
  hdfs dfs -rm -r -f "$out" >/dev/null 2>&1
  echo "[$(date +%H:%M:%S)] ${phase} ${cfg} rep${rep} -> $(( (ew-sw)/1000 ))s ${jid} ec=${ec}" >> data/bench/driver.log
}

echo "[$(date +%H:%M:%S)] bench driver start" >> data/bench/driver.log

# ---------------- P1 规模对照：10/50/100/300/470 万行 ----------------
for cfg in "10w:1" "50w:5" "100w:11" "300w:31" "470w:52"; do
  name=${cfg%%:*}; n=${cfg##*:}
  inp=$(hf_paths "$n")
  for rep in 0 1 2 3; do
    run_one P1 "$name" "$rep" "$inp" 3
  done
done

# ---------------- P2 并行度：固定 100 万行（HF shards 1-11），Reducer 1/2/3/6/9 ----------------
inp=$(hf_paths 11)
for r in 1 2 3 6 9; do
  for rep in 0 1 2 3; do
    run_one P2 "r${r}" "$rep" "$inp" "$r"
  done
done

# ---------------- P4 Map 输出压缩：同一 100 万行输入，无压缩 vs GzipCodec ----------------
for rep in 0 1 2 3; do
  run_one P4 "nocompress" "$rep" "$inp" 3
  run_one P4 "gzip" "$rep" "$inp" 3 \
    "mapreduce.map.output.compress=true" \
    "mapreduce.map.output.compress.codec=org.apache.hadoop.io.compress.GzipCodec"
done

# ---------------- P3 输入布局：同内容（HF shard1，100 只/96,690 行）三种投放方式 ----------------
for rep in 0 1 2 3; do
  run_one P3 "small_100files" "$rep" "/data/stock/bench/p3_small" 2
  run_one P3 "shard_1file" "$rep" "/data/stock/bench/p3_shard" 2
  run_one P3 "merged_1file" "$rep" "/data/stock/bench/p3_merged" 2
done

echo "[$(date +%H:%M:%S)] bench driver done" >> data/bench/driver.log
