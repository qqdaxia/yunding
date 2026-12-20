#!/usr/bin/env bash
# 日更/小时采集调度脚本（TFT 19.2 / 韩服 match-v1）
#
# 两种模式：
#   - legacy（默认）：逐局落 raw/matches/，末尾由 expand.py 做显式并集合入 raw/matches.json；
#     与 run_all.sh 共用 .run.lock，行为与本脚本历史版本一致；
#   - hourly：只写 raw/incremental/dt=<YYYY-MM-DD>/hour=<HH>/ 并封口，不碰 raw/matches/、
#     raw/matches_riot/、raw/matches.json；使用分区写锁 state/locks/partition.<dt>.<HH>.lock，
#     不取 .run.lock，可与日重建合并并行。
#
# 用法：
#   scripts/daily_collect.sh [--mode legacy|hourly] [--date YYYY-MM-DD] [--cap N] [--budget-sec N] [--dry-run]
#
# 退出码：0 成功/预算内正常结束；1 参数或运行错误；2 密钥失效(401/403)；
#         3 已有任务占用锁（legacy 为 .run.lock，hourly 为分区写锁）；
#         4 合并守卫或分区封口/冲突失败
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/.."
ROOT=$(pwd)
TZ_CST=Asia/Shanghai

usage() {
  cat <<'USAGE'
用法: scripts/daily_collect.sh [选项]
  --mode legacy|hourly 采集模式，默认 legacy（旧路径）；hourly 只写 raw/incremental/ 分区
  --date YYYY-MM-DD   采集窗口起点（CST 00:00），默认昨天（00:10 运行时即前一天）
  --cap N             本次最多新增对局数，默认 600
  --budget-sec N      本次时间预算（秒），默认 1800；到点发 SIGINT，expand.py 仍会封口/合并
  --dry-run           只解析参数/检查密钥/打印将执行命令，不联网、不写文件
  -h, --help          显示本帮助

说明：legacy 同一 --date 重复运行会命中 raw/by_puuid/<date>/ 缓存并跳过已有对局；
      hourly 按运行时刻 CST 落分区（dt/hour），缓存隔离到 raw/by_puuid/<YYYYMMDD-HH>/，
      主 raw 由随后日重建的 merge_incremental 合并。
USAGE
}

die()  { echo "ERROR $*" >&2; exit 2; }
warn() { echo "WARN $*" >&2; }

DATE=$(TZ="$TZ_CST" date -d 'yesterday' +%F)
CAP=600
BUDGET=1800
DRY=0
MODE=legacy

while [ $# -gt 0 ]; do
  case "$1" in
    --mode)        MODE=${2:?--mode 缺少取值}; shift 2 ;;
    --mode=*)      MODE=${1#*=}; shift ;;
    --date)        DATE=${2:?--date 缺少取值}; shift 2 ;;
    --date=*)      DATE=${1#*=}; shift ;;
    --cap)         CAP=${2:?--cap 缺少取值}; shift 2 ;;
    --cap=*)       CAP=${1#*=}; shift ;;
    --budget-sec)  BUDGET=${2:?--budget-sec 缺少取值}; shift 2 ;;
    --budget-sec=*) BUDGET=${1#*=}; shift ;;
    --dry-run)     DRY=1; shift ;;
    -h|--help)     usage; exit 0 ;;
    *)             usage >&2; die "未知参数: $1" ;;
  esac
done

case "$MODE" in
  legacy|hourly) ;;
  *) die "--mode 需为 legacy 或 hourly，收到: $MODE" ;;
esac
case "$DATE" in
  [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;;
  *) die "--date 需为 YYYY-MM-DD，收到: $DATE" ;;
esac
date -d "$DATE" +%F >/dev/null 2>&1 || die "无效日期: $DATE"
case "$CAP" in ''|*[!0-9]*) die "--cap 需为正整数，收到: $CAP" ;; esac
[ "$CAP" -gt 0 ] || die "--cap 需大于 0"
case "$BUDGET" in ''|*[!0-9]*) die "--budget-sec 需为正整数，收到: $BUDGET" ;; esac
[ "$BUDGET" -ge 60 ] || die "--budget-sec 至少 60 秒（expand.py 单请求间隔 1.25s）"

KEY_FILE="$ROOT/state/riot.key"
COLLECT="$ROOT/src/expand.py"
[ -f "$COLLECT" ] || die "缺少采集脚本: $COLLECT"
[ -f "$KEY_FILE" ] || die "缺少密钥文件: $KEY_FILE（由运维人工放置，0600，不入库）"

KEY=$(tr -d ' \t\r\n' < "$KEY_FILE")
[ -n "$KEY" ] || die "密钥文件为空: $KEY_FILE"
KEY_LEN=${#KEY}
PERM=$(stat -c '%a' "$KEY_FILE" 2>/dev/null || echo '?')
[ "$PERM" = "600" ] || warn "$KEY_FILE 权限为 $PERM，建议 chmod 600"

python3 -c 'import json,sys; json.load(open(sys.argv[1], encoding="utf-8"))' "$ROOT/config.json" \
  || die "config.json 解析失败"
INTERVAL=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("request_interval_sec", "?"))' "$ROOT/config.json")

START_TS=$(TZ="$TZ_CST" date -d "$DATE 00:00:00" +%s)
START_HUMAN=$(TZ="$TZ_CST" date -d "$DATE 00:00:00" '+%F %T %Z')
PART_FILES=0; PART_WRITTEN=0; PART_SKIPPED=0; PART_REJECTED=0; PART_SEALED=0

if [ "$MODE" = "hourly" ]; then
  PART_DT=$(TZ="$TZ_CST" date +%F)
  PART_HOUR=$(TZ="$TZ_CST" date +%H)
  PART_DIR="$ROOT/raw/incremental/dt=$PART_DT/hour=$PART_HOUR"
  RUN_TAG="${PART_DT//-/}-$PART_HOUR"
  CACHE_DIR="$ROOT/raw/by_puuid/$RUN_TAG"
  LOG="$ROOT/logs/hourly_collect_${PART_DT}_${PART_HOUR}.log"
  SUMMARY_DIR="$ROOT/state/daily_collect"
  SUMMARY="$SUMMARY_DIR/hourly_${PART_DT}_${PART_HOUR}.json"
  LOCK="$ROOT/state/locks/partition.${PART_DT}.${PART_HOUR}.lock"
  BEFORE=0
  if [ -d "$PART_DIR" ]; then
    BEFORE=$(find "$PART_DIR" -maxdepth 1 -type f -name '*.json' ! -name '_*' ! -name '.*' 2>/dev/null | wc -l | tr -d ' ')
  fi
  [ -n "$BEFORE" ] || BEFORE=0
  TARGET=$CAP
  SEALED_COUNT=0
  if [ -d "$ROOT/raw/incremental" ]; then
    SEALED_COUNT=$(find "$ROOT/raw/incremental" -type f -name '_SUCCESS' 2>/dev/null | wc -l | tr -d ' ')
  fi
  [ -n "$SEALED_COUNT" ] || SEALED_COUNT=0
else
  MATCH_DIR="$ROOT/raw/matches"
  CACHE_DIR="$ROOT/raw/by_puuid/$DATE"
  LOG="$ROOT/logs/daily_collect_$DATE.log"
  SUMMARY_DIR="$ROOT/state/daily_collect"
  SUMMARY="$SUMMARY_DIR/$DATE.json"
  LOCK="$ROOT/.run.lock"
  BEFORE=0
  if [ -d "$MATCH_DIR" ]; then
    BEFORE=$(find "$MATCH_DIR" -maxdepth 1 -name '*.json' -type f 2>/dev/null | wc -l | tr -d ' ')
  fi
  [ -n "$BEFORE" ] || BEFORE=0
  TARGET=$((BEFORE + CAP))
fi
CACHE_NOTE="（不存在，本次会按选手抓 id）"
[ -d "$CACHE_DIR" ] && CACHE_NOTE="（已存在，同一标签重跑将复用缓存，新增 0）"

if [ "$DRY" = 1 ]; then
  if [ "$MODE" = "hourly" ]; then
    cat <<EOF
=== daily_collect dry-run（不联网、不写文件） ===
采集模式     : hourly
项目根目录   : $ROOT
采集窗口     : $DATE 00:00 CST 起（epoch $START_TS）
目标分区     : raw/incremental/dt=$PART_DT/hour=$PART_HOUR
目标分区已有 : $BEFORE 个对局文件（跳过基数）
已封口分区   : $SEALED_COUNT
本次上限 cap : $CAP → MAX_NEW_MATCHES=$CAP
时间预算     : ${BUDGET}s（到点 SIGINT，expand.py 的 finally 仍会封口）
限速         : config request_interval_sec=$INTERVAL（单线程，约 $(python3 -c "print(round(1/float('$INTERVAL'),2))" 2>/dev/null || echo '?') 请求/秒，远低于 20/s 上限）
密钥         : 存在 $KEY_FILE（长度 $KEY_LEN，权限 $PERM，内容不回显）
by-puuid 缓存: raw/by_puuid/$RUN_TAG $CACHE_NOTE
分区写锁     : $LOCK（不取 .run.lock，可与日重建并行）
日志         : $LOG
运行汇总     : $SUMMARY
dry-run 新增 : 0（不联网、不执行 expand）
dry-run 跳过 : 0（未产生实际抓取/写入）
将执行命令（dry-run 不执行，密钥以 *** 代替）：
  cd $ROOT
  RGAPI_KEY=*** RUN_TAG=$RUN_TAG START_TIME=$START_TS MAX_NEW_MATCHES=$CAP TARGET_MATCHES=$TARGET \\
    PARTITION_DT=$PART_DT PARTITION_HOUR=$PART_HOUR \\
    timeout --signal=INT --kill-after=120 ${BUDGET}s python3 -u src/expand.py --from-partitions
后续步骤（由调度或人工触发，本脚本不执行）：
  ./run_all.sh   # 先 merge_incremental，再 filter_raw / store / eval / audit / release_check
dry-run OK（未创建任何文件）
EOF
  else
    cat <<EOF
=== daily_collect dry-run（不联网、不写文件） ===
采集模式     : legacy
项目根目录   : $ROOT
采集窗口     : $DATE 00:00 CST 起（epoch $START_TS）
当前对局数   : $BEFORE 个文件（$MATCH_DIR，跳过基数）
本次上限 cap : $CAP → TARGET_MATCHES=$TARGET
时间预算     : ${BUDGET}s（到点 SIGINT，expand.py 的 finally 仍会合并）
限速         : config request_interval_sec=$INTERVAL（单线程，约 $(python3 -c "print(round(1/float('$INTERVAL'),2))" 2>/dev/null || echo '?') 请求/秒，远低于 20/s 上限）
密钥         : 存在 $KEY_FILE（长度 $KEY_LEN，权限 $PERM，内容不回显）
by-puuid 缓存: raw/by_puuid/$DATE $CACHE_NOTE
互斥锁       : $LOCK（与 run_all.sh 同一把锁，先采集后汇总）
日志         : $LOG
运行汇总     : $SUMMARY
dry-run 新增 : 0（不联网、不执行 expand）
dry-run 跳过 : 0（未产生实际抓取/写入）
将执行命令（dry-run 不执行，密钥以 *** 代替）：
  cd $ROOT
  RGAPI_KEY=*** RUN_TAG=$DATE START_TIME=$START_TS TARGET_MATCHES=$TARGET \\
    timeout --signal=INT --kill-after=120 ${BUDGET}s python3 -u src/expand.py
后续步骤（由调度或人工触发，本脚本不执行）：
  ./run_all.sh   # 先 merge_incremental，再 filter_raw / store / eval / audit / release_check
dry-run OK（未创建任何文件）
EOF
  fi
  exit 0
fi

mkdir -p "$ROOT/logs" "$SUMMARY_DIR" "$ROOT/raw/by_puuid"
if [ "$MODE" = "hourly" ]; then
  mkdir -p "$ROOT/state/locks" "$ROOT/raw/incremental"
fi
log() { printf '%s %s\n' "$(TZ="$TZ_CST" date '+%F %T')" "$*" | tee -a "$LOG"; }

exec 9>"$LOCK"
if [ "$MODE" = "hourly" ]; then
  flock -n 9 || { echo "PARTITION_BUSY 已有任务持有 $LOCK（同一小时分区正在写入），本次退出"; exit 3; }
else
  flock -n 9 || { echo "RUN_BUSY 已有任务持有 $LOCK（run_all.sh 或另一次采集），本次退出"; exit 3; }
fi

# 本次运行的独立输出（重跑时不去匹配旧日志里的 401/429）
RUN_OUT=$(mktemp "$ROOT/logs/.daily_collect_${DATE}.XXXXXX")
trap 'rm -f "$RUN_OUT"' EXIT

STARTED=$(TZ="$TZ_CST" date '+%FT%T%:z')
KEY_MTIME=$(TZ="$TZ_CST" date -r "$KEY_FILE" '+%FT%T%:z' 2>/dev/null || echo '?')
if [ "$MODE" = "hourly" ]; then
  log "DAILY_COLLECT_START mode=hourly date=$DATE cap=$CAP budget_sec=$BUDGET before=$BEFORE target=$TARGET partition=raw/incremental/dt=$PART_DT/hour=$PART_HOUR key=present(len=$KEY_LEN,perm=$PERM,mtime=$KEY_MTIME)"
else
  log "DAILY_COLLECT_START mode=legacy date=$DATE cap=$CAP budget_sec=$BUDGET before=$BEFORE target=$TARGET key=present(len=$KEY_LEN,perm=$PERM,mtime=$KEY_MTIME)"
fi

set +e
if [ "$MODE" = "hourly" ]; then
  RGAPI_KEY="$KEY" RUN_TAG="$RUN_TAG" START_TIME="$START_TS" MAX_NEW_MATCHES="$CAP" TARGET_MATCHES="$TARGET" \
    PARTITION_DT="$PART_DT" PARTITION_HOUR="$PART_HOUR" \
    timeout --signal=INT --kill-after=120 "${BUDGET}s" python3 -u "$COLLECT" --from-partitions 2>&1 | tee -a "$LOG" "$RUN_OUT"
else
  RGAPI_KEY="$KEY" RUN_TAG="$DATE" START_TIME="$START_TS" TARGET_MATCHES="$TARGET" \
    timeout --signal=INT --kill-after=120 "${BUDGET}s" python3 -u "$COLLECT" 2>&1 | tee -a "$LOG" "$RUN_OUT"
fi
rcee=${PIPESTATUS[0]}
set -e
rc=${rcee:-1}

if [ "$MODE" = "hourly" ]; then
  AFTER=0
  if [ -d "$PART_DIR" ]; then
    AFTER=$(find "$PART_DIR" -maxdepth 1 -type f -name '*.json' ! -name '_*' ! -name '.*' 2>/dev/null | wc -l | tr -d ' ')
  fi
  [ -n "$AFTER" ] || AFTER=0
  NEW=$((AFTER - BEFORE))
  PART_FILES=0; PART_WRITTEN=0; PART_SKIPPED=0; PART_REJECTED=0; PART_SEALED=0
  if [ -f "$PART_DIR/_manifest.json" ]; then
    read -r PART_FILES PART_WRITTEN PART_SKIPPED PART_REJECTED PART_SEALED < <(python3 -c '
import json, os, sys
p = sys.argv[1]
try:
    m = json.load(open(os.path.join(p, "_manifest.json"), encoding="utf-8"))
    c = m.get("counts") or {}
    r = c.get("rejected") or {}
    print(len(m.get("files") or []), c.get("written", 0), c.get("skipped_existing", 0),
          sum(r.values()) if isinstance(r, dict) else 0,
          1 if os.path.exists(os.path.join(p, "_SUCCESS")) else 0)
except Exception:
    print(0, 0, 0, 0, 0)
' "$PART_DIR")
  fi
else
  AFTER=0
  if [ -d "$MATCH_DIR" ]; then
    AFTER=$(find "$MATCH_DIR" -maxdepth 1 -name '*.json' -type f 2>/dev/null | wc -l | tr -d ' ')
  fi
  [ -n "$AFTER" ] || AFTER=0
  NEW=$((AFTER - BEFORE))
fi
FINISHED=$(TZ="$TZ_CST" date '+%FT%T%:z')

REASON=ok
EXIT=0
if grep -qE '^(401|403) |AUTH_FAIL' "$RUN_OUT" 2>/dev/null; then
  REASON=auth_fail; EXIT=2
elif [ "$MODE" = "hourly" ]; then
  if grep -q 'PARTITION_CONFLICT' "$RUN_OUT" 2>/dev/null; then
    REASON=partition_conflict; EXIT=4
  elif grep -qE 'PARTITION_SEAL_FAIL|PARTITION_KEY_INVALID|MERGE_LOCK_BUSY' "$RUN_OUT" 2>/dev/null; then
    REASON=partition_fail; EXIT=4
  elif [ "$rc" -eq 124 ] || [ "$rc" -eq 130 ]; then
    REASON=budget_exhausted; EXIT=0
  elif [ "$rc" -ne 0 ]; then
    REASON="error_$rc"; EXIT=1
  fi
else
  if grep -q 'MERGE_GUARD_FAIL' "$RUN_OUT" 2>/dev/null; then
    REASON=merge_guard_fail; EXIT=4
  elif grep -q 'MERGE_LOCK_BUSY' "$RUN_OUT" 2>/dev/null; then
    REASON=merge_lock_busy; EXIT=3
  elif [ "$rc" -eq 124 ] || [ "$rc" -eq 130 ]; then
    REASON=budget_exhausted; EXIT=0
  elif [ "$rc" -ne 0 ]; then
    REASON="error_$rc"; EXIT=1
  fi
fi

if [ "$MODE" = "hourly" ]; then
cat > "$SUMMARY" <<EOF
{
 "date": "$DATE",
 "mode": "hourly",
 "window_start_cst": "$START_HUMAN",
 "partition": "raw/incremental/dt=$PART_DT/hour=$PART_HOUR",
 "cap": $CAP,
 "budget_sec": $BUDGET,
 "target_matches": $TARGET,
 "before": $BEFORE,
 "after": $AFTER,
 "new": $NEW,
 "partition_files": $PART_FILES,
 "written": $PART_WRITTEN,
 "skipped_existing": $PART_SKIPPED,
 "rejected": $PART_REJECTED,
 "sealed": $PART_SEALED,
 "exit_code": $rc,
 "reason": "$REASON",
 "cache_dir": "raw/by_puuid/$RUN_TAG",
 "key_mtime": "$KEY_MTIME",
 "log": "$LOG",
 "started_at": "$STARTED",
 "finished_at": "$FINISHED",
 "collector": "src/expand.py --from-partitions",
 "snapshot_rebuilt": false
}
EOF
else
cat > "$SUMMARY" <<EOF
{
 "date": "$DATE",
 "mode": "legacy",
 "window_start_cst": "$START_HUMAN",
 "cap": $CAP,
 "budget_sec": $BUDGET,
 "target_matches": $TARGET,
 "before": $BEFORE,
 "after": $AFTER,
 "new": $NEW,
 "exit_code": $rc,
 "reason": "$REASON",
 "cache_dir": "raw/by_puuid/$DATE",
 "key_mtime": "$KEY_MTIME",
 "log": "$LOG",
 "started_at": "$STARTED",
 "finished_at": "$FINISHED",
 "collector": "src/expand.py",
 "snapshot_rebuilt": false
}
EOF
fi

case "$REASON" in
  ok)          log "DAILY_COLLECT_DONE mode=$MODE new=$NEW total=$AFTER reason=ok files=$PART_FILES written=$PART_WRITTEN skipped=$PART_SKIPPED rejected=$PART_REJECTED" ;;
  budget_exhausted) log "DAILY_COLLECT_PARTIAL mode=$MODE new=$NEW total=$AFTER reason=budget_exhausted（预算内已落盘，可续跑）" ;;
  auth_fail)   log "DAILY_COLLECT_AUTH_FAIL mode=$MODE new=$NEW reason=auth_fail：密钥失效，停止采集、未重试；请轮换 state/riot.key（见 docs/daily_collect.md）" ;;
  merge_guard_fail) log "DAILY_COLLECT_MERGE_GUARD_FAIL new=$NEW reason=merge_guard_fail：并集守卫拦下，raw/matches.json 未被替换；不要绕过，先查 raw/matches 与 raw/matches_riot" ;;
  merge_lock_busy) log "DAILY_COLLECT_MERGE_LOCK_BUSY new=$NEW reason=merge_lock_busy：合并租约被占用，拒绝写主 raw" ;;
  partition_conflict) log "DAILY_COLLECT_PARTITION_CONFLICT new=$NEW reason=partition_conflict：分区内发现同 id 异内容，未封口成功、主 raw 未动" ;;
  partition_fail) log "DAILY_COLLECT_PARTITION_FAIL new=$NEW reason=partition_fail：分区封口失败，见日志 $LOG" ;;
  *)           log "DAILY_COLLECT_ERROR mode=$MODE new=$NEW rc=$rc reason=$REASON，日志：$LOG" ;;
esac
log "DAILY_COLLECT_SUMMARY $SUMMARY"
exit "$EXIT"
