#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二阶段接缝集成测试：dry-run、分区合并、主 raw 写入者抢锁拒绝。"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
sys.path.insert(0, str(SRC))

import raw_partition as rp  # noqa: E402


def make_record(cid, *, official=True, salt=0):
    raw_mid = ('KR_' if official else '') + str(cid)
    return {
        'metadata': {'match_id': raw_mid, 'source': 'riot_match_v1' if official else 'dakgg'},
        'info': {
            'matchId': raw_mid,
            'game_datetime': 1797523200000 + int(salt),
            'game_length': 1800 + int(salt),
            'queue_id': 1100,
            'tft_set_number': 19,
            'participants': [
                {'puuid': 'p%d' % i, 'placement': i, 'level': 8, 'units': []}
                for i in range(1, 9)
            ],
        },
    }


def write_main(path, records):
    path.write_bytes(json.dumps(records, ensure_ascii=False).encode('utf-8'))


def stage_script_root(tmp_path, name='root'):
    root = tmp_path / name
    (root / 'scripts').mkdir(parents=True)
    (root / 'src').mkdir()
    (root / 'state').mkdir()
    (root / 'raw' / 'matches').mkdir(parents=True)
    shutil.copy2(ROOT / 'scripts' / 'daily_collect.sh', root / 'scripts' / 'daily_collect.sh')
    shutil.copy2(ROOT / 'config.json', root / 'config.json')
    (root / 'src' / 'expand.py').write_text('# placeholder\n', encoding='utf-8')
    key = root / 'state' / 'riot.key'
    key.write_text('dummy-key', encoding='utf-8')
    key.chmod(0o600)
    return root


def stage_writer(tmp_path, script_name, with_config=False):
    root = tmp_path / script_name.replace('.py', '')
    (root / 'src').mkdir(parents=True)
    (root / 'state').mkdir()
    (root / 'raw').mkdir()
    shutil.copy2(SRC / 'raw_partition.py', root / 'src' / 'raw_partition.py')
    shutil.copy2(SRC / script_name, root / 'src' / script_name)
    if with_config:
        shutil.copy2(ROOT / 'config.json', root / 'config.json')
    return root


def run_dry(root, *args):
    return subprocess.run(
        ['bash', str(root / 'scripts' / 'daily_collect.sh'), *args],
        capture_output=True, text=True, timeout=30,
    )


def test_daily_collect_dry_run_legacy_default_and_hourly(tmp_path):
    root = stage_script_root(tmp_path)
    legacy = run_dry(root, '--date', '2026-12-20', '--dry-run')
    assert legacy.returncode == 0, legacy.stderr
    assert '采集模式     : legacy' in legacy.stdout
    assert 'dry-run 新增 : 0' in legacy.stdout
    assert 'dry-run 跳过 : 0' in legacy.stdout
    assert 'TARGET_MATCHES=' in legacy.stdout
    assert not (root / 'logs').exists()
    assert not (root / '.run.lock').exists()

    hourly = run_dry(root, '--mode', 'hourly', '--date', '2026-12-20', '--dry-run')
    assert hourly.returncode == 0, hourly.stderr
    assert '采集模式     : hourly' in hourly.stdout
    assert 'raw/incremental/dt=' in hourly.stdout
    assert 'hour=' in hourly.stdout
    assert '--from-partitions' in hourly.stdout
    assert 'dry-run 新增 : 0' in hourly.stdout
    assert 'dry-run 跳过 : 0' in hourly.stdout
    assert not (root / 'state' / 'locks').exists()
    assert not (root / 'raw' / 'incremental').exists()


def test_daily_collect_hourly_mode_writes_only_partition(tmp_path):
    root = stage_script_root(tmp_path)
    shutil.copy2(SRC / 'raw_partition.py', root / 'src' / 'raw_partition.py')
    main = root / 'raw' / 'matches.json'
    write_main(main, [make_record(2001)])
    before_main = main.read_bytes()
    stub = '''import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_partition as rp
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "raw")
dt = os.environ["PARTITION_DT"]
hour = os.environ["PARTITION_HOUR"]
mid = "KR_2999"
rec = {"metadata": {"match_id": mid, "source": "riot_match_v1"},
       "info": {"matchId": mid, "game_datetime": 1797523200000, "game_length": 1800,
                "queue_id": 1100, "tft_set_number": 19,
                "participants": [{"puuid": "p%d" % i, "placement": i, "level": 8, "units": []}
                                 for i in range(1, 9)]}}
if rp.write_match(RAW, dt, hour, rec)["status"] != "written":
    sys.exit(1)
rp.seal_partition(RAW, dt, hour)
print("STUB_PARTITION_OK", flush=True)
'''
    (root / 'src' / 'expand.py').write_text(stub, encoding='utf-8')
    run = subprocess.run(
        ['bash', str(root / 'scripts' / 'daily_collect.sh'), '--mode', 'hourly', '--date', '2026-12-20'],
        capture_output=True, text=True, timeout=30,
    )
    assert run.returncode == 0, run.stderr + run.stdout
    assert main.read_bytes() == before_main
    dt, hour = rp.partition_now()
    part = root / 'raw' / 'incremental' / ('dt=' + dt) / ('hour=' + hour)
    assert (part / '2999.json').exists()
    assert (part / '_SUCCESS').exists()
    summary = json.loads((root / 'state' / 'daily_collect' / ('hourly_%s_%s.json' % (dt, hour))).read_text(encoding='utf-8'))
    assert summary['mode'] == 'hourly'
    assert summary['written'] == 1
    assert summary['new'] == 1
    assert summary['sealed'] == 1
    assert summary['reason'] == 'ok'
    assert not list((root / 'raw' / 'matches').iterdir())


def test_merge_cli_partitions_no_loss_no_dup(tmp_path):
    raw = tmp_path / 'raw'
    raw.mkdir()
    state = tmp_path / 'state'
    main = raw / 'matches.json'
    write_main(main, [make_record(2101), make_record(2102)])
    dt = '2026-12-20'
    rp.write_match(raw, dt, '00', make_record(2103))
    rp.write_match(raw, dt, '00', make_record(2101))
    rp.seal_partition(raw, dt, '00')
    rp.write_match(raw, dt, '01', make_record(2103))
    rp.write_match(raw, dt, '01', make_record(2104))
    rp.seal_partition(raw, dt, '01')

    cmd = [sys.executable, str(SRC / 'merge_incremental.py'),
           '--raw-root', str(raw), '--state-dir', str(state)]
    first = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert first.returncode == 0, first.stderr
    assert 'MERGED' in first.stdout
    ids = [rp.rec_id(m) for m in json.loads(main.read_text(encoding='utf-8'))]
    assert set(ids) == {'2101', '2102', '2103', '2104'}
    assert len(ids) == len(set(ids))
    bytes1 = main.read_bytes()

    second = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert second.returncode == 0, second.stderr
    assert 'added=0' in second.stdout
    assert main.read_bytes() == bytes1


def test_filter_raw_refuses_when_merge_lock_busy_then_succeeds(tmp_path):
    root = stage_writer(tmp_path, 'filter_raw.py')
    main = root / 'raw' / 'matches.json'
    write_main(main, [make_record(3101), make_record(3102)])
    before = main.read_bytes()
    lock = rp.FileLock(rp.merge_lock_path(str(root / 'state')), wait_sec=0, role='test-holder')
    with lock:
        busy = subprocess.run([sys.executable, str(root / 'src' / 'filter_raw.py')],
                              capture_output=True, text=True, timeout=30)
    assert busy.returncode == 3, busy.stderr
    assert 'MERGE_LOCK_BUSY' in (busy.stdout + busy.stderr)
    assert main.read_bytes() == before
    assert not list((root / 'raw').glob('matches.json.tmp.*'))

    ok = subprocess.run([sys.executable, str(root / 'src' / 'filter_raw.py')],
                        capture_output=True, text=True, timeout=30)
    assert ok.returncode == 0, ok.stderr
    assert 'filter_raw 2 -> 2 dropped 0' in ok.stdout
    assert not list((root / 'raw').glob('matches.json.tmp.*'))


def test_merge_riot_backfill_refuses_when_merge_lock_busy(tmp_path):
    root = stage_writer(tmp_path, 'merge_riot_backfill.py')
    (root / 'state').mkdir(exist_ok=True)
    (root / 'raw' / 'matches_riot').mkdir(exist_ok=True)
    main = root / 'raw' / 'matches.json'
    write_main(main, [make_record(4101)])
    (root / 'state' / 'dakgg_ids.json').write_text('[]', encoding='utf-8')
    before = main.read_bytes()
    lock = rp.FileLock(rp.merge_lock_path(str(root / 'state')), wait_sec=0, role='test-holder')
    with lock:
        busy = subprocess.run([sys.executable, str(root / 'src' / 'merge_riot_backfill.py')],
                              capture_output=True, text=True, timeout=30)
    assert busy.returncode == 3, busy.stderr
    assert 'MERGE_LOCK_BUSY' in (busy.stdout + busy.stderr)
    assert main.read_bytes() == before
    assert not (root / 'state' / 'merge_backfill.json').exists()


def test_import_dakgg_refuses_when_merge_lock_busy(tmp_path):
    root = stage_writer(tmp_path, 'import_dakgg.py')
    main = root / 'raw' / 'matches.json'
    write_main(main, [make_record(5101)])
    src_jsonl = tmp_path / 'dakgg.jsonl'
    src_jsonl.write_text(json.dumps(make_record(5102, official=False)) + '\n', encoding='utf-8')
    before = main.read_bytes()
    lock = rp.FileLock(rp.merge_lock_path(str(root / 'state')), wait_sec=0, role='test-holder')
    with lock:
        busy = subprocess.run([sys.executable, str(root / 'src' / 'import_dakgg.py'), str(src_jsonl)],
                              capture_output=True, text=True, timeout=30)
    assert busy.returncode == 3, busy.stderr
    assert 'MERGE_LOCK_BUSY' in (busy.stdout + busy.stderr)
    assert main.read_bytes() == before
    assert not (root / 'state' / 'import_dakgg.json').exists()


def test_fetch_refuses_when_merge_lock_busy(tmp_path):
    root = stage_writer(tmp_path, 'fetch.py', with_config=True)
    for tier in ('challenger', 'grandmaster', 'master'):
        (root / 'raw' / f'league_{tier}.json').write_text('{"entries": []}', encoding='utf-8')
    env = dict(os.environ, RGAPI_KEY='dummy-key')
    lock = rp.FileLock(rp.merge_lock_path(str(root / 'state')), wait_sec=0, role='test-holder')
    with lock:
        busy = subprocess.run([sys.executable, str(root / 'src' / 'fetch.py')],
                              capture_output=True, text=True, timeout=30, env=env)
    assert busy.returncode == 3, busy.stderr
    assert 'MERGE_LOCK_BUSY' in (busy.stdout + busy.stderr)
    assert not (root / 'raw' / 'matches.json').exists()
