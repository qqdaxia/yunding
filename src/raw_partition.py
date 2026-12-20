# -*- coding: utf-8 -*-
"""增量分区写入原语：严格校验、不可变发布、封口 manifest 与锁工具。

边界：
  - 只写 raw/incremental/dt=YYYY-MM-DD/hour=HH/，不触碰 raw/matches/、raw/matches.json；
  - 单局文件先写同目录临时文件并 fsync，再以不覆盖方式原子发布，写后只读；
  - 未封口（无 _SUCCESS）或 _FAILED 的分区由合并层 fail-closed 处理；
  - 锁优先 flock（已在本项目共享盘实测跨进程互斥有效）；flock 不可用时直接报错，
    不静默降级（后续若需要可在此处接目录租约）。
"""
import datetime
import errno
import fcntl
import hashlib
import json
import os
import random
import re
import time
import uuid

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CST = datetime.timezone(datetime.timedelta(hours=8))
SCHEMA_VERSION = 1

_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_HOUR_RE = re.compile(r'^\d{2}$')


class PartitionError(Exception):
    """分区层基类异常。"""


class PartitionValidationError(PartitionError):
    """对局记录或分区参数校验不通过。"""


class PartitionConflictError(PartitionError):
    """同一 canonical match_id 出现不同内容，禁止覆盖。"""


class PartitionCorruptError(PartitionError):
    """已封口分区/manifest/文件摘要不一致或不可解析。"""


class LockBusyError(PartitionError):
    """锁被占用或等待超时。"""


def canon(mid):
    """规范化 match_id：去掉 KR_ 前缀，与 expand/store 口径一致。"""
    s = str(mid or '').strip()
    return s[3:] if s.startswith('KR_') else s


def rec_id(record):
    meta = record.get('metadata') or {}
    return canon(meta.get('match_id') or (record.get('info') or {}).get('matchId'))


def is_official(record):
    meta = record.get('metadata') or {}
    mid = str(meta.get('match_id') or '')
    src = str(meta.get('source') or '')
    return mid.startswith('KR_') and 'dakgg' not in src


def validate_match(record):
    """硬校验单局记录；通过返回空串，否则返回原因码。"""
    if not isinstance(record, dict):
        return 'not_object'
    meta = record.get('metadata')
    info = record.get('info')
    if not isinstance(meta, dict):
        return 'metadata_missing'
    if not isinstance(info, dict):
        return 'info_missing'
    cid = rec_id(record)
    if not cid:
        return 'match_id_missing'
    if not _ID_RE.match(cid):
        return 'match_id_bad'
    if info.get('queue_id') != 1100:
        return 'queue_not_1100'
    if info.get('tft_set_number') != 19:
        return 'set_not_19'
    participants = info.get('participants')
    if not isinstance(participants, list) or len(participants) != 8:
        return 'players_not_8'
    placements = []
    for p in participants:
        if not isinstance(p, dict):
            return 'participant_bad'
        placements.append(p.get('placement'))
    if sorted(placements) != list(range(1, 9)):
        return 'placement_not_closed'
    gd = info.get('game_datetime')
    if isinstance(gd, bool) or not isinstance(gd, (int, float)) or gd <= 0:
        return 'game_datetime_bad'
    return ''


def record_digest(record):
    """记录内容的确定性摘要：用于同 id 幂等/冲突判断，不依赖文件名与空白。"""
    blob = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fsync_dir(path):
    """尽力 fsync 目录项；个别文件系统不支持时忽略 EINVAL/EBADF。"""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS):
            raise
    finally:
        os.close(fd)


def validate_partition_key(dt, hour):
    if not isinstance(dt, str) or not _DATE_RE.match(dt):
        raise PartitionValidationError('dt 需为 YYYY-MM-DD，收到: %r' % (dt,))
    try:
        datetime.date.fromisoformat(dt)
    except ValueError as e:
        raise PartitionValidationError('无效日期: %s' % dt) from e
    h = str(hour)
    if not _HOUR_RE.match(h) or not 0 <= int(h) <= 23:
        raise PartitionValidationError('hour 需为 00-23，收到: %r' % (hour,))
    return dt, h


def partition_now(now=None):
    """按 CST 返回 (dt, HH)；默认当前时刻。"""
    t = now or datetime.datetime.now(CST)
    if t.tzinfo is None:
        t = t.replace(tzinfo=CST)
    else:
        t = t.astimezone(CST)
    return t.strftime('%Y-%m-%d'), t.strftime('%H')


def partition_dir(raw_root, dt, hour):
    dt, hour = validate_partition_key(dt, hour)
    return os.path.join(os.path.abspath(raw_root), 'incremental', 'dt=' + dt, 'hour=' + hour)


def default_state_dir(raw_root):
    """默认 state 目录：raw_root 的兄弟目录 state（默认项目根下即 ROOT/state）。"""
    return os.path.join(os.path.dirname(os.path.abspath(raw_root)), 'state')


def lock_dir(state_dir):
    return os.path.join(os.path.abspath(state_dir), 'locks')


def merge_lock_path(state_dir):
    return os.path.join(lock_dir(state_dir), 'merge.lock')


def partition_lock_path(raw_root, dt, hour, state_dir=None):
    dt, hour = validate_partition_key(dt, hour)
    state_dir = state_dir or default_state_dir(raw_root)
    return os.path.join(lock_dir(state_dir), 'partition.%s.%s.lock' % (dt, hour))


class FileLock:
    """flock 独占锁；锁文件不删除，进程退出由内核自动释放。"""

    def __init__(self, path, wait_sec=0, role='merge', poll_base=5.0, poll_max=60.0):
        self.path = os.path.abspath(path)
        self.wait_sec = max(0.0, float(wait_sec))
        self.role = role
        self.poll_base = poll_base
        self.poll_max = poll_max
        self.token = uuid.uuid4().hex
        self.fd = None
        self.owner = {}

    def _write_owner(self):
        meta = {
            'lock': os.path.basename(self.path),
            'role': self.role,
            'pid': os.getpid(),
            'host': os.uname().nodename if hasattr(os, 'uname') else '',
            'token': self.token,
            'acquired_at': datetime.datetime.now(CST).isoformat(timespec='seconds'),
        }
        payload = json.dumps(meta, ensure_ascii=False).encode('utf-8')
        os.lseek(self.fd, 0, os.SEEK_SET)
        os.ftruncate(self.fd, 0)
        os.write(self.fd, payload)
        os.fsync(self.fd)
        self.owner = meta

    def acquire(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        self.fd = fd
        deadline = time.monotonic() + self.wait_sec
        attempt = 0
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._write_owner()
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    self._close()
                    raise LockBusyError('LOCK_BUSY %s' % self.path)
                delay = min(self.poll_max, self.poll_base * (2 ** attempt))
                delay *= random.uniform(0.8, 1.2)
                time.sleep(min(max(0.0, deadline - time.monotonic()), delay))
                attempt += 1
            except OSError as e:
                self._close()
                if e.errno in (errno.ENOLCK, errno.ENOSYS, errno.EOPNOTSUPP):
                    raise PartitionError('FLOCK_UNSUPPORTED %s errno=%s' % (self.path, e.errno)) from e
                raise

    def _close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def release(self):
        if self.fd is None:
            return
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            self._close()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


def partition_lock(raw_root, dt, hour, state_dir=None, wait_sec=0):
    """按分区获取写锁（state/locks/partition.<dt>.<HH>.lock）。"""
    return FileLock(partition_lock_path(raw_root, dt, hour, state_dir), wait_sec=wait_sec, role='partition')


def _atomic_temp_path(path):
    parent = os.path.dirname(os.path.abspath(path))
    return os.path.join(parent, '.tmp.%s.%d.%s' %
                        (os.path.basename(path), os.getpid(), uuid.uuid4().hex[:8]))


def atomic_write_bytes(path, data, mode=0o644):
    """原子替换控制文件：临时文件 fsync → os.replace → fsync 目录。"""
    path = os.path.abspath(path)
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    tmp = _atomic_temp_path(path)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        fsync_dir(parent)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path, obj, indent=None):
    data = json.dumps(obj, ensure_ascii=False, indent=indent).encode('utf-8')
    atomic_write_bytes(path, data)


def _match_filename(cid):
    if not cid or not _ID_RE.match(cid):
        raise PartitionValidationError('match_id 不可用为文件名: %r' % (cid,))
    return cid + '.json'


def _read_existing_match(path):
    try:
        with open(path, 'rb') as f:
            data = f.read()
        record = json.loads(data.decode('utf-8'))
    except Exception as e:
        raise PartitionConflictError('既有文件不可解析，拒绝覆盖: %s (%s)' % (path, e)) from e
    return record


def write_match(raw_root, dt, hour, record):
    """校验并不可变发布单局到分区；同 id 同内容幂等跳过，异内容报冲突。

    返回: {'status': 'written'|'skipped_existing', 'match_id', 'digest', 'path', 'bytes'}
    """
    dt, hour = validate_partition_key(dt, hour)
    why = validate_match(record)
    if why:
        raise PartitionValidationError('记录校验失败: %s' % why)
    cid = rec_id(record)
    name = _match_filename(cid)
    digest = record_digest(record)
    pdir = partition_dir(raw_root, dt, hour)
    os.makedirs(pdir, exist_ok=True)
    final = os.path.join(pdir, name)

    def _existing_result():
        prev = _read_existing_match(final)
        prev_id = rec_id(prev)
        if prev_id != cid or record_digest(prev) != digest:
            raise PartitionConflictError('PARTITION_CONFLICT id=%s path=%s' % (cid, final))
        return {'status': 'skipped_existing', 'match_id': cid, 'digest': digest,
                'path': final, 'bytes': os.path.getsize(final)}

    if os.path.exists(final):
        return _existing_result()

    payload = json.dumps(record, ensure_ascii=False).encode('utf-8')
    tmp = _atomic_temp_path(final)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    published = False
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o444)  # 发布前冻结写权限
        try:
            os.link(tmp, final)  # 不覆盖的原子发布
            published = True
        except FileExistsError:
            return _existing_result()
        fsync_dir(pdir)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        except OSError:
            if not published:
                raise
    return {'status': 'written', 'match_id': cid, 'digest': digest,
            'path': final, 'bytes': len(payload)}


def list_partition_match_files(pdir):
    if not os.path.isdir(pdir):
        return []
    out = []
    for name in sorted(os.listdir(pdir)):
        if name.startswith(('_', '.')) or not name.endswith('.json'):
            continue
        if os.path.isfile(os.path.join(pdir, name)):
            out.append(name)
    return out


def mark_failed(raw_root, dt, hour, reason):
    """写 _FAILED 控制文件（不删除已发布文件，供隔离与排查）。"""
    pdir = partition_dir(raw_root, dt, hour)
    os.makedirs(pdir, exist_ok=True)
    doc = {
        'schema_version': SCHEMA_VERSION,
        'reason': str(reason),
        'failed_at': datetime.datetime.now(CST).isoformat(timespec='seconds'),
    }
    atomic_write_json(os.path.join(pdir, '_FAILED'), doc, indent=1)
    return doc


def seal_partition(raw_root, dt, hour, status='sealed', rejected=None,
                   skipped_existing=0, conflicts=0, run_id=None, started_at=None):
    """扫描分区内已发布的完整对局文件，校验后原子写 _manifest.json 与 _SUCCESS。"""
    dt, hour = validate_partition_key(dt, hour)
    pdir = partition_dir(raw_root, dt, hour)
    os.makedirs(pdir, exist_ok=True)
    files = []
    seen_ids = set()
    try:
        for name in list_partition_match_files(pdir):
            path = os.path.join(pdir, name)
            with open(path, 'rb') as f:
                raw = f.read()
            try:
                record = json.loads(raw.decode('utf-8'))
            except Exception as e:
                raise PartitionValidationError('文件不可解析: %s (%s)' % (name, e)) from e
            why = validate_match(record)
            if why:
                raise PartitionValidationError('记录校验失败: %s (%s)' % (name, why))
            cid = rec_id(record)
            if cid in seen_ids:
                raise PartitionValidationError('分区内 canonical match_id 重复: %s' % cid)
            seen_ids.add(cid)
            files.append({
                'name': name,
                'canonical_match_id': cid,
                'bytes': len(raw),
                'sha256': hashlib.sha256(raw).hexdigest(),
            })
    except PartitionValidationError as e:
        mark_failed(raw_root, dt, hour, str(e))
        raise

    now = datetime.datetime.now(CST).isoformat(timespec='seconds')
    manifest = {
        'schema_version': SCHEMA_VERSION,
        'partition': {'dt': dt, 'hour': hour, 'tz': 'Asia/Shanghai'},
        'run_id': run_id or uuid.uuid4().hex,
        'started_at': started_at or now,
        'finished_at': now,
        'files': files,
        'counts': {
            'files': len(files),
            'written': len(files),
            'skipped_existing': int(skipped_existing),
            'rejected': rejected or {},
            'conflicts': int(conflicts),
        },
        'status': status,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=1).encode('utf-8')
    manifest_path = os.path.join(pdir, '_manifest.json')
    atomic_write_bytes(manifest_path, manifest_bytes)
    success = {
        'schema_version': SCHEMA_VERSION,
        'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
        'sealed_at': now,
    }
    atomic_write_json(os.path.join(pdir, '_SUCCESS'), success, indent=1)
    failed = os.path.join(pdir, '_FAILED')
    if os.path.exists(failed):
        try:
            os.unlink(failed)
            fsync_dir(pdir)
        except OSError:
            pass
    return manifest


def _load_sealed(pdir, dt, hour):
    success_path = os.path.join(pdir, '_SUCCESS')
    manifest_path = os.path.join(pdir, '_manifest.json')
    if not os.path.exists(manifest_path):
        raise PartitionCorruptError('_SUCCESS 存在但缺少 _manifest.json')
    try:
        with open(success_path, 'rb') as f:
            success = json.loads(f.read().decode('utf-8'))
        with open(manifest_path, 'rb') as f:
            manifest_bytes = f.read()
        manifest = json.loads(manifest_bytes.decode('utf-8'))
    except Exception as e:
        raise PartitionCorruptError('控制文件不可解析: %s' % e) from e
    if not isinstance(success, dict) or not success.get('manifest_sha256'):
        raise PartitionCorruptError('_SUCCESS 缺少 manifest_sha256')
    actual = hashlib.sha256(manifest_bytes).hexdigest()
    if success['manifest_sha256'] != actual:
        raise PartitionCorruptError('_SUCCESS 与 _manifest.json 摘要不一致')
    if not isinstance(manifest, dict) or manifest.get('schema_version') != SCHEMA_VERSION:
        raise PartitionCorruptError('manifest schema_version 不兼容')
    part = manifest.get('partition') or {}
    if part.get('dt') != dt or part.get('hour') != hour:
        raise PartitionCorruptError('manifest 分区键与目录不一致')
    if not isinstance(manifest.get('files'), list):
        raise PartitionCorruptError('manifest files 字段非法')
    return manifest, actual


def discover_partitions(raw_root):
    """枚举所有 dt=/hour= 分区目录，返回按 (dt,hour) 排序的状态列表。

    status: sealed / open / failed / corrupt。
    """
    incr = os.path.join(os.path.abspath(raw_root), 'incremental')
    if not os.path.isdir(incr):
        return []
    out = []
    for dt_name in sorted(os.listdir(incr)):
        if not dt_name.startswith('dt='):
            continue
        dt = dt_name[3:]
        if not _DATE_RE.match(dt):
            continue
        try:
            datetime.date.fromisoformat(dt)
        except ValueError:
            continue
        dt_dir = os.path.join(incr, dt_name)
        if not os.path.isdir(dt_dir):
            continue
        for hour_name in sorted(os.listdir(dt_dir)):
            if not hour_name.startswith('hour='):
                continue
            hour = hour_name[5:]
            if not _HOUR_RE.match(hour) or not 0 <= int(hour) <= 23:
                continue
            pdir = os.path.join(dt_dir, hour_name)
            if not os.path.isdir(pdir):
                continue
            rel = os.path.relpath(pdir, raw_root)
            failed_path = os.path.join(pdir, '_FAILED')
            if os.path.exists(failed_path):
                reason = ''
                try:
                    with open(failed_path, 'rb') as f:
                        reason = f.read().decode('utf-8', 'replace')[:500]
                except Exception as e:
                    reason = 'unreadable:%s' % e
                out.append({'rel': rel, 'path': pdir, 'dt': dt, 'hour': hour,
                            'status': 'failed', 'reason': reason})
                continue
            if not os.path.exists(os.path.join(pdir, '_SUCCESS')):
                out.append({'rel': rel, 'path': pdir, 'dt': dt, 'hour': hour,
                            'status': 'open', 'reason': 'no _SUCCESS'})
                continue
            try:
                manifest, manifest_sha = _load_sealed(pdir, dt, hour)
                out.append({'rel': rel, 'path': pdir, 'dt': dt, 'hour': hour,
                            'status': 'sealed', 'manifest': manifest,
                            'manifest_sha256': manifest_sha})
            except PartitionCorruptError as e:
                out.append({'rel': rel, 'path': pdir, 'dt': dt, 'hour': hour,
                            'status': 'corrupt', 'reason': str(e)})
    return out


def verify_partition(partition):
    """校验已封口分区：manifest 列出的每个文件存在、大小/摘要一致、记录合法且 id 一致。"""
    if partition.get('status') != 'sealed':
        raise PartitionCorruptError('分区未封口或状态非法: %s' % partition.get('rel'))
    pdir = partition['path']
    manifest = partition['manifest']
    entries = manifest.get('files') or []
    names = set()
    ids = set()
    records = []
    for ent in entries:
        if not isinstance(ent, dict):
            raise PartitionCorruptError('manifest files 条目非法')
        name = ent.get('name') or ''
        if not name or os.path.basename(name) != name or name.startswith(('_', '.')):
            raise PartitionCorruptError('manifest 文件名非法: %r' % (name,))
        if name in names:
            raise PartitionCorruptError('manifest 文件名重复: %s' % name)
        names.add(name)
        path = os.path.join(pdir, name)
        if not os.path.isfile(path):
            raise PartitionCorruptError('manifest 列出的文件缺失: %s' % name)
        try:
            with open(path, 'rb') as f:
                raw = f.read()
        except OSError as e:
            raise PartitionCorruptError('文件不可读: %s (%s)' % (name, e)) from e
        if len(raw) != ent.get('bytes') or hashlib.sha256(raw).hexdigest() != ent.get('sha256'):
            raise PartitionCorruptError('文件大小或 sha256 与 manifest 不一致: %s' % name)
        try:
            record = json.loads(raw.decode('utf-8'))
        except Exception as e:
            raise PartitionCorruptError('文件不可解析: %s (%s)' % (name, e)) from e
        why = validate_match(record)
        if why:
            raise PartitionCorruptError('记录校验失败: %s (%s)' % (name, why))
        cid = rec_id(record)
        if cid != ent.get('canonical_match_id'):
            raise PartitionCorruptError('记录 id 与 manifest 不一致: %s' % name)
        if name != cid + '.json':
            raise PartitionCorruptError('文件名不是 canonical id: %s' % name)
        if cid in ids:
            raise PartitionCorruptError('manifest 内 canonical id 重复: %s' % cid)
        ids.add(cid)
        records.append(record)
    if manifest.get('counts', {}).get('files') is not None:
        if int(manifest['counts']['files']) != len(entries):
            raise PartitionCorruptError('manifest counts.files 与 files 数量不一致')
    return records
