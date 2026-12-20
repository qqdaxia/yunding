#!/usr/bin/env bash
# 日更采集调度脚本（TFT 19.2 / 韩服 match-v1）
#
# 职责边界：
#   - 只做「采集」：读取 state/riot.key，调用 src/expand.py 增量抓取，
#     逐局落 raw/matches/，末尾由 expand.py 做显式并集（raw/matches + raw/matches_riot）
#     合入 raw/matches.json；
#   - 不重建快照：不调用 store.py / eval.py / audit.py / release_check.py，
#     这些属于 run_all.sh（先采集，后汇总）；
#   - 只增不改：by-puuid 缓存按运行日期隔离到 raw/by_puuid/<date>/；
#     联赛名单 raw/league_<tier>.json 已存在则复用，不覆盖既有 raw 数据。
#
# 用法：
#   scripts/daily_collect.sh [--date YYYY-MM-DD] [--cap N] [--budget-sec N] [--dry-run]
#
# 退出码：0 成功/预算内正常结束；1 参数或运行错误；2 密钥失效(401/403)；
#         3 已有任务占用锁；4 合并守卫失败
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/.."
ROOT=$(pwd)
TZ_CST=Asia/Shanghai

usage() {
  cat <<'USAGE'
用法: scripts/daily_collect.sh [选项]
  --date YYYY-MM-DD   采集窗口起点（CST 00:00），默认昨天（00:10 运行时即前一天）
  --cap N             本次最多新增对局数，默认 600
  --budget-sec N      本次时间预算（秒），默认 1800；到点发 SIGINT，expand.py 仍会合并落盘
  --dry-run           只解析参数/检查密钥/打印将执行命令，不联网、不写文件
  -h, --help          显示本帮助

说明：同一 --date 重复运行会命中 raw/by_puuid/<date>/ 缓存并跳过已有对局，
      新增 0、不重复抓；要补当天稍晚的场次需换 --date 或人工确认后换缓存标签。
USAGE
}

die()  { echo "ERROR $*" >&2; exit 2; }
warn() { echo "WARN $*" >&2; }

DATE=$(TZ="$TZ_CST" date -d 'yesterday' +%F)
CAP=600
BUDGET=1800
DRY=0

while [ $# -gt 0 ]; do
  case "$1" in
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

MATCH_DIR="$ROOT/raw/matches"
CACHE_DIR="$ROOT/raw/by_puuid/$DATE"
LOG="$ROOT/logs/daily_collect_$DATE.log"
SUMMARY_DIR="$ROOT/state/daily_collect"
SUMMARY="$SUMMARY_DIR/$DATE.json"
LOCK="$ROOT/.run.lock"

BEFORE=$(find "$MATCH_DIR" -maxdepth 1 -name '*.json' -type f 2>/dev/null | wc -l | tr -d ' ')
[ -n "$BEFORE" ] || BEFORE=0
TARGET=$((BEFORE + CAP))
START_TS=$(TZ="$TZ_CST" date -d "$DATE 00:00:00" +%s)
START_HUMAN=$(TZ="$TZ_CST" date -d "$DATE 00:00:00" '+%F %T %Z')
CACHE_NOTE="（不存在，本次会按选手抓 id）"
[ -d "$CACHE_DIR" ] && CACHE_NOTE="（已存在，同一 --date 重跑将复用缓存，新增 0）"

if [ "$DRY" = 1 ]; then
  cat <<EOF
=== daily_collect dry-run（不联网、不写文件） ===
项目根目录   : $ROOT
采集窗口     : $DATE 00:00 CST 起（epoch $START_TS）
当前对局数   : $BEFORE 个文件（$MATCH_DIR）
本次上限 cap : $CAP → TARGET_MATCHES=$TARGET
时间预算     : ${BUDGET}s（到点 SIGINT，expand.py 的 finally 仍会合并）
限速         : config request_interval_sec=$INTERVAL（单线程，约 $(python3 -c "print(round(1/float('$INTERVAL'),2))" 2>/dev/null || echo '?') 请求/秒，远低于 20/s 上限）
密钥         : 存在 $KEY_FILE（长度 $KEY_LEN，权限 $PERM，内容不回显）
by-puuid 缓存: raw/by_puuid/$DATE $CACHE_NOTE
互斥锁       : $LOCK（与 run_all.sh 同一把锁，先采集后汇总）
日志         : $LOG
运行汇总     : $SUMMARY
将执行命令（dry-run 不执行，密钥以 *** 代替）：
  cd $ROOT
  RGAPI_KEY=*** RUN_TAG=$DATE START_TIME=$START_TS TARGET_MATCHES=$TARGET \\
    timeout --signal=INT --kill-after=120 ${BUDGET}s python3 -u src/expand.py
后续步骤（由调度或人工触发，本脚本不执行）：
  ./run_all.sh   # store / eval / audit / release_check，02:00 汇总
dry-run OK（未创建任何文件）
EOF
  exit 0
fi

mkdir -p "$ROOT/logs" "$SUMMARY_DIR" "$ROOT/raw/by_puuid"
log() { printf '%s %s\n' "$(TZ="$TZ_CST" date '+%F %T')" "$*" | tee -a "$LOG"; }

exec 9>"$LOCK"
flock -n 9 || { echo "RUN_BUSY 已有任务持有 $LOCK（run_all.sh 或另一次采集），本次退出"; exit 3; }

# 本次运行的独立输出（同日重跑时不去匹配旧日志里的 401/429）
RUN_OUT=$(mktemp "$ROOT/logs/.daily_collect_${DATE}.XXXXXX")
trap 'rm -f "$RUN_OUT"' EXIT

STARTED=$(TZ="$TZ_CST" date '+%FT%T%:z')
KEY_MTIME=$(TZ="$TZ_CST" date -r "$KEY_FILE" '+%FT%T%:z' 2>/dev/null || echo '?')
log "DAILY_COLLECT_START date=$DATE cap=$CAP budget_sec=$BUDGET before=$BEFORE target=$TARGET key=present(len=$KEY_LEN,perm=$PERM,mtime=$KEY_MTIME)"

set +e
RGAPI_KEY="$KEY" RUN_TAG="$DATE" START_TIME="$START_TS" TARGET_MATCHES="$TARGET" \
  timeout --signal=INT --kill-after=120 "${BUDGET}s" python3 -u "$COLLECT" 2>&1 | tee -a "$LOG" "$RUN_OUT"
rcee=${PIPESTATUS[0]}
set -e
rc=${rcee:-1}

AFTER=$(find "$MATCH_DIR" -maxdepth 1 -name '*.json' -type f 2>/dev/null | wc -l | tr -d ' ')
[ -n "$AFTER" ] || AFTER=0
NEW=$((AFTER - BEFORE))
FINISHED=$(TZ="$TZ_CST" date '+%FT%T%:z')

REASON=ok
EXIT=0
if grep -qE '^(401|403) |AUTH_FAIL' "$RUN_OUT" 2>/dev/null; then
  REASON=auth_fail; EXIT=2
elif grep -q 'MERGE_GUARD_FAIL' "$RUN_OUT" 2>/dev/null; then
  REASON=merge_guard_fail; EXIT=4
elif [ "$rc" -eq 124 ] || [ "$rc" -eq 130 ]; then
  REASON=budget_exhausted; EXIT=0
elif [ "$rc" -ne 0 ]; then
  REASON="error_$rc"; EXIT=1
fi

cat > "$SUMMARY" <<EOF
{
 "date": "$DATE",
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

case "$REASON" in
  ok)          log "DAILY_COLLECT_DONE new=$NEW total=$AFTER reason=ok" ;;
  budget_exhausted) log "DAILY_COLLECT_PARTIAL new=$NEW total=$AFTER reason=budget_exhausted（已在预算内合并，可次日续采）" ;;
  auth_fail)   log "DAILY_COLLECT_AUTH_FAIL new=$NEW reason=auth_fail：密钥失效，停止采集、未重试；请轮换 state/riot.key（见 docs/daily_collect.md）" ;;
  merge_guard_fail) log "DAILY_COLLECT_MERGE_GUARD_FAIL new=$NEW reason=merge_guard_fail：并集守卫拦下，raw/matches.json 未被替换；不要绕过，先查 raw/matches 与 raw/matches_riot" ;;
  *)           log "DAILY_COLLECT_ERROR new=$NEW rc=$rc reason=$REASON，日志：$LOG" ;;
esac
log "DAILY_COLLECT_SUMMARY $SUMMARY"
exit "$EXIT"
