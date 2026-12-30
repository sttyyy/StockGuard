#!/usr/bin/env bash
# P1 单机 Python 基线：与 BenchAgg 同规则、同 HF 分片输入；每档 1 预热 + 3 正式
set -u
cd ~/final_project || exit 1
OUT=data/bench/python_bench.csv
echo "config,rep,rows,valid,secs,rows_per_sec" > "$OUT"

run_one() {
  local cfg=$1 rep=$2; shift 2
  local res
  res=$(python3 src/eval/single_bench.py "$@" 2>/dev/null | tail -1)
  python3 - "$cfg" "$rep" "$res" >> "$OUT" <<'PY'
import sys, json
cfg, rep, s = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    j = json.loads(s)
    print("%s,%s,%s,%s,%s,%s" % (cfg, rep, j["rows"], j["valid"], j["secs"], j["rows_per_sec"]))
except Exception:
    print("%s,%s,,,, " % (cfg, rep))
PY
  echo "[$(date +%H:%M:%S)] single $cfg rep$rep: $res" >> data/bench/single_driver.log
}

for cfg in "10w:1" "50w:5" "100w:11" "300w:31" "470w:52"; do
  name=${cfg%%:*}; n=${cfg##*:}
  files=""
  for i in $(seq 1 "$n"); do files="$files data/shards_hf/part-$(printf '%05d' "$i").csv"; done
  for rep in 0 1 2 3; do
    run_one "$name" "$rep" $files
  done
done
echo "[$(date +%H:%M:%S)] single bench done" >> data/bench/single_driver.log
