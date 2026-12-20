# -*- coding: utf-8 -*-
"""日重建合并：把已封口增量分区按 canonical match_id 并入主 raw/matches.json。

只做合并与校验，不改其他入口：
  - 输入：现有 raw/matches.json（基线）+ raw/incremental/dt=*/hour=*/ 已封口分区；
  - 幂等键：canonical match_id（去 KR_ 前缀），官方记录优先；
  - 守卫：基线一局不少（只增不减）；同 id 异内容冲突 fail-closed；
  - 原子性：临时文件 fsync + 复核 → 基线摘要 CAS 复核 → os.replace → fsync 目录；
  - 中断重跑：输入只读且输出顺序确定，重跑收敛且两次合并字节一致；
  - 锁：state/locks/merge.lock（flock，同进程/跨进程互斥）。
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_partition as rp  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DEFAULT_RAW = os.path.join(ROOT, 'raw')
CST = rp.CST
SCHEMA_VERSION = rp.SCHEMA_VERSION


class MergeError(Exception):
    exit_code = 1


class MergeBusyError(MergeError):
    exit_code = 3


class MergeGuardError(MergeError):
    exit_code = 4


class MergeValidationError(MergeError):
    exit_code = 5


class MergeConflictError(MergeError):
    exit_code = 6


class MergeCasError(MergeError):
    exit_code = 7


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _read_baseline(main_path):
    if not os.path.exists(main_path):
        raise MergeValidationError('BASELINE_MISSING %s' % main_path)
    try:
        with open(main_path, 'rb') as f:
            raw = f.read()
        data = json.loads(raw.decode('utf-8'))
    except Exception as e:
        raise MergeValidationError('BASELINE_UNREADABLE %s: %s' % (main_path, e)) from e
    if not isinstance(data, list):
        raise MergeValidationError('BASELINE_NOT_ARRAY %s' % main_path)
    chosen = {}
    order = []
    for idx, record in enumerate(data):
        why = rp.validate_match(record)
        if why:
            raise MergeValidationError('BASELINE_INVALID[%d]:%s' % (idx, why))
        cid = rp.rec_id(record)
        if cid in chosen:
            raise MergeValidationError('BASELINE_DUPLICATE_ID:%s' % cid)
        chosen[cid] = record
        order.append(cid)
    return chosen, order, _sha256_bytes(raw)


def _find_duplicate_conflict(cid, prev, new, source, conflicts):
    conflicts.append({
        'match_id': cid,
        'existing_official': rp.is_official(prev),
        'new_official': rp.is_official(new),
        'existing_digest': rp.record_digest(prev),
        'new_digest': rp.record_digest(new),
        'new_source': source,
    })


def _write_conflicts(state_dir, conflicts):
    if not conflicts:
        return
    try:
        os.makedirs(state_dir, exist_ok=True)
        rp.atomic_write_json(os.path.join(state_dir, 'merge_conflicts.json'),
                             {'conflicts': conflicts}, indent=1)
    except Exception:
        # 冲突已使主流程失败，记录失败不覆盖原始异常
        pass


def _merge_record(chosen, new_ids, record, source, counts, conflicts):
    why = rp.validate_match(record)
    if why:
        raise MergeValidationError('RECORD_INVALID %s: %s' % (source, why))
    cid = rp.rec_id(record)
    if cid in chosen:
        prev = chosen[cid]
        if rp.record_digest(prev) == rp.record_digest(record):
            counts['skipped_duplicate'] += 1
            return
        if rp.is_official(record) and not rp.is_official(prev):
            chosen[cid] = record
            counts['replaced_by_official'] += 1
            return
        if rp.is_official(prev) and not rp.is_official(record):
            counts['skipped_lower_priority'] += 1
            return
        _find_duplicate_conflict(cid, prev, record, source, conflicts)
        raise MergeConflictError('DUPLICATE_CONFLICT id=%s source=%s' % (cid, source))
    chosen[cid] = record
    new_ids.add(cid)
    counts['added'] += 1


def _write_temp_and_verify(main_path, records):
    """写临时文件、fsync、完整重读复核；返回 (tmp_path, bytes_sha256)。"""
    parent = os.path.dirname(os.path.abspath(main_path))
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, 'matches.json.tmp.%d.%s' % (os.getpid(), uuid.uuid4().hex[:8]))
    payload = json.dumps(records, ensure_ascii=False).encode('utf-8')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    # 替换前完整重读复核
    try:
        with open(tmp, 'rb') as f:
            tmp_data = f.read()
        parsed = json.loads(tmp_data.decode('utf-8'))
        if not isinstance(parsed, list) or len(parsed) != len(records):
            raise MergeValidationError('TEMP_VERIFY_COUNT_MISMATCH')
        if [rp.rec_id(x) for x in parsed] != [rp.rec_id(x) for x in records]:
            raise MergeValidationError('TEMP_VERIFY_ORDER_MISMATCH')
        for idx, record in enumerate(parsed):
            why = rp.validate_match(record)
            if why:
                raise MergeValidationError('TEMP_VERIFY_RECORD[%d]:%s' % (idx, why))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return tmp, _sha256_bytes(tmp_data)


def _write_state(state_dir, state):
    os.makedirs(state_dir, exist_ok=True)
    rp.atomic_write_json(os.path.join(state_dir, 'merge_state.json'), state, indent=1)
    runs = os.path.join(state_dir, 'merge_runs.jsonl')
    with open(runs, 'a', encoding='utf-8') as f:
        f.write(json.dumps(state, ensure_ascii=False) + '\n')
        f.flush()
        os.fsync(f.fileno())


def merge_incremental(raw_root=None, main_path=None, state_dir=None, dry_run=False,
                      lock_wait_sec=0.0, before_replace=None):
    """合并所有已封口增量分区到主 raw；返回结果字典，失败抛 MergeError 子类。

    before_replace 仅用于测试注入并发写者（在临时文件复核后、CAS 复核前调用）。
    """
    raw_root = os.path.abspath(raw_root or DEFAULT_RAW)
    main_path = os.path.abspath(main_path or os.path.join(raw_root, 'matches.json'))
    state_dir = os.path.abspath(state_dir or rp.default_state_dir(raw_root))

    lock = rp.FileLock(rp.merge_lock_path(state_dir), wait_sec=lock_wait_sec, role='merge')
    try:
        lock.acquire()
    except rp.LockBusyError as e:
        raise MergeBusyError('MERGE_BUSY %s' % e) from e
    except rp.PartitionError as e:
        raise MergeBusyError('MERGE_LOCK_ERROR %s' % e) from e

    tmp_path = None
    try:
        chosen, baseline_order, h0 = _read_baseline(main_path)
        baseline_ids = set(baseline_order)

        counts = {
            'added': 0,
            'skipped_duplicate': 0,
            'replaced_by_official': 0,
            'skipped_lower_priority': 0,
        }
        conflicts = []
        new_ids = set()
        open_partitions = []
        sealed_summaries = []

        for part in rp.discover_partitions(raw_root):
            if part['status'] == 'open':
                open_partitions.append(part['rel'])
                continue
            if part['status'] == 'failed':
                raise MergeValidationError('PARTITION_FAILED %s %s' % (part['rel'], part.get('reason', '')))
            if part['status'] == 'corrupt':
                raise MergeValidationError('PARTITION_CORRUPT %s %s' % (part['rel'], part.get('reason', '')))
            try:
                records = rp.verify_partition(part)
            except rp.PartitionError as e:
                raise MergeValidationError('PARTITION_VERIFY_FAIL %s: %s' % (part['rel'], e)) from e
            for record in records:
                try:
                    _merge_record(chosen, new_ids, record,
                                  part['rel'], counts, conflicts)
                except MergeConflictError:
                    _write_conflicts(state_dir, conflicts)
                    raise
            sealed_summaries.append({
                'rel': part['rel'],
                'manifest_sha256': part.get('manifest_sha256'),
                'files': len(records),
            })

        # 只增不减守卫：基线 id 一个不能少；输出 id 唯一；全部记录仍合法
        missing = sorted(baseline_ids - set(chosen))
        if missing:
            raise MergeGuardError('MERGE_GUARD_FAIL baseline_missing=%d first=%s'
                                  % (len(missing), missing[:3]))
        if len(chosen) < len(baseline_order):
            raise MergeGuardError('MERGE_GUARD_FAIL count_decreased baseline=%d now=%d'
                                  % (len(baseline_order), len(chosen)))

        final_records = [chosen[cid] for cid in baseline_order]
        final_records += [chosen[cid] for cid in sorted(new_ids)]
        if len(final_records) != len(chosen):
            raise MergeValidationError('OUTPUT_COUNT_MISMATCH')
        out_ids = [rp.rec_id(x) for x in final_records]
        if len(out_ids) != len(set(out_ids)):
            raise MergeValidationError('OUTPUT_DUPLICATE_ID')

        changed = counts['added'] > 0 or counts['replaced_by_official'] > 0
        result = {
            'schema_version': SCHEMA_VERSION,
            'main_path': main_path,
            'baseline_sha256': h0,
            'baseline_matches': len(baseline_order),
            'matches': len(final_records),
            'added': counts['added'],
            'skipped_duplicate': counts['skipped_duplicate'],
            'replaced_by_official': counts['replaced_by_official'],
            'skipped_lower_priority': counts['skipped_lower_priority'],
            'baseline_missing': 0,
            'open_partitions': open_partitions,
            'partitions': sealed_summaries,
            'written': False,
            'dry_run': bool(dry_run),
        }

        if dry_run:
            result['main_sha256'] = h0
            return result

        if not changed:
            # 无新增/替换：不重写主 raw，避免无谓改写基线字节
            result['main_sha256'] = h0
            result['finished_at'] = datetime.datetime.now(CST).isoformat(timespec='seconds')
            _write_state(state_dir, {**result, 'baseline_sha256': h0})
            return result

        tmp_path, new_sha = _write_temp_and_verify(main_path, final_records)

        if before_replace is not None:
            before_replace()

        # 基线 CAS：替换前确认没有其他写者改过主 raw
        current_sha = rp.file_sha256(main_path) if os.path.exists(main_path) else None
        if current_sha != h0:
            raise MergeCasError('MERGE_CAS_FAIL expected=%s actual=%s' % (h0, current_sha))

        os.replace(tmp_path, main_path)
        tmp_path = None
        rp.fsync_dir(os.path.dirname(main_path))

        result['written'] = True
        result['main_sha256'] = new_sha
        result['finished_at'] = datetime.datetime.now(CST).isoformat(timespec='seconds')
        _write_state(state_dir, result)
        return result
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        lock.release()


def _format_result(result):
    keys = ('matches', 'baseline_matches', 'added', 'skipped_duplicate',
            'replaced_by_official', 'baseline_missing', 'written', 'main_sha256')
    return 'MERGED ' + ' '.join('%s=%s' % (k, result.get(k)) for k in keys)


def main(argv=None):
    ap = argparse.ArgumentParser(description='将已封口增量分区并入主 raw/matches.json')
    ap.add_argument('--raw-root', default=DEFAULT_RAW, help='raw 根目录（默认项目 raw/）')
    ap.add_argument('--main', default=None, help='主 raw 路径（默认 <raw-root>/matches.json）')
    ap.add_argument('--state-dir', default=None, help='state 目录（默认 <raw-root 兄弟>/state）')
    ap.add_argument('--dry-run', action='store_true', help='只校验与计算，不写主 raw/状态')
    ap.add_argument('--wait-lock', type=float, default=0.0, help='抢合并锁的等待秒数（默认 0）')
    args = ap.parse_args(argv)
    try:
        result = merge_incremental(
            raw_root=args.raw_root, main_path=args.main, state_dir=args.state_dir,
            dry_run=args.dry_run, lock_wait_sec=args.wait_lock,
        )
    except MergeError as e:
        print('MERGE_FAIL code=%d %s' % (e.exit_code, e), file=sys.stderr, flush=True)
        return e.exit_code
    except Exception as e:
        print('MERGE_ERROR %s: %s' % (type(e).__name__, e), file=sys.stderr, flush=True)
        return 1
    print(_format_result(result), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
