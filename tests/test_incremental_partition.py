#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增量分区写入与合并的第一阶段回归测试。

覆盖：
  1) 并行 3 小时分区 + 一次合并：不丢局、不重复（跨分区重复 match_id 去重）
  2) 半写/未封口分区：不进入合并；封口后下一轮可续上
  3) 已封口分区 hash 不符：fail-closed，主 raw 不动
  4) 同 canonical match_id 异内容冲突：fail-closed，主 raw 不动
  5) 合并前主 raw 被外部改写（CAS 失败）：fail-closed，不覆盖
  6) 两次合并字节一致、幂等
  7) 单局不可变发布、重复写入/冲突、_FAILED 分区
"""
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import raw_partition as rp  # noqa: E402
import merge_incremental as mi  # noqa: E402


def make_record(cid, *, official=True, salt=0):
    raw_mid = ('KR_' if official else '') + str(cid)
    return {
        'metadata': {
            'match_id': raw_mid,
            'source': 'riot_match_v1' if official else 'dakgg',
            'data_version': '6',
        },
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


def setup_root(tmp_path):
    raw = tmp_path / 'raw'
    raw.mkdir()
    state = tmp_path / 'state'
    main = raw / 'matches.json'
    return raw, state, main


def write_main(main, records):
    main.write_bytes(json.dumps(records, ensure_ascii=False).encode('utf-8'))


def load_ids(main):
    data = json.loads(main.read_text(encoding='utf-8'))
    return [rp.rec_id(m) for m in data]


def test_parallel_three_hour_partitions_then_one_merge_no_loss_no_dup(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(1001), make_record(1002)])

    dt = '2026-12-20'
    batches = {
        '00': [make_record(2001), make_record(2002), make_record(1001)],
        '01': [make_record(2004), make_record(2005), make_record(2001)],
        '02': [make_record(2006), make_record(2005)],
    }
    errors = []
    barrier = threading.Barrier(3)

    def writer(hour):
        try:
            barrier.wait(timeout=5)
            for rec in batches[hour]:
                with rp.partition_lock(raw, dt, hour, state_dir=state, wait_sec=5):
                    rp.write_match(raw, dt, hour, rec)
            with rp.partition_lock(raw, dt, hour, state_dir=state, wait_sec=5):
                rp.seal_partition(raw, dt, hour)
        except Exception as e:  # pragma: no cover - 失败时由断言给出
            errors.append((hour, repr(e)))

    threads = [threading.Thread(target=writer, args=(h,)) for h in batches]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not errors, errors

    result = mi.merge_incremental(raw_root=raw, state_dir=state)
    ids = load_ids(main)
    expected = {'1001', '1002', '2001', '2002', '2004', '2005', '2006'}
    assert set(ids) == expected
    assert len(ids) == len(set(ids)) == len(expected)
    assert result['baseline_missing'] == 0
    assert result['added'] == 5
    assert result['skipped_duplicate'] == 3
    assert (raw / 'incremental' / ('dt=' + dt) / 'hour=00' / '1001.json').exists()
    # 分区文件写后只读，且主 raw 未写到旧目录
    mode = stat.S_IMODE(os.stat(raw / 'incremental' / ('dt=' + dt) / 'hour=00' / '2001.json').st_mode)
    assert mode == 0o444
    assert not (raw / 'matches').exists()


def test_half_written_partition_not_merged_until_sealed(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(3001)])
    dt = '2026-12-20'

    # hour=00 只写了文件但未封口，并留有临时文件
    rp.write_match(raw, dt, '00', make_record(3003))
    pdir = Path(rp.partition_dir(raw, dt, '00'))
    (pdir / '.tmp.3004.1234.tmp').write_text('half-written', encoding='utf-8')
    # hour=01 正常封口
    rp.write_match(raw, dt, '01', make_record(3002))
    rp.seal_partition(raw, dt, '01')

    result = mi.merge_incremental(raw_root=raw, state_dir=state)
    assert set(load_ids(main)) == {'3001', '3002'}
    assert result['open_partitions'] == ['incremental/dt=2026-12-20/hour=00']
    assert result['added'] == 1

    # 下一轮封口后，完整文件可续上；半截临时文件仍被忽略
    rp.seal_partition(raw, dt, '00')
    result2 = mi.merge_incremental(raw_root=raw, state_dir=state)
    assert set(load_ids(main)) == {'3001', '3002', '3003'}
    assert result2['added'] == 1
    assert len(load_ids(main)) == len(set(load_ids(main)))


def test_hash_bad_partition_fails_closed_without_touching_main(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(4001)])
    dt = '2026-12-20'
    rp.write_match(raw, dt, '00', make_record(4002))
    rp.seal_partition(raw, dt, '00')
    before = main.read_bytes()

    # 破坏已发布文件内容，使 hash 与 manifest 不一致
    target = Path(rp.partition_dir(raw, dt, '00')) / '4002.json'
    target.chmod(0o644)
    target.write_bytes(target.read_bytes()[:-1] + b' ')

    with pytest.raises(mi.MergeValidationError) as cm:
        mi.merge_incremental(raw_root=raw, state_dir=state)
    assert cm.value.exit_code == 5
    assert main.read_bytes() == before
    assert not list(raw.glob('matches.json.tmp.*'))


def test_duplicate_id_different_content_fails_closed(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(5000)])
    dt = '2026-12-20'
    # 同一 canonical id 在两个分区里内容不同
    rp.write_match(raw, dt, '00', make_record(5001, salt=1))
    rp.write_match(raw, dt, '01', make_record(5001, salt=2))
    rp.seal_partition(raw, dt, '00')
    rp.seal_partition(raw, dt, '01')
    before = main.read_bytes()

    with pytest.raises(mi.MergeConflictError) as cm:
        mi.merge_incremental(raw_root=raw, state_dir=state)
    assert cm.value.exit_code == 6
    assert main.read_bytes() == before
    conflicts = json.loads((state / 'merge_conflicts.json').read_text(encoding='utf-8'))
    assert conflicts['conflicts'][0]['match_id'] == '5001'


def test_cas_failure_aborts_without_overwriting(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(6001)])
    dt = '2026-12-20'
    rp.write_match(raw, dt, '00', make_record(6002))
    rp.seal_partition(raw, dt, '00')

    external = json.dumps([make_record(6001), make_record(6999)], ensure_ascii=False).encode('utf-8')

    def external_writer():
        # 模拟不受合并锁保护的写者在临时文件复核后、CAS 前改写主 raw
        main.write_bytes(external)

    with pytest.raises(mi.MergeCasError) as cm:
        mi.merge_incremental(raw_root=raw, state_dir=state, before_replace=external_writer)
    assert cm.value.exit_code == 7
    assert main.read_bytes() == external
    assert '6002' not in set(load_ids(main))
    assert not list(raw.glob('matches.json.tmp.*'))


def test_two_merges_are_byte_identical_and_idempotent(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(7001)])
    dt = '2026-12-20'
    rp.write_match(raw, dt, '00', make_record(7002))
    rp.write_match(raw, dt, '01', make_record(7003))
    rp.seal_partition(raw, dt, '00')
    rp.seal_partition(raw, dt, '01')

    first = mi.merge_incremental(raw_root=raw, state_dir=state)
    bytes_after_first = main.read_bytes()
    second = mi.merge_incremental(raw_root=raw, state_dir=state)
    assert first['written'] is True
    assert first['added'] == 2
    assert second['written'] is False
    assert second['added'] == 0
    assert second['baseline_missing'] == 0
    assert main.read_bytes() == bytes_after_first
    assert first['main_sha256'] == second['main_sha256']


def test_write_match_immutable_idempotent_and_conflict(tmp_path):
    raw, _, _ = setup_root(tmp_path)
    dt = '2026-12-20'
    rec = make_record(8001)
    first = rp.write_match(raw, dt, '00', rec)
    assert first['status'] == 'written'
    path = Path(first['path'])
    before = path.read_bytes()
    second = rp.write_match(raw, dt, '00', rec)
    assert second['status'] == 'skipped_existing'
    assert path.read_bytes() == before

    with pytest.raises(rp.PartitionConflictError):
        rp.write_match(raw, dt, '00', make_record(8001, salt=9))
    assert path.read_bytes() == before
    assert not list(path.parent.glob('.tmp.*'))


def test_failed_partition_aborts_merge(tmp_path):
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(9001)])
    dt = '2026-12-20'
    rp.write_match(raw, dt, '00', make_record(9002))
    rp.mark_failed(raw, dt, '00', '模拟写失败')
    before = main.read_bytes()

    with pytest.raises(mi.MergeValidationError) as cm:
        mi.merge_incremental(raw_root=raw, state_dir=state)
    assert cm.value.exit_code == 5
    assert main.read_bytes() == before


def test_flock_is_exclusive_across_processes_on_shared_mount(tmp_path):
    """共享盘 flock 实测：一个进程持锁时另一进程非阻塞抢锁必须失败，释放后可取。"""
    lock_path = tmp_path / 'locks' / 'merge.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    holder_code = (
        'import fcntl, os, sys, time\n'
        'f = open(sys.argv[1], "r+")\n'
        'fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n'
        'print("HELD", flush=True)\n'
        'time.sleep(3)\n'
    )
    probe_code = (
        'import fcntl, sys\n'
        'f = open(sys.argv[1], "r+")\n'
        'try:\n'
        '    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n'
        '    print("ACQUIRED")\n'
        'except BlockingIOError:\n'
        '    print("BUSY")\n'
    )
    open(lock_path, 'a').close()
    holder = subprocess.Popen([sys.executable, '-c', holder_code, str(lock_path)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == 'HELD'
        out = subprocess.run([sys.executable, '-c', probe_code, str(lock_path)],
                             capture_output=True, text=True, check=True)
        assert out.stdout.strip() == 'BUSY'
        # 模块 FileLock 同样应报 LOCK_BUSY
        with pytest.raises(rp.LockBusyError):
            rp.FileLock(str(lock_path), wait_sec=0).acquire()
    finally:
        holder.terminate()
        holder.wait(timeout=5)
    out2 = subprocess.run([sys.executable, '-c', probe_code, str(lock_path)],
                          capture_output=True, text=True, check=True)
    assert out2.stdout.strip() == 'ACQUIRED'
    # 模块锁释放后可正常再加锁
    with rp.FileLock(str(lock_path), wait_sec=0):
        pass


def test_sigkill_releases_flock_and_stale_metadata_does_not_block_new_holder(tmp_path):
    """kill -9 持锁进程后 flock 由内核释放；文件里残留的 pid/role 元数据不阻挡新进程取锁。"""
    lock_path = tmp_path / 'locks' / 'merge.lock'
    holder_code = (
        'import os, sys, time\n'
        'sys.path.insert(0, sys.argv[2])\n'
        'import raw_partition as rp\n'
        'lock = rp.FileLock(sys.argv[1], wait_sec=0, role="filter_raw")\n'
        'lock.acquire()\n'
        'print("HELD pid=%d" % os.getpid(), flush=True)\n'
        'time.sleep(60)\n'
    )
    holder = subprocess.Popen(
        [sys.executable, '-c', holder_code, str(lock_path), str(ROOT / 'src')],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        line = holder.stdout.readline().strip()
        assert line == 'HELD pid=%d' % holder.pid, line
        meta = json.loads(lock_path.read_text(encoding='utf-8'))
        assert meta['pid'] == holder.pid
        assert meta['role'] == 'filter_raw'

        # 持锁期间非阻塞抢锁失败（判锁依据是 flock，不是文件里的 pid）
        with pytest.raises(rp.LockBusyError):
            rp.FileLock(str(lock_path), wait_sec=0, role='probe').acquire()

        holder.kill()  # SIGKILL
        holder.wait(timeout=5)
        assert holder.returncode == -9
        assert not Path('/proc/%d' % holder.pid).exists()

        # 锁文件仍保留旧 owner JSON（残留痕迹），但内核已释放 flock
        stale = json.loads(lock_path.read_text(encoding='utf-8'))
        assert stale['pid'] == holder.pid
        assert stale['role'] == 'filter_raw'

        with rp.FileLock(str(lock_path), wait_sec=0, role='merge') as lock:
            assert lock.owner['pid'] == os.getpid()
            assert lock.owner['role'] == 'merge'
        # 新持有者释放后仍可再次取锁
        with rp.FileLock(str(lock_path), wait_sec=0, role='merge'):
            pass
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=5)


def test_stale_merge_lock_from_dead_pid_does_not_block_merge(tmp_path):
    """死 pid 的残留 merge.lock 元数据不阻挡 merge_incremental，合并成功后覆盖 owner。"""
    raw, state, main = setup_root(tmp_path)
    write_main(main, [make_record(9501)])
    dt = '2026-12-20'
    rp.write_match(raw, dt, '00', make_record(9502))
    rp.seal_partition(raw, dt, '00')

    lock_path = Path(rp.merge_lock_path(str(state)))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps({
        'lock': 'merge.lock', 'role': 'filter_raw', 'pid': 3420,
        'host': 'dead-host', 'token': 'deadbeef',
        'acquired_at': '2026-12-25T00:18:52+08:00',
    }), encoding='utf-8')

    result = mi.merge_incremental(raw_root=raw, state_dir=state)
    assert result['added'] == 1
    assert result['written'] is True
    assert set(load_ids(main)) == {'9501', '9502'}
    meta = json.loads(lock_path.read_text(encoding='utf-8'))
    assert meta['role'] == 'merge'
    assert meta['pid'] == os.getpid()
