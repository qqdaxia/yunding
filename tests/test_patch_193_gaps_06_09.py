#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""19.3 切换演练剩余缺口（GAP-06…GAP-09）修复回归测试。

每个缺口都包含至少一条修复前会真实失败的用例与负例：
  GAP-06 G7 基线 accept 正式入口（署名/时间戳/清 next）与 next 残留告警
  GAP-07 日历双源（config.patch_calendar_ts 与 patch 维表）一致性校验
  GAP-08 发布链路无写死 patch 字面量 + 扫描闸门
  GAP-09 audit 子集/隔离根运行与缺快照错误码

用法：
  python3 -m pytest tests/test_patch_193_gaps_06_09.py -q
"""
import csv
import datetime
import hashlib
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import eval as eval_mod  # noqa: E402

G7_ACCEPT = os.path.join(ROOT, 'src', 'g7_accept.py')
GATE = os.path.join(ROOT, 'src', 'check_hardcoded_patch.py')
AUDIT = os.path.join(ROOT, 'src', 'audit.py')
CST = datetime.timezone(datetime.timedelta(hours=8))


def _run(argv, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TZ='Asia/Shanghai')
    p = subprocess.run([sys.executable] + list(argv), capture_output=True, text=True,
                       cwd=cwd or ROOT, env=env)
    return p.returncode, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- GAP-06
def _g7_root(tmp_path):
    root = tmp_path
    os.makedirs(root / 'eval', exist_ok=True)
    os.makedirs(root / 'state', exist_ok=True)
    slice_bytes = json.dumps({'patch': '19.2', 'match_ids': ['a', 'b']}).encode('utf-8')
    (root / 'eval' / 'slice.json').write_bytes(slice_bytes)
    sha = hashlib.sha256(slice_bytes).hexdigest()
    nxt = {'slice_sha256': sha, 'result_hash': 'a' * 64,
           'recorded_at': '2027-01-01T00:00:00+08:00',
           'reason': '待人工 accept：slice 变化', 'deviations': ['D50']}
    (root / 'state' / 'g7_baseline.next.json').write_text(
        json.dumps(nxt, ensure_ascii=False, indent=1), encoding='utf-8')
    return root, sha, nxt


def test_gap06_accept_cli_writes_signature_and_clears_next(tmp_path):
    root, sha, nxt = _g7_root(tmp_path)
    rc, out = _run([G7_ACCEPT, '--root', str(root),
                    '--from', 'state/g7_baseline.next.json',
                    '--by', 'DATA', '--note', '演练：正式 accept',
                    '--reason', '人工复核通过：切片增量可解释'])
    assert rc == 0, out
    base = json.loads((root / 'state' / 'g7_baseline.json').read_text(encoding='utf-8'))
    assert base['accepted_by'] == 'DATA'
    assert base['accepted_at'].endswith('+08:00')
    assert base['accepted_note'] == '演练：正式 accept'
    assert base['slice_sha256'] == sha
    assert base['result_hash'] == nxt['result_hash']
    for k in ('recorded_at', 'deviations'):
        assert base[k] == nxt[k]
    assert base['reason'] == '人工复核通过：切片增量可解释'
    assert not (root / 'state' / 'g7_baseline.next.json').exists(), 'accept 后 next 必须被清掉'
    g = eval_mod.g7_gate(base['result_hash'], base['slice_sha256'],
                         str(root / 'state' / 'g7_baseline.json'),
                         str(root / 'state' / 'g7_baseline.next.json'))
    assert g['status'] == 'pass' and not g.get('warning'), g


def test_gap06_accept_negative_missing_by_leaves_next(tmp_path):
    root, _, _ = _g7_root(tmp_path)
    rc, out = _run([G7_ACCEPT, '--root', str(root),
                    '--from', 'state/g7_baseline.next.json', '--note', 'x'])
    assert rc != 0
    assert 'missing_by' in out
    assert not (root / 'state' / 'g7_baseline.json').exists()
    assert (root / 'state' / 'g7_baseline.next.json').exists()


def test_gap06_accept_negative_slice_mismatch_rejected(tmp_path):
    root, _, _ = _g7_root(tmp_path)
    nxt = json.loads((root / 'state' / 'g7_baseline.next.json').read_text(encoding='utf-8'))
    nxt['slice_sha256'] = '0' * 64
    (root / 'state' / 'g7_baseline.next.json').write_text(json.dumps(nxt), encoding='utf-8')
    rc, out = _run([G7_ACCEPT, '--root', str(root),
                    '--from', 'state/g7_baseline.next.json',
                    '--by', 'DATA', '--note', 'x'])
    assert rc != 0
    assert 'slice_mismatch' in out
    assert not (root / 'state' / 'g7_baseline.json').exists(), 'slice 不一致不得覆盖正式基线'
    assert (root / 'state' / 'g7_baseline.next.json').exists(), '失败时不得删除 next'


def test_gap06_eval_warns_when_next_pending(tmp_path, capsys):
    root, sha, _ = _g7_root(tmp_path)
    base_path = root / 'state' / 'g7_baseline.json'
    base_path.write_text(json.dumps({
        'slice_sha256': sha, 'result_hash': 'a' * 64,
        'recorded_at': '2026-12-25T00:00:00+08:00', 'reason': '基线',
        'deviations': ['D50']}), encoding='utf-8')
    next_path = root / 'state' / 'g7_baseline.next.json'
    g = eval_mod.g7_gate('a' * 64, sha, str(base_path), str(next_path))
    out = capsys.readouterr().out
    assert g['status'] == 'pass', g
    assert 'G7_NEXT_PENDING' in out, out
    # 负例：无 next 时不告警
    next_path.unlink()
    eval_mod.g7_gate('a' * 64, sha, str(base_path), str(next_path))
    assert 'G7_NEXT_PENDING' not in capsys.readouterr().out


# ---------------------------------------------------------------- GAP-07
CAL_TS = {
    '19.1': ('2026-12-02T00:00:00+08:00', '2026-12-02', '16.23'),
    '19.2': ('2026-12-16T05:00:00+08:00', '2026-12-16', '16.24'),
    '19.3': ('2027-01-07T05:00:00+08:00', '2027-01-07', '16.25'),
}
BEFORE_T0 = datetime.datetime(2027, 1, 6, 12, 0, tzinfo=CST)


def _cal_root(tmp_path, cfg_patches=('19.1', '19.2', '19.3'),
              dim_patches=('19.1', '19.2'), report_ver='19.2',
              dim_override=None):
    root = tmp_path
    os.makedirs(root / 'store' / 'dim_v2', exist_ok=True)
    os.makedirs(root / 'reports', exist_ok=True)
    os.makedirs(root / 'eval', exist_ok=True)
    os.makedirs(root / 'state', exist_ok=True)
    entries = []
    for p in cfg_patches:
        start, _, _ = CAL_TS[p]
        entries.append({'patch': p, 'start_cst': start})
    json.dump({'game': 'tft', 'stats': {'r': 9, 'loss_budget_lv': 20, 'q_target': 0.05},
               'patch_calendar_ts': entries},
              open(root / 'config.json', 'w', encoding='utf-8'))
    rows = []
    for p in dim_patches:
        _, sd, ov = CAL_TS[p]
        if dim_override and p in dim_override:
            sd = dim_override[p]
        rows.append(['tft', 'tft:%s' % p, 'Set 19', ov, sd, '', 'x', '', ''])
    with open(root / 'store' / 'dim_v2' / 'patch_calendar.csv', 'w',
              encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['game', 'patch_id', 'season_label', 'official_version', 'start_date',
                    'end_date', 'date_basis', 'data_url', 'note'])
        w.writerows(rows)
    pages = ['index.html', 'quick.html', 'guide.html', 'set19-stats.html',
             'lineups.html', 'lineups_detail.html', 'item_scores.html',
             'deviations.html', 'portal.html', 'jjc.html']
    for name in pages:
        (root / 'reports' / name).write_text('<p>版本 %s</p>' % report_ver, encoding='utf-8')
    json.dump({'files': []}, open(root / 'manifest.json', 'w', encoding='utf-8'))
    slice_bytes = json.dumps({'patch': report_ver, 'match_ids': []}).encode('utf-8')
    (root / 'eval' / 'slice.json').write_bytes(slice_bytes)
    sha = hashlib.sha256(slice_bytes).hexdigest()
    json.dump({'meta': {'slice_sha256': sha},
               'H1': {'unit': 'player-match', 'verdict': 'exploratory_only'}},
              open(root / 'eval' / 'hypotheses.json', 'w', encoding='utf-8'))
    json.dump({'d': 0, 'q_current': 0.1, 'q_gate': 0.05,
               'meta': {'slice_sha256': sha}},
              open(root / 'state' / 'qbudget.json', 'w', encoding='utf-8'))
    return root


def test_gap07_calendar_sync_detects_config_only_patch(tmp_path):
    import patch_calendar_check
    root = _cal_root(tmp_path, cfg_patches=('19.1', '19.2', '19.3'),
                     dim_patches=('19.1', '19.2'))
    fails = patch_calendar_check.check_calendar_sync(root=str(root))
    assert any(f.startswith('CALENDAR_MISMATCH') and '19.3' in f for f in fails), fails
    rc, out = _run([os.path.join(ROOT, 'src', 'patch_calendar_check.py'),
                    '--root', str(root)])
    assert rc == 2, out
    assert 'CALENDAR_MISMATCH' in out


def test_gap07_release_check_rejects_calendar_mismatch(tmp_path):
    import release_check
    root = _cal_root(tmp_path, cfg_patches=('19.1', '19.2', '19.3'),
                     dim_patches=('19.1', '19.2'), report_ver='19.2')
    fails, _ = release_check.check(str(root), now=BEFORE_T0)
    assert any(f.startswith('calendar_mismatch') or 'CALENDAR_MISMATCH' in f
               for f in fails), fails


def test_gap07_negative_matching_calendars_pass(tmp_path):
    import patch_calendar_check
    import release_check
    root = _cal_root(tmp_path, cfg_patches=('19.1', '19.2', '19.3'),
                     dim_patches=('19.1', '19.2', '19.3'), report_ver='19.2')
    assert patch_calendar_check.check_calendar_sync(root=str(root)) == []
    fails, oks = release_check.check(str(root), now=BEFORE_T0)
    assert fails == [], fails
    assert 'index.html' in oks


def test_gap07_negative_start_date_mismatch_detected(tmp_path):
    import patch_calendar_check
    root = _cal_root(tmp_path, cfg_patches=('19.1', '19.2'),
                     dim_patches=('19.1', '19.2'),
                     dim_override={'19.2': '2026-12-15'})
    fails = patch_calendar_check.check_calendar_sync(root=str(root))
    assert any(f.startswith('CALENDAR_MISMATCH') and '19.2' in f for f in fails), fails


# ---------------------------------------------------------------- GAP-08
PIPELINE_FILES = [
    'src/collect_report.py', 'src/quick_report.py', 'src/portal.py', 'src/guide.py',
    'src/decision_guide_page.py', 'src/deviations_page.py', 'src/name_resolve.py',
    'src/lineup_model_check.py', 'src/model_v2.py', 'src/item_scores.py',
    'src/filter_raw.py', 'src/store.py',
]


def test_gap08_pipeline_has_no_hardcoded_192_literal():
    hits = []
    for rel in PIPELINE_FILES:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            continue
        for i, line in enumerate(open(p, encoding='utf-8', errors='ignore'), 1):
            if '19.2' in line and not line.strip().startswith('#'):
                hits.append('%s:%d' % (rel, i))
    assert hits == [], '发布链路仍有写死 19.2：%s' % hits


def test_gap08_gate_blocks_hardcoded_patch_and_allows_comment(tmp_path):
    root = tmp_path
    os.makedirs(root / 'src', exist_ok=True)
    json.dump({'game': 'tft', 'patch_calendar_ts': [
        {'patch': '19.2', 'start_cst': '2026-12-16T05:00:00+08:00'}]},
        open(root / 'config.json', 'w', encoding='utf-8'))
    target = root / 'src' / 'portal.py'
    target.write_text("TITLE = '版本 19.2'\n", encoding='utf-8')
    rc, out = _run([GATE, '--root', str(root)])
    assert rc == 2, out
    assert 'HARDCODED_PATCH_FAIL' in out and 'portal.py' in out
    # 负例：注释行与无字面量都放行
    target.write_text("# 历史说明 19.2\nTITLE = '版本'\n", encoding='utf-8')
    rc, out = _run([GATE, '--root', str(root)])
    assert rc == 0, out
    assert 'HARDCODED_PATCH_OK' in out


def test_gap08_name_resolve_current_patch_is_derived(monkeypatch):
    import importlib
    import name_resolve as nr
    import patch_util
    orig = patch_util.current_patch
    try:
        monkeypatch.setattr(patch_util, 'current_patch', lambda *a, **k: '19.3')
        importlib.reload(nr)
        assert nr.CURRENT['tft'] == 'tft:19.3'
        assert nr.TABLE[('tft', 'unit')][3] == 'tft:19.3'
        assert nr.TABLE[('tft', 'lineup')][3] == 'tft:19.3'
    finally:
        monkeypatch.setattr(patch_util, 'current_patch', orig)
        importlib.reload(nr)


def test_gap08_lineup_model_check_patch_is_derived(monkeypatch):
    import importlib
    import lineup_model_check as lmc
    import patch_util
    orig = patch_util.current_patch
    try:
        monkeypatch.setattr(patch_util, 'current_patch', lambda *a, **k: '19.3')
        importlib.reload(lmc)
        assert lmc.PATCH == 'tft:19.3'
    finally:
        monkeypatch.setattr(patch_util, 'current_patch', orig)
        importlib.reload(lmc)


# ---------------------------------------------------------------- GAP-09
def _write_csv_rows(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _audit_subset_root(tmp_path, with_board=True, patch='19.3'):
    root = tmp_path
    for d in ('eval', 'state', 'store/snapshots/dt=2027-01-10', 'store/v2'):
        os.makedirs(root / d, exist_ok=True)
    slice_bytes = json.dumps({'patch': patch, 'match_ids': ['M1']}).encode('utf-8')
    (root / 'eval' / 'slice.json').write_bytes(slice_bytes)
    sha = hashlib.sha256(slice_bytes).hexdigest()
    json.dump({'meta': {'slice_sha256': sha, 'slice_matches': 1},
               'H1': {'unit': 'player-match', 'verdict': 'exploratory_only'}},
              open(root / 'eval' / 'hypotheses.json', 'w', encoding='utf-8'))
    rh = '0' * 64
    json.dump({'meta': {'patch': patch},
               'gates': {'G0_single_patch': {'n_in_slice': 1},
                         'G2_sample': {'n_matches': 1}},
               'result_hash': rh, 'units': [], 'traits': [], 'items': [], 'combos': []},
              open(root / 'eval' / 'metrics.json', 'w', encoding='utf-8'))
    json.dump({'result_hash': rh, 'verdict': 'exploratory_only'},
              open(root / 'eval' / 'verdict.json', 'w', encoding='utf-8'))
    snap = root / 'store' / 'snapshots' / 'dt=2027-01-10'
    ts = int(datetime.datetime(2027, 1, 8, 12, tzinfo=CST).timestamp() * 1000)
    _write_csv_rows(str(snap / 'matches.csv'),
                    ['match_id', 'game_datetime', 'game_length', 'source'],
                    [['M1', ts, 1800, 'riot_match_v1']])
    parts, units = [], []
    for i in range(8):
        pu = 'pu%02d' % i
        pl = i + 1
        parts.append(['M1', pu, pl, 1, 100.0])
        units.append(['M1', pu, 0, pl, 'TFT_Unit_Test', 1,
                      1 if i == 0 else 0, 'TFT_Item_Test' if i == 0 else ''])
    _write_csv_rows(str(snap / 'participants.csv'),
                    ['match_id', 'puuid', 'placement', 'units_n', 'time_eliminated'], parts)
    _write_csv_rows(str(snap / 'units.csv'),
                    ['match_id', 'puuid', 'unit_seq', 'placement', 'character_id', 'tier',
                     'item_n', 'items'], units)
    _write_csv_rows(str(snap / 'items.csv'),
                    ['match_id', 'puuid', 'unit_seq', 'item_slot', 'item'],
                    [['M1', 'pu00', 0, 1, 'TFT_Item_Test']])
    _write_csv_rows(str(snap / 'traits.csv'),
                    ['match_id', 'puuid', 'placement', 'trait', 'num_units', 'style'],
                    [['M1', 'pu00', 1, 'DA_KDA19', 2, 1]])
    if with_board:
        import duckdb
        pdir = root / 'store' / 'v2' / 'fact_board' / ('patch_id=tft_%s' % patch)
        os.makedirs(pdir, exist_ok=True)
        pq = os.path.join(str(pdir), 'part-0.parquet')
        con = duckdb.connect()
        con.execute('CREATE TABLE b(game VARCHAR, platform VARCHAR, match_id VARCHAR, '
                    'puuid VARCHAR, patch_id VARCHAR, placement SMALLINT, top4 BOOLEAN, '
                    'units_n SMALLINT, item_slot_n SMALLINT, trait_rows SMALLINT, '
                    'trait_unique_n SMALLINT)')
        rows = [('tft', 'kr', 'M1', 'pu%02d' % i, 'tft:%s' % patch, i + 1, (i + 1) <= 4,
                 1, 1 if i == 0 else 0, 1 if i == 0 else 0, 0) for i in range(8)]
        con.executemany('INSERT INTO b VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
        con.execute("COPY b TO '%s' (FORMAT PARQUET)" % pq.replace("'", "''"))
        con.close()
    return root


def test_gap09_audit_missing_snapshot_returns_error_code(tmp_path):
    rc, out = _run([AUDIT, '--root', str(tmp_path)])
    assert rc == 2, out
    assert 'AUDIT_FAIL no_snapshot' in out
    assert 'Traceback' not in out


def test_gap09_audit_subset_root_pass(tmp_path):
    root = _audit_subset_root(tmp_path, with_board=True)
    rc, out = _run([AUDIT, '--root', str(root)])
    assert rc == 0, out
    assert 'AUDIT_PASS' in out and 'slice 1' in out
    snap = os.path.join(str(root), 'store', 'snapshots', 'dt=2027-01-10')
    rc2, out2 = _run([AUDIT, '--root', str(root), '--snapshot', snap])
    assert rc2 == 0, out2
    assert 'AUDIT_PASS' in out2


def test_gap09_audit_subset_without_board_still_fails_closed(tmp_path):
    root = _audit_subset_root(tmp_path, with_board=False)
    rc, out = _run([AUDIT, '--root', str(root)])
    assert rc != 0, out
    assert 'AUDIT_FAIL' in out and 'v2_board_missing' in out
