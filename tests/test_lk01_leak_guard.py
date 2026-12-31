#!/usr/bin/env python3
"""D52 / LK-01 泄漏字段 fail-closed 守卫回归测试（2027-01-01）。

覆盖：
  1) predictive 产物（JSON 键/特征列表值、Markdown 表）出现 last_round / time_eliminated / elim_ratio 即失败；
  2) exposure 产物（HTML 页面、eval JSON）出现同义泄漏字段即失败；
  3) 干净产物通过；posthoc 泄漏探针与治理登记页不在扫描范围；
  4) 失败信息带明确错误码 LK01_LEAK_FIELD_FORBIDDEN；
  5) 实仓产物（live 工作区含 state）必须全绿（公开副本无 state 自动 skip）。

用法：
  python3 -m pytest tests/test_lk01_leak_guard.py -q
"""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import leak_guard  # noqa: E402


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')
    return p


def _predictive_json(root, obj):
    return _write(root, 'state/model_v2/metrics.json', json.dumps(obj, ensure_ascii=False))


def test_predictive_json_key_last_round_fails(tmp_path):
    _predictive_json(tmp_path, {'results': {'M1': {'last_round': 0.5}}})
    fails, oks = leak_guard.check(str(tmp_path))
    assert any(f.startswith('LK01_LEAK_FIELD_FORBIDDEN') for f in fails)
    assert any('kind=predictive' in f and 'last_round' in f for f in fails)
    assert not oks


def test_predictive_json_feature_value_time_eliminated_fails(tmp_path):
    _predictive_json(tmp_path, {'features': ['level', 'time_eliminated'], 'results': {}})
    fails, _ = leak_guard.check(str(tmp_path))
    assert any('LK01_LEAK_FIELD_FORBIDDEN' in f and 'time_eliminated' in f for f in fails)


def test_predictive_markdown_elim_ratio_fails(tmp_path):
    _write(tmp_path, 'state/model_v2/tables.md', '| 模型 | MAE |\n|---|---|\n| D1_elim_ratio | 0.6 |\n')
    fails, _ = leak_guard.check(str(tmp_path))
    assert any('LK01_LEAK_FIELD_FORBIDDEN' in f and 'elim_ratio' in f and 'tables.md' in f
               for f in fails)


def test_predictive_alias_variants_fail(tmp_path):
    _predictive_json(tmp_path, {'results': {'M1': {'lastRound': 0.1}}})

    fails, _ = leak_guard.check(str(tmp_path))
    assert any('LK01_LEAK_FIELD_FORBIDDEN' in f and 'lastRound' in f for f in fails)


def test_exposure_html_last_round_fails(tmp_path):
    _write(tmp_path, 'reports/index.html', '<table><tr><th>last_round</th></tr></table>')
    fails, _ = leak_guard.check(str(tmp_path))
    assert any('LK01_LEAK_FIELD_FORBIDDEN' in f and 'kind=exposure' in f
               and 'reports/index.html' in f for f in fails)


def test_exposure_html_time_eliminated_fails(tmp_path):
    _write(tmp_path, 'reports/guide.html', '<p>列 time_eliminated 已用于排序</p>')
    fails, _ = leak_guard.check(str(tmp_path))
    assert any('LK01_LEAK_FIELD_FORBIDDEN' in f and 'time_eliminated' in f for f in fails)


def test_exposure_eval_json_elim_ratio_fails(tmp_path):
    _write(tmp_path, 'eval/metrics.json', json.dumps({'model': {'elim_ratio': 0.9}}))
    fails, _ = leak_guard.check(str(tmp_path))
    assert any('LK01_LEAK_FIELD_FORBIDDEN' in f and 'eval/metrics.json' in f for f in fails)


def test_clean_artifacts_pass(tmp_path):
    _predictive_json(tmp_path, {'results': {'M1': {'mae': 0.9855}},
                                'temporal_use': 'posthoc_terminal_retrodiction',
                                'predictive_use': 'prohibited'})
    _write(tmp_path, 'reports/index.html', '<table><tr><th>平均名次</th></tr></table>')
    _write(tmp_path, 'eval/verdict.json', json.dumps({'verdict': 'exploratory_only'}))
    fails, oks = leak_guard.check(str(tmp_path))
    assert fails == []
    assert any('leak_guard' in o for o in oks)


def test_posthoc_probe_and_governance_page_not_scanned(tmp_path):
    _write(tmp_path, 'state/model_v2/leak_probe_posthoc.json',
           json.dumps({'use': 'posthoc_diagnostic_only', 'leak_fields_used': ['last_round']}))
    _write(tmp_path, 'reports/deviations.html', '<td>last_round / time_eliminated 证据原文</td>')
    fails, _ = leak_guard.check(str(tmp_path))
    assert fails == []


def test_unreadable_json_fails_closed(tmp_path):
    _write(tmp_path, 'state/model_v2/metrics.json', '{not json')
    fails, _ = leak_guard.check(str(tmp_path))
    assert any(f.startswith('LK01_LEAK_FIELD_FORBIDDEN') and 'unreadable' in f for f in fails)


@pytest.mark.skipif(not (ROOT / 'state/model_v2/metrics.json').exists(),
                    reason='公开副本不含 state/，实仓断言自动 skip')
def test_live_repo_artifacts_pass():
    fails, oks = leak_guard.check(str(ROOT))
    assert fails == [], fails
    assert any('leak_guard' in o for o in oks)
