#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
exec 9>.run.lock; flock -n 9 || { echo RUN_BUSY; exit 3; }
cd "$(dirname "$0")"
python3 src/preflight.py
python3 src/merge_incremental.py
python3 src/fetch.py
if [ -f raw/matches.json ]; then python3 src/filter_raw.py; fi
python3 src/store.py
python3 src/quick_official.py
python3 src/official_gate.py
python3 src/quick_report.py
python3 src/ingest_wiki.py
python3 src/dim_tft.py
python3 src/prereg.py
python3 src/eval.py
python3 src/hypotheses.py
python3 src/sensitivity.py
python3 src/qbudget.py
python3 src/validate_schemas.py
python3 src/alias_check.py
python3 src/jjc_source_check.py
python3 src/build_jjc_dim.py
python3 src/jjc_lineup_check.py
python3 src/dataj_check.py
python3 src/duck_sql.py
python3 src/report.py
python3 src/verify_wiki.py
python3 src/report_stats.py
python3 src/guide.py
python3 src/decision_guide_page.py
python3 src/guide_check.py
python3 src/items_page.py
python3 src/item_scores.py
python3 src/lineups_page.py
python3 src/lineups_detail.py
python3 src/build_tft_lineup_model.py --refresh
python3 src/lineup_model_check.py
python3 src/quality.py
python3 src/deviations_page.py
python3 src/collect_report.py
python3 src/link_jjc.py
python3 src/jjc_v0_page.py
python3 src/portal.py
python3 src/ledger.py
python3 src/manifest.py
python3 src/audit.py
python3 src/release_check.py
if [ "${AUTO_PUSH:-1}" = "1" ]; then
  if ! bash scripts/publish_github.sh --note "daily pipeline"; then
    echo "GITHUB_PUSH_FAIL"
  fi
fi
echo "RUN_OK"
