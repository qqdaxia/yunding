#!/usr/bin/env python3
"""19.3 前置版本泛化测试：eval G5 单/双 patch 与 release_check 版本/赛季解析。

覆盖：
  1) eval.g5_patches：单完整 patch → exploratory_only；模拟双完整 patch → pass；
     未达样本门的 patch 不计入完整 patch。
  2) eval.main：合成快照跑通单 patch 与双 patch 两条路径。
  3) release_check：版本号与 Set 标识从 store patch 维表解析，不再写死 19.2 / Set 19。

用法：
  python3 -m pytest tests/test_version_generalization.py -q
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


def _cfg():
    return {
        'game': 'tft',
        'bootstrap_B': 10,
        'bootstrap_seed': 20261216,
        'min_n_unit': 60,
        'min_n_trait_bp': 40,
        'publish_min_matches': 5600,
        'publish_min_patches': 2,
        'patch_calendar_note': '',
        'patch_calendar_ts': [
            {'patch': '19.2', 'start_cst': '2026-12-16T05:00:00+08:00',
             'source_url': 'https://example.invalid/19.2', 'source_sha256': 'a' * 64,
             'first_match_ts': '2026-12-16T06:11:22+08:00',
             'verified_by': 'TEST', 'verified_at': '2027-01-01T00:00:00+08:00'},
            {'patch': '19.3', 'start_cst': '2027-01-06T05:00:00+08:00',
             'source_url': 'https://example.invalid/19.3', 'source_sha256': 'b' * 64,
             'first_match_ts': '2027-01-06T05:00:37+08:00',
             'verified_by': 'TEST', 'verified_at': '2027-01-01T00:00:00+08:00'},
        ],
    }


def _write_csv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _ms(y, m, d, h=12):
    return int(datetime.datetime(y, m, d, h, tzinfo=CST).timestamp() * 1000)


def _make_snapshot(root, patches):
    """patches: [(patch, start_y, start_m, start_d, n_matches), ...]，按 16 个自然日铺开。"""
    snap = os.path.join(root, 'store', 'snapshots', 'dt=2027-01-26')
    matches = []
    mid = 1000
    for _p, y, m, d, n in patches:
        base = _ms(y, m, d)
        for k in range(n):
            ts = base + (k % 16) * 86400000 + ((k * 37) % 3600) * 1000
            matches.append([str(mid), str(ts)])
            mid += 1
    _write_csv(os.path.join(snap, 'matches.csv'), ['match_id', 'game_datetime'], matches)
    _write_csv(os.path.join(snap, 'participants.csv'), ['match_id', 'units_n'], [])
    _write_csv(os.path.join(snap, 'units.csv'),
               ['match_id', 'puuid', 'character_id', 'placement', 'items'], [])
    _write_csv(os.path.join(snap, 'traits.csv'),
               ['match_id', 'trait', 'num_units', 'placement'], [])


def _run_eval(tmp_path, monkeypatch, patches):
    root = str(tmp_path)
    _make_snapshot(root, patches)
    monkeypatch.setattr(eval_mod, 'ROOT', root)
    monkeypatch.setattr(eval_mod, 'CFG', _cfg())
    monkeypatch.setattr(eval_mod, 'G7_BASELINE', os.path.join(root, 'state', 'g7_baseline.json'))
    monkeypatch.setattr(eval_mod, 'G7_NEXT', os.path.join(root, 'state', 'g7_baseline.next.json'))
    monkeypatch.setattr(eval_mod, 'g7_gate', lambda h, s: {'status': 'pass'})
    # patch 日历追加 19.3，使双 patch 快照能按 CST 时间戳归属到 19.3
    cal = sorted(patch_util.CAL + [
        (datetime.datetime(2027, 1, 6, 5, tzinfo=CST), '19.3')])
    monkeypatch.setattr(patch_util, 'CAL', cal)
    assert eval_mod.main() == 0
    m = json.load(open(os.path.join(root, 'eval', 'metrics.json'), encoding='utf-8'))
    v = json.load(open(os.path.join(root, 'eval', 'verdict.json'), encoding='utf-8'))
    return m, v


def _cov(matches, complete):
    return {'matches': matches, 'observed_days': 9, 'collect_days': 9,
            'coverage_ratio': 0.9, 'complete': complete}


def test_g5_single_patch_exploratory():
    g = eval_mod.g5_patches({'19.1': 3975, '19.2': 9286}, 5600, 2,
                            detail={'19.1': _cov(3975, False), '19.2': _cov(9286, True)})
    assert g == {'n_patches': 1, 'need': 2, 'status': 'exploratory_only'}


def test_g5_dual_patch_pass():
    g = eval_mod.g5_patches({'19.2': 9286, '19.3': 6000}, 5600, 2,
                            detail={'19.2': _cov(9286, True), '19.3': _cov(6000, True)})
    assert g == {'n_patches': 2, 'need': 2, 'status': 'pass'}


def test_g5_incomplete_patch_not_counted():
    # 19.3 差 1 局未达样本门，仍只有 1 个完整 patch
    g = eval_mod.g5_patches({'19.2': 9286, '19.3': 5599}, 5600, 2,
                            detail={'19.2': _cov(9286, True), '19.3': _cov(5599, False)})
    assert g == {'n_patches': 1, 'need': 2, 'status': 'exploratory_only'}
    # 恰好达到样本门且其他完整条件满足则计入
    g = eval_mod.g5_patches({'19.2': 5600, '19.3': 5600}, 5600, 2,
                            detail={'19.2': _cov(5600, True), '19.3': _cov(5600, True)})
    assert g == {'n_patches': 2, 'need': 2, 'status': 'pass'}


def test_eval_main_single_patch(tmp_path, monkeypatch):
    m, v = _run_eval(tmp_path, monkeypatch, [('19.2', 2026, 12, 20, 5600)])
    assert m['gates']['G5_patches'] == {'n_patches': 1, 'need': 2, 'status': 'exploratory_only'}
    assert m['meta']['patch'] == '19.2'
    assert v['verdict'] == 'exploratory_only'


def test_eval_main_dual_patch(tmp_path, monkeypatch):
    m, v = _run_eval(tmp_path, monkeypatch, [
        ('19.2', 2026, 12, 20, 5600),
        ('19.3', 2027, 1, 10, 5600),
    ])
    assert m['gates']['G5_patches'] == {'n_patches': 2, 'need': 2, 'status': 'pass'}
    assert m['meta']['patch'] == '19.3'
    assert v['verdict'] == 'pass'


def _make_release_root(tmp_path, ver='19.3', season='Set 19', report_ver=None):
    root = tmp_path
    os.makedirs(root / 'store' / 'dim_v2', exist_ok=True)
    rows = [
        ['tft', 'tft:19.2', 'Set 19', '16.24', '2026-12-16', '2027-01-05', 'x', '', ''],
        ['tft', 'tft:%s' % ver, season, '16.25', '2027-01-06', '', 'x', '', ''],
    ]
    with open(root / 'store' / 'dim_v2' / 'patch_calendar.csv', 'w',
              encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['game', 'patch_id', 'season_label', 'official_version', 'start_date',
                    'end_date', 'date_basis', 'data_url', 'note'])
        w.writerows(rows)
    json.dump({'game': 'tft', 'stats': {'r': 9, 'loss_budget_lv': 20, 'q_target': 0.05},
               'patch_calendar_ts': [
                   {'patch': '19.2', 'start_cst': '2026-12-16T05:00:00+08:00'},
                   {'patch': ver, 'start_cst': '2027-01-06T05:00:00+08:00'}]},
              open(root / 'config.json', 'w', encoding='utf-8'))
    slug = season.replace(' ', '').lower()
    pages = ['index.html', 'quick.html', 'guide.html', '%s-stats.html' % slug,
             'lineups.html', 'lineups_detail.html', 'item_scores.html',
             'deviations.html', 'portal.html', 'jjc.html']
    os.makedirs(root / 'reports', exist_ok=True)
    text = report_ver or ver
    for name in pages:
        (root / 'reports' / name).write_text('<p>%s</p>' % text, encoding='utf-8')
    json.dump({'files': []}, open(root / 'manifest.json', 'w', encoding='utf-8'))
    os.makedirs(root / 'eval', exist_ok=True)
    slice_bytes = json.dumps({'patch': ver, 'match_ids': []}).encode('utf-8')
    (root / 'eval' / 'slice.json').write_bytes(slice_bytes)
    sha = hashlib.sha256(slice_bytes).hexdigest()
    json.dump({'meta': {'slice_sha256': sha}, 'H1': {'unit': 'player-match', 'verdict': 'exploratory_only'}},
              open(root / 'eval' / 'hypotheses.json', 'w', encoding='utf-8'))
    os.makedirs(root / 'state', exist_ok=True)
    json.dump({'d': 0, 'q_current': 0.1, 'q_gate': 0.05, 'meta': {'slice_sha256': sha}},
              open(root / 'state' / 'qbudget.json', 'w', encoding='utf-8'))
    return root


AT_AFTER_T0 = datetime.datetime(2027, 1, 10, 12, 0, tzinfo=CST)


def test_release_check_version_from_dim_table(tmp_path):
    root = _make_release_root(tmp_path, ver='19.3', season='Set 19')
    assert release_check.version_meta(root, at=AT_AFTER_T0) == ('19.3', 'set19')
    fails, oks = release_check.check(root, now=AT_AFTER_T0)
    assert fails == [], fails
    assert 'set19-stats.html' in oks


def test_release_check_next_season_slug(tmp_path):
    root = _make_release_root(tmp_path, ver='19.3', season='Set 20')
    assert release_check.version_meta(root, at=AT_AFTER_T0) == ('19.3', 'set20')
    fails, oks = release_check.check(root, now=AT_AFTER_T0)
    assert fails == [], fails
    assert 'set20-stats.html' in oks


def test_release_check_stale_version_fails(tmp_path):
    root = _make_release_root(tmp_path, ver='19.3', season='Set 19', report_ver='19.2')
    fails, _ = release_check.check(root, now=AT_AFTER_T0)
    assert 'no_version index.html' in fails
    assert 'no_version set19-stats.html' in fails


def test_patch_util_config_fallback(tmp_path):
    json.dump({'game': 'tft', 'patch_calendar_ts': [
        {'patch': '19.1', 'start_cst': '2026-12-02T00:00:00+08:00'},
        {'patch': '19.2', 'start_cst': '2026-12-16T05:00:00+08:00'},
    ]}, open(tmp_path / 'config.json', 'w', encoding='utf-8'))
    assert patch_util.current_patch(root=str(tmp_path)) == '19.2'
    assert patch_util.season_slug(root=str(tmp_path)) is None
