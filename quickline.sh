#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 src/watch_version.py; rc=$?
set +e
python3 src/quick_official.py && python3 src/daily_delta.py && python3 src/quick_report.py
set -e
if [ "$rc" -eq 2 ]; then echo "NEW_VERSION_ALERT"; fi
exit 0
