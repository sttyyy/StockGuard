#!/usr/bin/env bash
# run_market_audit.sh — MarketAuditJob（选题2：可信日行情清洗审计 + 有效交易日统计）
# 在 master 上可重复运行：自动编译（源码比 jar 新或 FORCE_COMPILE=1）→ 提交 Hadoop 作业 → 保存日志/job id/counters。
#
# 用法：
#   bash run_market_audit.sh [OUT] [REDUCERS]
#   OUT 缺省：/data/stock/audit_s2_<YYYYmmdd_HHMMSS>（自动取不冲突的新目录）
#   REDUCERS 缺省：3（也可用环境变量 REDUCERS 覆盖）
# 环境变量覆盖：
#   INPUT=/data/stock/trusted/normal
#   CALENDAR=/data/stock/meta/trading_calendar.csv
#   AUDIT_HOME=$HOME/final_project/audit_s2     （源码/构建/jar 所在目录）
#   AUDIT_SRC=$AUDIT_HOME/src/clean/MarketAuditJob.java
#   AUDIT_JAR=$AUDIT_HOME/market_audit.jar
#   AUDIT_LOG_DIR=$HOME/final_project/audit_logs
#   FORCE_COMPILE=1                              （强制重新编译）
#
# 安全约束：
#   - OUT 在 HDFS 上已存在时直接非零退出（退出码 3），不删除、不覆盖任何已有目录；
#   - 不修改 /data/stock/trusted、/data/stock/meta 或任何既有输出；
#   - 每次运行写独立日志：$AUDIT_LOG_DIR/market_audit_<run_id>.log / .jobinfo / .counters.txt
set -u
set -o pipefail

ENV_SH="${ENV_SH:-$HOME/hadoop-lab/env.sh}"
if [ -f "$ENV_SH" ]; then
  # shellcheck disable=SC1090
  source "$ENV_SH"
fi

AUDIT_HOME="${AUDIT_HOME:-$HOME/final_project/audit_s2}"
SRC="${AUDIT_SRC:-$AUDIT_HOME/src/clean/MarketAuditJob.java}"
BUILD_DIR="${AUDIT_BUILD_DIR:-$AUDIT_HOME/build/classes}"
JAR="${AUDIT_JAR:-$AUDIT_HOME/market_audit.jar}"
LOG_DIR="${AUDIT_LOG_DIR:-$HOME/final_project/audit_logs}"
INPUT="${INPUT:-/data/stock/trusted/normal}"
CALENDAR="${CALENDAR:-/data/stock/meta/trading_calendar.csv}"
REDUCERS="${2:-${REDUCERS:-3}}"

if ! command -v hadoop >/dev/null 2>&1; then
  echo "ERROR: hadoop not found on PATH; source ~/hadoop-lab/env.sh first." >&2
  exit 5
fi

# ---------- 输出目录：缺省新时间戳目录；显式 OUT 已存在则拒绝 ----------
if [ -n "${1:-}" ]; then
  OUT="$1"
else
  STAMP="$(date +%Y%m%d_%H%M%S)"
  OUT="/data/stock/audit_s2_${STAMP}"
  n=1
  while hdfs dfs -test -e "$OUT" 2>/dev/null; do
    OUT="/data/stock/audit_s2_${STAMP}_${n}"
    n=$((n + 1))
  done
fi

if hdfs dfs -test -e "$OUT" 2>/dev/null; then
  echo "ERROR: HDFS output path already exists: $OUT" >&2
  echo "       run_market_audit.sh refuses to overwrite or delete an existing output directory." >&2
  echo "       choose a NEW output path or omit OUT to auto-generate a timestamped one." >&2
  exit 3
fi
if ! hdfs dfs -test -e "$INPUT" 2>/dev/null; then
  echo "ERROR: input path does not exist on HDFS: $INPUT" >&2
  exit 4
fi
if ! hdfs dfs -test -e "$CALENDAR" 2>/dev/null; then
  echo "ERROR: trading calendar does not exist on HDFS: $CALENDAR" >&2
  exit 4
fi

mkdir -p "$LOG_DIR" "$AUDIT_HOME"
RUN_ID="${RUN_ID:-$(date +%Y%m%d_%H%M%S)_$(basename "$OUT")}"
LOG="$LOG_DIR/market_audit_${RUN_ID}.log"
JOBINFO="$LOG_DIR/market_audit_${RUN_ID}.jobinfo"
COUNTERS="$LOG_DIR/market_audit_${RUN_ID}.counters.txt"
: > "$LOG"

{
  echo "=== MarketAuditJob run ${RUN_ID} ==="
  echo "HOST=$(hostname)"
  echo "START_LOCAL=$(date '+%Y-%m-%d %H:%M:%S %z')"
  echo "INPUT=${INPUT}"
  echo "OUTPUT=${OUT}"
  echo "CALENDAR=${CALENDAR}"
  echo "REDUCERS=${REDUCERS}"
  echo "AUDIT_HOME=${AUDIT_HOME}"
  echo "JAR=${JAR}"
  echo "LOG=${LOG}"
} >> "$LOG"

# ---------- 编译（源码变更/无 jar/FORCE_COMPILE=1 时） ----------
if [ "${FORCE_COMPILE:-0}" = "1" ] || [ ! -f "$JAR" ] || [ "$SRC" -nt "$JAR" ]; then
  {
    echo "=== BUILD $(date '+%Y-%m-%d %H:%M:%S') ==="
    echo "\$ javac -encoding UTF-8 -source 1.8 -target 1.8 -classpath \"\$(hadoop classpath)\" -d ${BUILD_DIR} ${SRC}"
  } >> "$LOG"
  rm -rf "$BUILD_DIR"
  mkdir -p "$BUILD_DIR"
  if ! javac -encoding UTF-8 -source 1.8 -target 1.8 -classpath "$(hadoop classpath)" -d "$BUILD_DIR" "$SRC" >> "$LOG" 2>&1; then
    echo "ERROR: javac failed; see $LOG" >&2
    tail -30 "$LOG" >&2
    exit 5
  fi
  if ! jar cf "$JAR" -C "$BUILD_DIR" . >> "$LOG" 2>&1; then
    echo "ERROR: jar packaging failed; see $LOG" >&2
    exit 5
  fi
  echo "BUILD_OK=1 jar=${JAR} bytes=$(stat -c %s "$JAR" 2>/dev/null || echo '?')" >> "$LOG"
  echo "[build] compiled ${SRC} -> ${JAR}"
else
  echo "BUILD_OK=0 (existing jar is up to date: ${JAR})" >> "$LOG"
  echo "[build] using existing jar ${JAR}"
fi

# ---------- 提交作业 ----------
START_EPOCH="$(date +%s)"
{
  echo "=== SUBMIT $(date '+%Y-%m-%d %H:%M:%S') ==="
  echo "CMD: hadoop jar ${JAR} MarketAuditJob ${INPUT} ${OUT} ${CALENDAR} ${REDUCERS}"
} >> "$LOG"

hadoop jar "$JAR" MarketAuditJob "$INPUT" "$OUT" "$CALENDAR" "$REDUCERS" >> "$LOG" 2>&1
EC=$?
END_EPOCH="$(date +%s)"
ELAPSED=$((END_EPOCH - START_EPOCH))

JOB_ID="$(grep -m1 -oE 'job_[0-9]+_[0-9]+' "$LOG" || true)"
APP_ID=""
if [ -n "$JOB_ID" ]; then
  APP_ID="application_${JOB_ID#job_}"
fi
SUCCESS_MARKER="absent"
if hdfs dfs -test -e "$OUT/_SUCCESS" 2>/dev/null; then
  SUCCESS_MARKER="present"
fi

# ---------- 保存 job id / counters ----------
# 1) 作业 main 在结束时打印的 MARKET_AUDIT_COUNTER 行（最可靠，直接来自 Job.getCounters）
grep -E '^MARKET_AUDIT_COUNTER' "$LOG" > "$COUNTERS" 2>/dev/null || true
# 2) 追加 Hadoop 日志末尾的完整 Counters 区块（含 Map/Reduce/Shuffle/FileSystem 计数）
{
  echo ""
  echo "=== hadoop Counters block (from $LOG) ==="
  awk '/^[[:space:]]*Counters:[[:space:]]*[0-9]+[[:space:]]*$/ {found=1} found {print}' "$LOG"
} >> "$COUNTERS"

{
  echo "RUN_ID=${RUN_ID}"
  echo "JOB_ID=${JOB_ID}"
  echo "YARN_APP_ID=${APP_ID}"
  echo "INPUT=${INPUT}"
  echo "OUTPUT=${OUT}"
  echo "CALENDAR=${CALENDAR}"
  echo "REDUCERS=${REDUCERS}"
  echo "EXIT_CODE=${EC}"
  echo "START_EPOCH=${START_EPOCH}"
  echo "END_EPOCH=${END_EPOCH}"
  echo "ELAPSED_SECONDS=${ELAPSED}"
  echo "SUCCESS_MARKER=${SUCCESS_MARKER}"
  echo "LOG=${LOG}"
  echo "COUNTERS=${COUNTERS}"
} > "$JOBINFO"

# 尝试记录 YARN RM 的 application 终态（非关键，失败不影响脚本退出码）
if [ -n "$APP_ID" ] && command -v curl >/dev/null 2>&1; then
  curl -s --max-time 8 "http://master:8088/ws/v1/cluster/apps/${APP_ID}" \
    -o "$LOG_DIR/market_audit_${RUN_ID}.app.json" 2>/dev/null || true
fi

if [ "$EC" -eq 0 ] && [ "$SUCCESS_MARKER" != "present" ]; then
  echo "ERROR: hadoop exited 0 but ${OUT}/_SUCCESS is missing" >&2
  EC=6
fi

echo "RUN_ID=${RUN_ID}"
echo "JOB_ID=${JOB_ID}"
echo "YARN_APP_ID=${APP_ID}"
echo "OUTPUT=${OUT}"
echo "EXIT_CODE=${EC} ELAPSED_SECONDS=${ELAPSED} SUCCESS_MARKER=${SUCCESS_MARKER}"
echo "LOG=${LOG}"
echo "JOBINFO=${JOBINFO}"
echo "COUNTERS=${COUNTERS}"
echo "--- AUDIT counters ---"
grep -E '^MARKET_AUDIT_COUNTER' "$LOG" | sed 's/^MARKET_AUDIT_COUNTER[[:space:]]*//' || true
echo "--- end ---"
exit "$EC"
