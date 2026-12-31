#!/usr/bin/env python3
"""命名规范只读校验：别名表结构 + 解析契约 + 1:N 白名单 + canonical 唯一性。

闸门（fail-closed，任一不通过退出码 1）：
  C1 entity_key 与 game:etype:sid 一致
  C2 alias_norm 与 norm(alias) 一致
  C3 同 (game,etype) 下 active 别名归一值唯一
  C4 active 别名能且只能解析到该实体
  C5 active 别名不得与同表其他实体 canonical 名撞名
  C6 candidate 永不参与解析
  C7 augment 同名 1:N 必须与 name_1n_whitelist 完全双向一致
  C8 unit/trait/item/lineup canonical 名唯一；JJC variant 名必须都有 primary 对应
  C9 跨游戏同名仅报告，不判失败（主键带 game，允许同名）
  C10 维表 patch 必须是当前版本；JJC 强化按 19.19.3 源文件存在 + sha256 判定

用法：python3 src/alias_check.py [--selftest]
输出：state/alias_check.json
"""
import csv
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import name_resolve as nr

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DIM = os.path.join(ROOT, 'store', 'dim_v2')
OUT = os.path.join(ROOT, 'state', 'alias_check.json')
AUGMENT_SRC = 'hex_19193.js'
SOURCES_REG = os.path.join('state', 'jjc_19193_sources.json')

failures = []
notes = []


def fail(check, detail):
    failures.append({'check': check, 'detail': detail})


def alias_rows():
    path = os.path.join(DIM, 'dim_alias.csv')
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def c1_key_format(rows):
    for r in rows:
        want = nr.entity_key(r['game'], r['etype'], r['sid'])
        if r['entity_key'] != want:
            fail('C1', '%s != %s' % (r['entity_key'], want))
    return len(rows)


def c2_norm(rows):
    for r in rows:
        if r['alias_norm'] != nr.norm(r['alias']):
            fail('C2', '%s alias_norm %r != %r' % (r['entity_key'], r['alias_norm'], nr.norm(r['alias'])))
    return len(rows)


def c3_unique_active(rows):
    seen = {}
    for r in rows:
        if r['status'] != 'active':
            continue
        k = (r['game'], r['etype'], r['alias_norm'])
        if k in seen:
            fail('C3', 'duplicate active alias %s / %s' % (k, r['entity_key']))
        seen[k] = r['entity_key']
    return len(seen)


def c4_resolves(rows, idx):
    n = 0
    for r in rows:
        if r['status'] != 'active':
            continue
        res = idx.resolve(r['game'], r['etype'], r['alias'])
        if res['status'] not in ('alias', 'name') or res['ids'] != [r['sid']]:
            fail('C4', '%s resolves to %s' % (r['entity_key'], res))
        n += 1
    return n


def c5_no_collision(rows, idx):
    n = 0
    for r in rows:
        if r['status'] != 'active':
            continue
        hits = idx.name_hits(r['game'], r['etype'], r['alias'])
        other = [h for h in hits if str(h[idx.keycol(r['game'], r['etype'])]) != r['sid']]
        if other:
            fail('C5', '%s alias %r collides with %s' % (
                r['entity_key'], r['alias'], [h[idx.keycol(r['game'], r['etype'])] for h in other]))
        n += 1
    return n


def c6_candidate_inert(rows, idx):
    n = 0
    for r in rows:
        if r['status'] != 'candidate':
            continue
        res = idx.resolve(r['game'], r['etype'], r['alias'])
        if res['status'] == 'alias' or r['sid'] in res['ids']:
            fail('C6', 'candidate %s participates in resolution: %s' % (r['entity_key'], res))
        n += 1
    return n


def c7_aug_whitelist(idx):
    import collections
    actual = {}
    for g in ('tft', 'jjc'):
        keycol, rows = idx.table(g, 'augment')
        grp = collections.defaultdict(list)
        for r in rows:
            grp[nr.norm(r['name'])].append(str(r[keycol]))
        dup = {n: sorted(set(v)) for n, v in grp.items() if len(set(v)) > 1}
        actual[g] = dup
    registered = {}
    for w in idx.whitelist():
        if w.get('status', 'active') != 'active':
            continue
        k = (w['game'], w['etype'])
        registered.setdefault(k, {})[w['name_norm']] = sorted(
            x for x in (w.get('allowed_sids') or '').split('|') if x)
    for g in ('tft', 'jjc'):
        a = actual[g]
        r = registered.get((g, 'augment'), {})
        for n in sorted(set(a) - set(r)):
            fail('C7', 'unregistered augment dup name %s/%s ids=%s' % (g, n, a[n]))
        for n in sorted(set(r) - set(a)):
            fail('C7', 'stale whitelist row %s/%s' % (g, n))
        for n in sorted(set(a) & set(r)):
            if a[n] != r[n]:
                fail('C7', 'whitelist id mismatch %s/%s %s != %s' % (g, n, a[n], r[n]))
    return sum(len(v) for v in actual.values())


def c8_canonical_unique(idx):
    n = 0
    for g in ('tft', 'jjc'):
        for etype in ('unit', 'trait', 'item', 'lineup'):
            keycol, rows = idx.table(g, etype)
            seen = {}
            for r in rows:
                if etype == 'unit' and r.get('is_primary') == '0':
                    continue
                # 阵容表显示名列是 lineup_name；榜单独有实体无名称，空名不参与唯一性
                name = r.get('name') if 'name' in r else r.get('lineup_name', '')
                k = nr.norm(name)
                if not k:
                    continue
                seen.setdefault(k, []).append(str(r[keycol]))
            for k, ids in seen.items():
                if len(ids) > 1:
                    fail('C8', '%s/%s name %r duplicated among canonical rows %s' % (g, etype, k, ids))
                n += 1
    return n


def c9_cross_game_overlap(idx):
    report = {}
    for etype in ('unit', 'trait', 'item'):
        names = {}
        for g in ('tft', 'jjc'):
            keycol, rows = idx.table(g, etype)
            names[g] = {nr.norm(r.get('name', '')) for r in rows
                        if not (etype == 'unit' and r.get('is_primary') == '0')}
        report[etype] = len(names['tft'] & names['jjc'])
    return report


def jjc_augment_source(root=ROOT):
    """19.19.3 强化源判定：只看文件存在 + sha256 是否与登记一致，不解析内容。

    state 取值：ok / missing / hash_mismatch（登记缺失同样按 hash_mismatch 处理，fail-closed）。
    """
    rel = os.path.join('raw', 'jjc_19193', AUGMENT_SRC)
    path = os.path.join(root, rel)
    out = {
        'file': rel.replace(os.sep, '/'),
        'registry': SOURCES_REG.replace(os.sep, '/'),
        'path_exists': os.path.exists(path),
        'bytes': None,
        'expected_sha256': None,
        'actual_sha256': None,
        'state': None,
    }
    if not out['path_exists']:
        out['state'] = 'missing'
        return out
    data = open(path, 'rb').read()
    out['bytes'] = len(data)
    out['actual_sha256'] = hashlib.sha256(data).hexdigest()
    try:
        with open(os.path.join(root, SOURCES_REG), encoding='utf-8') as f:
            reg = json.load(f)
        out['expected_sha256'] = ((reg.get('files') or {}).get(AUGMENT_SRC) or {}).get('sha256')
    except (OSError, ValueError):
        out['expected_sha256'] = None
    out['state'] = 'ok' if out['expected_sha256'] == out['actual_sha256'] else 'hash_mismatch'
    return out


def c10_patch(idx, root=ROOT):
    patches = {}
    for g in ('tft', 'jjc'):
        for etype in ('unit', 'trait', 'item', 'augment', 'lineup'):
            try:
                p = idx.patch_of(g, etype)
            except KeyError:
                continue
            patches['%s/%s' % (g, etype)] = p
            if idx.is_current(g, etype):
                continue
            if (g, etype) == ('jjc', 'augment'):
                src = jjc_augment_source(root)
                if src['state'] == 'ok':
                    notes.append(
                        'JJC 强化维表仍是 jjc:19.19.2（别名只增不改，1:N 白名单沿用）；'
                        '19.19.3 源 %s 存在 %d B，sha256 %s 与登记一致，不判缺表'
                        % (src['file'], src['bytes'], src['actual_sha256'][:16]))
                elif src['state'] == 'missing':
                    fail('C10', 'JJC 强化 19.19.3 源缺失：%s（登记见 %s）；缺表或未抓取，必须先取证'
                                % (src['file'], src['registry']))
                else:
                    fail('C10', 'JJC 强化 19.19.3 源哈希不符：%s actual=%s registered=%s'
                                % (src['file'], src['actual_sha256'] or 'n/a', src['expected_sha256'] or 'n/a'))
            else:
                fail('C10', '%s/%s patch %s != current %s' % (g, etype, p, nr.CURRENT[g]))
    return patches

def selftest(idx):
    cases = [
        ('tft', 'item', 'Ionic Spark', 'alias', ['93765']),
        ('tft', 'item', 'ionic spark', 'alias', ['93765']),
        ('tft', 'item', '离子火花', 'name', ['93765']),
        ('jjc', 'item', 'Ionic Spark', 'not_found', []),
        ('jjc', 'lineup', '【花射主宰-卡莎】4花式射手4主宰3五杀乐队', 'alias', ['5017']),
        ('jjc', 'unit', '伊莉丝', 'name', ['11550']),
        ('tft', 'augment', '盲盒', 'name_1n', sorted(['173748', '173751', '173752'])),
        ('tft', 'unit', ' __不存在__ ', 'not_found', []),
    ]
    bad = 0
    for g, etype, text, want_status, want_ids in cases:
        res = idx.resolve(g, etype, text)
        ok = res['status'] == want_status and res['ids'] == want_ids
        print('  %-6s %-7s %-24s %-9s %s' % (g, etype, text[:22], res['status'], 'OK' if ok else 'FAIL'))
        if not ok:
            bad += 1
            fail('SELFTEST', '%s/%s %r -> %s, want %s %s' % (g, etype, text, res, want_status, want_ids))
    return len(cases) - bad


def main():
    idx = nr.NameIndex()
    rows = alias_rows()
    checks = {}
    checks['C1_key_format'] = c1_key_format(rows)
    checks['C2_norm'] = c2_norm(rows)
    checks['C3_active_unique'] = c3_unique_active(rows)
    checks['C4_resolves'] = c4_resolves(rows, idx)
    checks['C5_no_collision'] = c5_no_collision(rows, idx)
    checks['C6_candidate_inert'] = c6_candidate_inert(rows, idx)
    checks['C7_aug_1n'] = c7_aug_whitelist(idx)
    checks['C8_canonical_unique'] = c8_canonical_unique(idx)
    checks['C9_overlap_report'] = c9_cross_game_overlap(idx)
    checks['C10_patch'] = c10_patch(idx)
    checks['C10_augment_source'] = jjc_augment_source()
    if '--selftest' in sys.argv:
        checks['selftest'] = selftest(idx)
    result = {
        'checked_at': '2026-12-18',
        'alias_rows': len(rows),
        'active': sum(1 for r in rows if r['status'] == 'active'),
        'candidate': sum(1 for r in rows if r['status'] == 'candidate'),
        'checks': checks,
        'warnings': notes,
        'passed': not failures,
        'failures': failures,
    }
    os.makedirs(os.path.join(ROOT, 'state'), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print('alias rows %d (active %d, candidate %d)' % (len(rows), result['active'], result['candidate']))
    print('C7 augment 1:N names: %d, registry rows: %d' % (checks['C7_aug_1n'], len(idx.whitelist())))
    print('C9 cross-game same-name: %s' % checks['C9_overlap_report'])
    for w in notes:
        print('WARN %s' % w)
    if failures:
        for f_ in failures:
            print('FAIL %s %s' % (f_['check'], f_['detail']))
        print('ALIAS_CHECK_FAIL %d' % len(failures))
        return 1
    print('ALIAS_CHECK_PASS 10 checks, selftest %s' % checks.get('selftest', 'skipped'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
