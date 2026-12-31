#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""19.3 切换演练 P0 缺口（GAP-01…GAP-05）修复回归测试。

每个缺口都包含正例与负例：修复前至少有一条会真实失败。
用法：
  python3 -m pytest tests/test_patch_193_gaps_fix.py -q
"""
import csv
import datetime
import hashlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import eval as eval_mod  # noqa: E402
import patch_util  # noqa: E402
import release_check  # noqa: E402

CST = datetime.timezone(datetime.timedelta(hours=8))
BEFORE_T0 = datetime.datetime(2027, 1, 6, 12, 0, tzinfo=CST)
AFTER_T0 = datetime.datetime(2027, 1, 10, 12, 0, tzinfo=CST)


def _write_csv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _release_root(tmp_path, report_ver='19.2', dim_vers=('19.2', '19.3')):
    root = tmp_path
    os.makedirs(root / 'store' / 'dim_v2', exist_ok=True)
    rows = []
    if '19.1' in dim_vers:
        rows.append(['tft', 'tft:19.1', 'Set 19', '16.23', '2026-12-02', '2026-12-15', 'x', '', ''])
    if '19.2' in dim_vers:
        rows.append(['tft', 'tft:19.2', 'Set 19', '16.24', '2026-12-16', '2027-01-06', 'x', '', ''])
    if '19.3' in dim_vers:
        rows.append(['tft', 'tft:19.3', 'Set 19', '16.25', '2027-01-07', '', 'x', '', ''])
    with open(root / 'store' / 'dim_v2' / 'patch_calendar.csv', 'w',
              encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['game', 'patch_id', 'season_label', 'official_version', 'start_date',
                    'end_date', 'date_basis', 'data_url', 'note'])
        w.writerows(rows)
    json.dump({'game': 'tft', 'stats': {'r': 9, 'loss_budget_lv': 20, 'q_target': 0.05},
               'patch_calendar_ts': [
                   {'patch': p, 'start_cst': s} for p, s in (
                       ('19.1', '2026-12-02T00:00:00+08:00'),
                       ('19.2', '2026-12-16T05:00:00+08:00'),
                       ('19.3', '2027-01-07T05:00:00+08:00')) if p in dim_vers]},
              open(root / 'config.json', 'w', encoding='utf-8'))
    pages = ['index.html', 'quick.html', 'guide.html', 'set19-stats.html',
             'lineups.html', 'lineups_detail.html', 'item_scores.html',
             'deviations.html', 'portal.html', 'jjc.html']
    os.makedirs(root / 'reports', exist_ok=True)
    for name in pages:
        (root / 'reports' / name).write_text('<p>版本 %s</p>' % report_ver, encoding='utf-8')
    json.dump({'files': []}, open(root / 'manifest.json', 'w', encoding='utf-8'))
    os.makedirs(root / 'eval', exist_ok=True)
    slice_bytes = json.dumps({'patch': report_ver, 'match_ids': []}).encode('utf-8')
    (root / 'eval' / 'slice.json').write_bytes(slice_bytes)
    sha = hashlib.sha256(slice_bytes).hexdigest()
    json.dump({'meta': {'slice_sha256': sha},
               'H1': {'unit': 'player-match', 'verdict': 'exploratory_only'}},
              open(root / 'eval' / 'hypotheses.json', 'w', encoding='utf-8'))
    os.makedirs(root / 'state', exist_ok=True)
    json.dump({'d': 0, 'q_current': 0.1, 'q_gate': 0.05, 'meta': {'slice_sha256': sha}},
              open(root / 'state' / 'qbudget.json', 'w', encoding='utf-8'))
    return root


# ---------------------------------------------------------------- GAP-01
def test_gap01_current_patch_uses_effective_at_not_last_row(tmp_path):
    json.dump({'game': 'tft', 'patch_calendar_ts': [
        {'patch': '19.2', 'start_cst': '2026-12-16T05:00:00+08:00'},
        {'patch': '19.3', 'start_cst': '2027-01-07T05:00:00+08:00'},
    ]}, open(tmp_path / 'config.json', 'w', encoding='utf-8'))
    assert patch_util.current_patch(root=str(tmp_path), at=BEFORE_T0) == '19.2'
    assert patch_util.current_patch(root=str(tmp_path), at=AFTER_T0) == '19.3'
    # 旧口径只保留给“下一版准备”，不再是 current
    assert patch_util.latest_patch(root=str(tmp_path)) == '19.3'


def test_gap01_prelaunch_old_report_still_releasable(tmp_path):
    root = _release_root(tmp_path, report_ver='19.2')
    fails, oks = release_check.check(str(root), now=BEFORE_T0)
    assert fails == [], fails
    assert 'index.html' in oks
    assert release_check.version_meta(str(root), at=BEFORE_T0) == ('19.2', 'set19')


def test_gap01_negative_after_switch_old_report_fails(tmp_path):
    root = _release_root(tmp_path, report_ver='19.2')
    fails, _ = release_check.check(str(root), now=AFTER_T0)
    assert 'no_version index.html' in fails
    assert release_check.version_meta(str(root), at=AFTER_T0) == ('19.3', 'set19')


# ---------------------------------------------------------------- GAP-02
def test_gap02_prelaunch_new_version_rejected(tmp_path):
    root = _release_root(tmp_path, report_ver='19.3')
    fails, _ = release_check.check(str(root), now=BEFORE_T0)
    assert any(f.startswith('prelaunch_version ') for f in fails), fails
    assert 'prelaunch_version index.html' in fails
    assert 'no_version index.html' not in fails


def test_gap02_after_t0_new_version_passes(tmp_path):
    root = _release_root(tmp_path, report_ver='19.3')
    fails, oks = release_check.check(str(root), now=AFTER_T0)
    assert fails == [], fails
    assert 'index.html' in oks


def test_gap02_negative_prelaunch_older_version_still_no_version(tmp_path):
    # now 生效中是 19.2，页面写成更老的 19.1：不是“提前发布”，必须 no_version
    root = _release_root(tmp_path, report_ver='19.1', dim_vers=('19.1', '19.2', '19.3'))
    fails, _ = release_check.check(str(root), now=BEFORE_T0)
    assert 'no_version index.html' in fails
    assert not any(f.startswith('prelaunch_version ') for f in fails), fails


# ---------------------------------------------------------------- 公共：最小评估沙盒
def _entry(patch, start_iso, first_match_iso, **over):
    e = {'patch': patch, 'start_cst': start_iso,
         'source_url': 'https://example.invalid/%s' % patch,
         'source_sha256': 'a' * 64, 'first_match_ts': first_match_iso,
         'verified_by': 'TEST', 'verified_at': '2027-01-01T00:00:00+08:00'}
    e.update(over)
    return e


def _write_config(root, entries):
    json.dump({'game': 'tft', 'bootstrap_B': 10, 'bootstrap_seed': 20261216,
               'min_n_unit': 60, 'min_n_trait_bp': 40,
               'publish_min_matches': 5600, 'publish_min_patches': 2,
               'patch_calendar_note': '', 'patch_calendar_ts': entries},
              open(os.path.join(root, 'config.json'), 'w', encoding='utf-8'))


def _write_snapshot(root, snapshot_dt, segments):
    """segments: [(first_dt, n, days)]，按天铺开写 matches.csv（其余表为空表）。"""
    snap = os.path.join(root, 'store', 'snapshots', 'dt=%s' % snapshot_dt)
    rows = []
    seq = 0
    for first, n, days in segments:
        for k in range(n):
            seq += 1
            ts = first + datetime.timedelta(days=(k % max(1, days)), seconds=(k * 37) % 3600)
            rows.append([str(seq), str(int(ts.timestamp() * 1000))])
    _write_csv(os.path.join(snap, 'matches.csv'), ['match_id', 'game_datetime'], rows)
    _write_csv(os.path.join(snap, 'participants.csv'), ['match_id', 'units_n'], [])
    _write_csv(os.path.join(snap, 'units.csv'),
               ['match_id', 'puuid', 'character_id', 'placement', 'items'], [])
    _write_csv(os.path.join(snap, 'items.csv'),
               ['match_id', 'puuid', 'unit_seq', 'item_slot', 'item'], [])
    _write_csv(os.path.join(snap, 'traits.csv'),
               ['match_id', 'trait', 'num_units', 'placement'], [])


def _run_eval_custom(tmp_path, monkeypatch, entries, snapshot_dt, segments):
    root = str(tmp_path)
    _write_config(root, entries)
    _write_snapshot(root, snapshot_dt, segments)
    monkeypatch.setattr(eval_mod, 'ROOT', root)
    monkeypatch.setattr(eval_mod, 'CFG', json.load(open(os.path.join(root, 'config.json'), encoding='utf-8')))
    monkeypatch.setattr(eval_mod, 'G7_BASELINE', os.path.join(root, 'state', 'g7_baseline.json'))
    monkeypatch.setattr(eval_mod, 'G7_NEXT', os.path.join(root, 'state', 'g7_baseline.next.json'))
    monkeypatch.setattr(eval_mod, 'g7_gate', lambda h, s: {'status': 'pass'})
    cal = sorted((datetime.datetime.fromisoformat(e['start_cst']), e['patch']) for e in entries)
    monkeypatch.setattr(patch_util, 'CAL', cal)
    rc = eval_mod.main()
    m = json.load(open(os.path.join(root, 'eval', 'metrics.json'), encoding='utf-8'))
    v = json.load(open(os.path.join(root, 'eval', 'verdict.json'), encoding='utf-8'))
    return rc, m, v


# ---------------------------------------------------------------- GAP-03
def _base_entries():
    return [
        _entry('19.2', '2026-12-16T05:00:00+08:00', '2026-12-16T06:11:22+08:00'),
        _entry('19.3', '2027-01-07T05:00:00+08:00', '2027-01-07T05:00:37+08:00'),
    ]


def test_gap03_missing_provenance_rejected():
    import patch_calendar_check
    entries = _base_entries()
    entries[1].pop('source_url')
    entries[1].pop('first_match_ts')
    failures = patch_calendar_check.check(cfg={'game': 'tft', 'patch_calendar_ts': entries})
    assert any(f.startswith('T0_SOURCE_MISSING 19.3:') for f in failures), failures


def test_gap03_t0_suspect_when_first_match_far_from_start():
    import patch_calendar_check
    entries = _base_entries()
    entries[1]['start_cst'] = '2027-01-06T05:00:00+08:00'
    # first_match 仍为 2027-01-07 05:00:37，与写错的 T0 相差 24h00m37s > 24h 采集窗口
    failures = patch_calendar_check.check(cfg={'game': 'tft', 'patch_calendar_ts': entries})
    assert any(f.startswith('T0_SUSPECT 19.3') for f in failures), failures


def test_gap03_t0_too_late_when_first_match_before_start():
    import patch_calendar_check
    entries = _base_entries()
    entries[1]['start_cst'] = '2027-01-07T06:00:00+08:00'
    failures = patch_calendar_check.check(cfg={'game': 'tft', 'patch_calendar_ts': entries})
    assert any(f.startswith('T0_TOO_LATE 19.3') for f in failures), failures


def test_gap03_negative_valid_calendar_passes():
    import patch_calendar_check
    failures = patch_calendar_check.check(cfg={'game': 'tft', 'patch_calendar_ts': _base_entries()})
    assert failures == [], failures


def test_gap03_eval_rejects_wrong_t0_attribution(tmp_path, monkeypatch):
    entries = _base_entries()
    entries[1]['start_cst'] = '2027-01-06T05:00:00+08:00'  # 照搬 19.2 的 05:00
    # 首场证据仍是 2027-01-07 05:00:37，必须判 T0_SUSPECT，不得把 01-06 20:00 的 40 局算进 19.3
    rc, m, v = _run_eval_custom(
        tmp_path, monkeypatch, entries, '2027-01-07',
        [(datetime.datetime(2027, 1, 6, 20, 0, tzinfo=CST), 40, 1)])
    counts = m['meta']['patch_counts']
    assert '19.3' not in counts or counts.get('19.3') == 0, counts
    assert counts.get('19.2') == 40, counts
    assert m['meta']['t0_check']['status'] == 'fail'
    assert any(x.startswith('T0_SUSPECT 19.3') for x in m['meta']['t0_check']['failures'])


# ---------------------------------------------------------------- GAP-05
def _p192_entry(**over):
    return _entry('19.2', '2026-12-16T05:00:00+08:00', '2026-12-16T06:11:22+08:00', **over)


def test_gap05_eval_meta_has_coverage_fields(tmp_path, monkeypatch):
    rc, m, v = _run_eval_custom(
        tmp_path, monkeypatch, [_p192_entry()], '2026-12-24',
        [(datetime.datetime(2026, 12, 16, 5, 0, tzinfo=CST), 5600, 9)])
    assert rc == 0
    meta = m['meta']
    for k in ('coverage_start_source', 'coverage_start', 'patch_alive_days',
              'observed_days', 'collect_days', 'coverage_ratio', 'n_complete'):
        assert k in meta, (k, sorted(meta.keys()))
    assert meta['coverage_start_source'] == 'announcement'
    assert meta['coverage_ratio'] >= 0.70
    assert meta['n_complete'] == 1
    assert 'G5_detail' in m['gates']
    det = m['gates']['G5_detail']['patches']['19.2']
    for k in ('matches', 'observed_days', 'collect_days', 'coverage_ratio', 'complete'):
        assert k in det, det


def test_gap05_unverified_start_downgrades_even_if_enough_matches(tmp_path, monkeypatch):
    rc, m, v = _run_eval_custom(
        tmp_path, monkeypatch, [_p192_entry(left_censored=True)], '2026-12-24',
        [(datetime.datetime(2026, 12, 16, 5, 0, tzinfo=CST), 5600, 9)])
    assert rc == 0
    meta = m['meta']
    assert meta['coverage_start_source'] == 'unverified'
    assert meta['n_complete'] == 0
    assert m['gates']['G5_patches']['status'] == 'exploratory_only'
    assert m['gates']['G5_patches']['n_patches'] == 0
    assert v['downgrade_reason'] == 'coverage_start_unverified'
    assert v['verdict'] != 'pass'


def test_gap05_negative_verified_start_is_not_locked(tmp_path, monkeypatch):
    rc, m, v = _run_eval_custom(
        tmp_path, monkeypatch, [_p192_entry()], '2026-12-24',
        [(datetime.datetime(2026, 12, 16, 5, 0, tzinfo=CST), 5600, 9)])
    assert rc == 0
    assert m['meta']['coverage_start_source'] == 'announcement'
    assert m['meta']['n_complete'] == 1
    assert v.get('downgrade_reason') != 'coverage_start_unverified'


# ---------------------------------------------------------------- GAP-04
def _det(matches, days, complete):
    return {'matches': matches, 'observed_days': days, 'collect_days': days,
            'coverage_ratio': 1.0 if complete else 0.3, 'complete': complete}


def test_gap04_g5_counts_only_complete_patches():
    counts = {'19.2': 6096, '19.3': 5700}
    detail = {'19.2': _det(6096, 22, True), '19.3': _det(5700, 2, False)}
    g = eval_mod.g5_patches(counts, 5600, 2, detail=detail)
    assert g == {'n_patches': 1, 'need': 2, 'status': 'exploratory_only'}


def test_gap04_g5_two_complete_patches_pass():
    counts = {'19.2': 6096, '19.3': 5700}
    detail = {'19.2': _det(6096, 22, True), '19.3': _det(5700, 10, True)}
    g = eval_mod.g5_patches(counts, 5600, 2, detail=detail)
    assert g == {'n_patches': 2, 'need': 2, 'status': 'pass'}


def test_gap04_negative_no_detail_fails_closed():
    # 没有覆盖证据时不得按局数算完整 patch
    g = eval_mod.g5_patches({'19.2': 9286, '19.3': 6000}, 5600, 2)
    assert g == {'n_patches': 0, 'need': 2, 'status': 'exploratory_only'}


def test_gap04_eval_two_day_patch_does_not_pass_g5(tmp_path, monkeypatch):
    entries = _base_entries()
    rc, m, v = _run_eval_custom(
        tmp_path, monkeypatch, entries, '2027-01-12',
        [(datetime.datetime(2026, 12, 16, 5, 0, tzinfo=CST), 6096, 22),
         (datetime.datetime(2027, 1, 7, 5, 0, tzinfo=CST), 5700, 2)])
    assert rc == 0
    g5 = m['gates']['G5_patches']
    assert g5['n_patches'] == 1, g5
    assert g5['status'] == 'exploratory_only'
    assert v['verdict'] == 'exploratory_only'
    det = m['gates']['G5_detail']['patches']
    assert det['19.2']['complete'] is True
    assert det['19.3']['complete'] is False
    assert det['19.3']['observed_days'] == 2
