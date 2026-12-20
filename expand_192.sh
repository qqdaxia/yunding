#!/usr/bin/env bash
# 19.2 定向采集：只拉补丁上线后的对局，采完直接跑全量。
set -euo pipefail
cd "$(dirname "$0")"
: "${RGAPI_KEY:?需要 RGAPI_KEY}"
export START_TIME=${START_TIME:-1797408000}
export TAKE_JSON=${TAKE_JSON:-'{"challenger":300,"grandmaster":1400,"master":5680}'}
export TARGET_MATCHES=${TARGET_MATCHES:-6000}
python3 -u src/expand.py
./run_all.sh
