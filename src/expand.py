"""增量扩样本：按 match_id 落盘，可断点续跑；完成后合并 raw/matches.json。

两条硬约束（2026-12-20 修复）：
1. 合并是显式并集：raw/matches/ + raw/matches_riot/，按规范化 match id 去重，官方记录优先。
   合并带「只增不减」守卫：既有语料一局不丢、回填对局全部在场，否则中止不落盘。
2. by-puuid 缓存按运行标签隔离到 raw/by_puuid/<YYYYMMDD>/，旧缓存只读不覆盖。
   因此同一标签目录第二次运行新增为 0 属预期；换日期（或换 BY_PUUID_DIR）才会取到新 id。

分区模式（--from-partitions / FROM_PARTITIONS=1，2026-12-20 第二阶段）：
  消费已封口分区 + 主 raw 判重，新对局不可变写入当前小时分区并封口，跳过旧 merge；
  旧 legacy 路径默认不变。
"""
import argparse
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raw_partition as rp  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json')))
RAW = os.path.join(ROOT, 'raw')
DONE = os.path.join(RAW, 'matches')
RIOT = os.path.join(RAW, 'matches_riot')
KEY = os.environ.get('RGAPI_KEY', '')
UA = CFG['user_agent']
PLACE, REG = CFG['platform'], CFG['regional']
TAKE = json.loads(os.environ.get('TAKE_JSON', '{"challenger":60,"grandmaster":120,"master":400}'))
START = os.environ.get('START_TIME', '')
TARGET = int(os.environ.get('TARGET_MATCHES', '4000'))
MAX_NEW = int(os.environ.get('MAX_NEW_MATCHES', '0') or 0)
SLEEP = CFG['request_interval_sec']
REFRESH = os.environ.get('REFRESH_BY_PUUID', '0') == '1'
ONLY_CACHED = os.environ.get('ONLY_CACHED', '0') == '1'
ALLOW_SHRINK = os.environ.get('MERGE_ALLOW_SHRINK', '0') == '1'
FROM_PARTITIONS = os.environ.get('FROM_PARTITIONS', '0') == '1'
PARTITION_DT = os.environ.get('PARTITION_DT', '')
PARTITION_HOUR = os.environ.get('PARTITION_HOUR', '')
CST = datetime.timezone(datetime.timedelta(hours=8))
REQ = {'n': 0}


def canon(mid):
    """规范化 match id：去掉 KR_ 前缀。接口的 KR_<gameId> 与库里历史形态对齐到同一键。"""
    s = str(mid or '').strip()
    return s[3:] if s.startswith('KR_') else s


def rec_id(m):
    meta = m.get('metadata') or {}
    return canon(meta.get('match_id') or (m.get('info') or {}).get('matchId'))


def is_official(m):
    meta = m.get('metadata') or {}
    return str(meta.get('match_id') or '').startswith('KR_') and 'dakgg' not in str(meta.get('source') or '')


def _ok(d):
    i = d.get('info') or {}
    return i.get('queue_id') == 1100 and i.get('tft_set_number') == 19 and len(i.get('participants') or []) == 8


def corpus_ids(path):
    """既有语料（合并输出）的规范化 id 集合；文件不存在时为空集。"""
    if not path or not os.path.exists(path):
        return set()
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return set()
    return {rec_id(m) for m in data} - {''}


def dir_ids(path):
    """目录内所有对局文件的规范化 id 集合（不解析 info，仅取 id）。"""
    out = set()
    if not path or not os.path.isdir(path):
        return out
    for f in sorted(os.listdir(path)):
        if not f.endswith('.json'):
            continue
        try:
            with open(os.path.join(path, f), encoding='utf-8') as fh:
                m = json.load(fh)
        except Exception:
            continue
        rid = rec_id(m) or canon(f[:-5])
        if rid:
            out.add(rid)
    return out


def partition_records(raw_root=None):
    """第三只读源：raw/incremental 下已封口分区（与 merge_incremental 同口径）。

    open 分区跳过（未封口，不在基线里）；failed/corrupt 或校验失败直接 fail-closed。
    """
    root = raw_root or RAW
    records, sealed = [], 0
    for part in rp.discover_partitions(root):
        if part['status'] == 'open':
            continue
        if part['status'] == 'failed':
            raise SystemExit('MERGE_PARTITION_FAILED %s %s' % (part['rel'], part.get('reason', '')))
        if part['status'] == 'corrupt':
            raise SystemExit('MERGE_PARTITION_CORRUPT %s %s' % (part['rel'], part.get('reason', '')))
        try:
            recs = rp.verify_partition(part)
        except rp.PartitionError as e:
            raise SystemExit('MERGE_PARTITION_VERIFY_FAIL %s: %s' % (part['rel'], e))
        records.extend(recs)
        sealed += 1
    return records, sealed


def merge(matches_dir=None, riot_dir=None, out_path=None, allow_shrink=None):
    """三源显式并集（raw/matches、raw/matches_riot、已封口 incremental 分区），
    规范化 id 去重，官方优先；落盘前做只增不减守卫。"""
    matches_dir = matches_dir or DONE
    riot_dir = riot_dir or RIOT
    out_path = out_path or os.path.join(RAW, 'matches.json')
    allow_shrink = ALLOW_SHRINK if allow_shrink is None else allow_shrink

    chosen, dropped = {}, 0
    for base in (matches_dir, riot_dir):
        if not os.path.isdir(base):
            continue
        for f in sorted(os.listdir(base)):
            if not f.endswith('.json'):
                continue
            try:
                with open(os.path.join(base, f), encoding='utf-8') as fh:
                    d = json.load(fh)
            except Exception:
                continue
            if not _ok(d):
                dropped += 1
                continue
            rid = rec_id(d) or canon(f[:-5])
            if not rid:
                continue
            prev = chosen.get(rid)
            if prev is None or (is_official(d) and not is_official(prev)):
                chosen[rid] = d

    # 第三只读源：已封口增量分区（主 raw 里相当一部分对局只在这里，不能当丢失）
    incr_root = os.path.dirname(os.path.abspath(out_path))
    part_recs, sealed = partition_records(incr_root)
    for d in part_recs:
        rid = rec_id(d)
        if not rid:
            continue
        prev = chosen.get(rid)
        if prev is None or (is_official(d) and not is_official(prev)):
            chosen[rid] = d

    baseline = corpus_ids(out_path)
    backfill = dir_ids(riot_dir)
    missing = sorted(baseline - set(chosen))
    backfill_missing = sorted(backfill - set(chosen))
    if (missing or backfill_missing) and not allow_shrink:
        raise SystemExit('MERGE_GUARD_FAIL baseline_missing=%d backfill_missing=%d first=%s'
                         '（检查 raw/matches、raw/matches_riot 与 raw/incremental 已封口分区是否都被纳入）'
                         % (len(missing), len(backfill_missing), (missing or backfill_missing)[:3]))

    tmp = out_path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(list(chosen.values()), f)
    os.replace(tmp, out_path)  # 原子替换，管线不会读到半截文件
    print('MERGED total=%d dropped=%d baseline=%d missing=%d backfill=%d/%d partitions=%d'
          % (len(chosen), dropped, len(baseline), len(missing), len(backfill) - len(backfill_missing), len(backfill), sealed),
          flush=True)
    return len(chosen), dropped, len(missing)


def _merge_with_lock():
    """旧 legacy merge 写主 raw 前统一取合并租约；抢不到直接拒绝（退出码 3）。"""
    try:
        with rp.FileLock(rp.merge_lock_path(os.path.join(ROOT, 'state')), wait_sec=0, role='expand-legacy'):
            return merge()
    except rp.LockBusyError as e:
        print('MERGE_LOCK_BUSY %s' % e, flush=True)
        raise SystemExit(3)


def get(url, path, force=False, save=True):
    if path and os.path.exists(path) and not force:
        return json.load(open(path))
    REQ['n'] += 1
    req = urllib.request.Request(url, headers={'X-Riot-Token': KEY, 'User-Agent': UA})
    for _ in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(15); continue
            if e.code == 404:
                return None
            raise SystemExit(f'{e.code} {url}')
        except Exception as e:
            # SSL EOF / 连接重置：退避后重试，不整批放弃
            print('NET_RETRY', type(e).__name__, str(e)[:60], flush=True)
            time.sleep(3); continue
    else:
        raise SystemExit('retry exhausted ' + url)
    if save and path:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp.%d' % os.getpid()
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    time.sleep(SLEEP)
    return d


def run_tag():
    return os.environ.get('RUN_TAG') or datetime.datetime.now(CST).strftime('%Y%m%d')


def cache_root(raw=None, tag=None):
    """by-puuid 缓存目录：raw/by_puuid/<标签>/。标签默认当天（CST），可显式覆盖。

    旧目录（含历史上的 raw/by_puuid/*.json、raw/by_puuid_done/）不读不写不改，
    只读兼容由 ONLY_CACHED + BY_PUUID_DIR 显式指定完成。
    """
    if os.environ.get('BY_PUUID_DIR'):
        return os.environ['BY_PUUID_DIR']
    return os.path.join(raw or RAW, 'by_puuid', tag or run_tag())


def by_puuid_url(puuid, start=''):
    return (f'https://{REG}.api.riotgames.com/tft/match/v1/matches/by-puuid/{puuid}/ids'
            f'?count=20&queue=1100' + (f'&startTime={start}' if start else ''))


def collect_ids(puuids, cache_dir, start='', have=None, fetch=None, only_cached=False):
    """按缓存目录取 id 列表；缓存命中即复用，不回源、不覆盖旧目录。"""
    fetch = fetch or (lambda url, path: get(url, path))
    have = {canon(x) for x in (have or ())}
    ids = []
    for i, p in enumerate(dict.fromkeys(puuids), 1):
        path = os.path.join(cache_dir, p + '.json')
        if os.path.exists(path):                      # 本标签目录已取过：只读复用，不回源
            try:
                with open(path, encoding='utf-8') as f:
                    d = json.load(f)
            except Exception:
                d = fetch(by_puuid_url(p, start), path)
        elif only_cached:
            continue
        else:
            d = fetch(by_puuid_url(p, start), path)
        if d:
            ids += d
        if i % 50 == 0:
            print('ids for', i, 'players, unique', len(set(ids)), flush=True)
    return [m for m in dict.fromkeys(ids) if canon(m) not in have]


def known_ids_partitions():
    """分区模式判重集合：主 raw 既有 id + 所有已封口分区 manifest id。"""
    ids = corpus_ids(os.path.join(RAW, 'matches.json'))
    for part in rp.discover_partitions(RAW):
        if part.get('status') == 'sealed':
            for ent in (part.get('manifest') or {}).get('files') or []:
                cid = canon(ent.get('canonical_match_id'))
                if cid:
                    ids.add(cid)
        elif part.get('status') in ('failed', 'corrupt'):
            print('PARTITION_WARN', part.get('rel'), part.get('status'), part.get('reason', ''), flush=True)
    return ids


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description='增量采集（legacy 默认 / 分区模式）')
    ap.add_argument('--from-partitions', action='store_true',
                    help='分区模式：消费已封口分区判重，写入当前小时分区并封口，跳过旧 merge')
    ap.add_argument('--partition-dt', default=None, help='分区日期 YYYY-MM-DD（默认当前 CST）')
    ap.add_argument('--partition-hour', default=None, help='分区小时 HH（默认当前 CST）')
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    partition_mode = bool(args.from_partitions or FROM_PARTITIONS)
    part_dt = args.partition_dt or PARTITION_DT
    part_hour = args.partition_hour or PARTITION_HOUR
    started_at = None
    if partition_mode:
        if not part_dt or not part_hour:
            now_dt, now_hour = rp.partition_now()
            part_dt = part_dt or now_dt
            part_hour = part_hour or now_hour
        try:
            part_dt, part_hour = rp.validate_partition_key(part_dt, part_hour)
        except rp.PartitionValidationError as e:
            print('PARTITION_KEY_INVALID', e, flush=True)
            return 1
        if not os.environ.get('RUN_TAG'):
            os.environ['RUN_TAG'] = part_dt.replace('-', '') + '-' + part_hour
        started_at = datetime.datetime.now(CST).isoformat(timespec='seconds')
        print('PARTITION_TARGET raw/incremental/dt=%s/hour=%s' % (part_dt, part_hour), flush=True)

    if not KEY:
        print('RGAPI_KEY 未设置，退化为只读缓存模式', flush=True)
    if not partition_mode:
        os.makedirs(DONE, exist_ok=True)
    puuids = []
    for tier, take in TAKE.items():
        p = os.path.join(RAW, f'league_{tier}.json')
        url = f'https://{PLACE}.api.riotgames.com/tft/league/v1/{tier}?queue=RANKED_TFT'
        d = get(url, p, save=not partition_mode)
        ent = sorted((d or {}).get('entries', []), key=lambda e: -e.get('leaguePoints', 0))
        puuids += [e['puuid'] for e in ent[:take]]
    SNOW = int(os.environ.get('SNOWBALL_PLAYERS', '0') or 0)
    if SNOW:
        ms_path = os.path.join(RAW, 'matches.json')
        if os.path.exists(ms_path):
            seen, extra = set(puuids), []
            for m in json.load(open(ms_path)):
                for pt in (m.get('info') or {}).get('participants') or []:
                    u = pt.get('puuid')
                    if u and u not in seen:
                        seen.add(u); extra.append(u)
                        if len(extra) >= SNOW:
                            break
                if len(extra) >= SNOW:
                    break
            puuids += extra
            print('snowball', len(extra), flush=True)
    print('players', len(dict.fromkeys(puuids)), flush=True)

    if partition_mode:
        have = known_ids_partitions()
    else:
        have = {canon(f[:-5]) for f in os.listdir(DONE) if f.endswith('.json')}
    cdir = cache_root()
    os.makedirs(cdir, exist_ok=True)
    print('cache_dir', os.path.relpath(cdir, ROOT), flush=True)
    uniq = collect_ids(puuids, cdir, START, have, only_cached=ONLY_CACHED)
    print('have', len(have), 'new', len(uniq), 'cap', (MAX_NEW if partition_mode and MAX_NEW else TARGET), flush=True)

    n = 0
    written = skipped = 0
    rejected = {}
    conflict = False
    error_note = ''
    merged = dropped = missing = None
    rc = 0
    limit_new = MAX_NEW if MAX_NEW > 0 else TARGET
    try:
        for mid in uniq:
            if partition_mode:
                if limit_new and n >= limit_new:
                    break
            elif len(have) + n >= TARGET:
                break
            if partition_mode:
                d = get(f'https://{REG}.api.riotgames.com/tft/match/v1/matches/{mid}', None, save=False)
                if not d:
                    continue
                try:
                    res = rp.write_match(RAW, part_dt, part_hour, d)
                except rp.PartitionValidationError as e:
                    why = str(e)
                    rejected[why] = rejected.get(why, 0) + 1
                    print('PARTITION_REJECT', mid, why, flush=True)
                    continue
                except rp.PartitionConflictError as e:
                    conflict = True
                    error_note = str(e)
                    print('PARTITION_CONFLICT', e, flush=True)
                    break
                if res['status'] == 'written':
                    n += 1
                    written += 1
                else:
                    skipped += 1
            else:
                if get(f'https://{REG}.api.riotgames.com/tft/match/v1/matches/{mid}',
                       os.path.join(DONE, mid + '.json')):
                    n += 1
            if n and n % 100 == 0:
                print('fetched', n, 'total', len(have) + n, flush=True)
            if (not partition_mode) and n and n % 400 == 0:
                _merge_with_lock()
    except Exception as e:
        print('FETCH_ABORT', type(e).__name__, str(e)[:80], flush=True)
        if partition_mode:
            error_note = '%s: %s' % (type(e).__name__, str(e)[:80])
    finally:
        if partition_mode:
            if conflict or error_note:
                rc = 4 if conflict else 1
                try:
                    rp.mark_failed(RAW, part_dt, part_hour, error_note or 'partition_conflict')
                except Exception as e:
                    print('MARK_FAILED_ERR', type(e).__name__, str(e)[:60], flush=True)
            else:
                try:
                    man = rp.seal_partition(RAW, part_dt, part_hour, status='sealed',
                                            rejected=rejected, skipped_existing=skipped,
                                            started_at=started_at)
                    c = man.get('counts') or {}
                    print('PARTITION_SEALED files=%s written=%s skipped=%s rejected=%s'
                          % (c.get('files', 0), c.get('written', 0), c.get('skipped_existing', 0),
                             sum((rejected or {}).values())), flush=True)
                    rc = 0
                except Exception as e:
                    rc = 1
                    error_note = '%s: %s' % (type(e).__name__, str(e)[:80])
                    print('PARTITION_SEAL_FAIL', error_note, flush=True)
                    try:
                        rp.mark_failed(RAW, part_dt, part_hour, error_note)
                    except Exception:
                        pass
        else:
            merged, dropped, missing = _merge_with_lock()
        try:
            rec = {'run_start': START, 'players': len(set(puuids)), 'candidates': len(uniq),
                   'fetched': n, 'requests': REQ['n'], 'target': TARGET, 'snowball': SNOW,
                   'refresh': REFRESH, 'cache_dir': os.path.relpath(cdir, ROOT),
                   'run_tag': run_tag(),
                   'finished_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds')}
            if partition_mode:
                rec.update({'mode': 'partition', 'partition_dt': part_dt, 'partition_hour': part_hour,
                            'written': written, 'skipped_existing': skipped,
                            'rejected': rejected, 'conflict': conflict,
                            'sealed': rc == 0, 'error': error_note})
            else:
                rec.update({'merged': merged, 'dropped': dropped, 'missing': missing})
            with open(os.path.join(ROOT, 'state', 'collect_runs.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            print('RUN_LOG', json.dumps(rec, ensure_ascii=False), flush=True)
        except Exception as e:
            print('RUN_LOG_ERR', type(e).__name__, str(e)[:60], flush=True)
    return rc if partition_mode else 0


if __name__ == '__main__':
    sys.exit(main())
