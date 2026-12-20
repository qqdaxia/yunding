#!/usr/bin/env python3
"""命名规范只读校验测试（不改任何维表数据）。

覆盖四类：
  A alias     active 行唯一命中对应 dim 实体；candidate 行不参与解析。
  B augment   同名多 id 的 1:N 白名单；禁止套用名称唯一索引。
  C cross     跨线同名不合并（塔莉娅/塔莉垭、阿卡丽全半角只作展示差异）。
  D pk        主键 game:etype:sid 可解析，game 只能是 tft/jjc。

用法：
  python3 tests/test_naming.py
输出：
  state/naming_test_result.json
退出码：全部通过 0，否则 1。
"""
import collections
import csv
import datetime
import hashlib
import json
import os
import re
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import name_resolve as nr  # noqa: E402

DIM = os.path.join(ROOT, 'store', 'dim_v2')
OUT = os.path.join(ROOT, 'state', 'naming_test_result.json')

ETYPE_LETTER = dict(nr.ETYPE_LETTER)
GAMES = ('tft', 'jjc')

# game:etype:sid；sid 为数字。复合变体键 #suffix 只在 crosswalk 中作为已登记例外。
KEY_RE = re.compile(r'^(tft|jjc):([utial]):([0-9]+)$')
KEY_COMPOSITE_RE = re.compile(r'^(tft|jjc):([utial]):([0-9]+)#([A-Za-z0-9_.-]+)$')

# dim_v2 实体表（文件名, 主键列, etype）。JJC 半边是 19.19.2 旧层，但主键/1:N 规范照测。
ENTITY_TABLES = [
    ('dim_tft_unit.csv', 'unit_key', 'unit'),
    ('dim_tft_trait.csv', 'trait_key', 'trait'),
    ('dim_tft_item.csv', 'item_key', 'item'),
    ('dim_tft_augment.csv', 'augment_key', 'augment'),
    ('dim_jjc_unit.csv', 'unit_key', 'unit'),
    ('dim_jjc_trait.csv', 'trait_key', 'trait'),
    ('dim_jjc_item.csv', 'item_key', 'item'),
    ('dim_jjc_augment.csv', 'augment_key', 'augment'),
]

# 只读核验覆盖到的文件（相对 ROOT）。
READONLY_FILES = ['store/dim_v2/' + f for f, _, _ in ENTITY_TABLES] + [
    'store/dim_v2/dim_alias.csv',
    'store/dim_v2/name_1n_whitelist.csv',
    'store/dim_v2/dim_tft_unit_xwalk.csv',
    'store/dim_v2/dim_game.csv',
    'store/dim/dim_jjc_champion.csv',
    'store/dim/dim_jjc_trait.csv',
    'store/dim/dim_jjc_item.csv',
    'store/dim/dim_jjc_lineup.csv',
]

results = []
notes = []


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def dim_rows(fname):
    return read_csv(os.path.join(DIM, fname))


def require(cond, msg):
    if not cond:
        raise AssertionError(msg)


def parse_key(text):
    """严格解析 game:etype:sid；不合法返回 None。"""
    if not isinstance(text, str):
        return None
    m = KEY_RE.match(text)
    if not m:
        return None
    return {'game': m.group(1), 'etype': m.group(2), 'sid': m.group(3)}


def run_case(case_id, group, desc, fn):
    try:
        detail = fn()
        results.append({'id': case_id, 'group': group, 'desc': desc,
                        'status': 'pass', 'detail': detail})
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, AssertionError):
            msg = str(exc)
        else:
            msg = '%s: %s' % (type(exc).__name__, exc)
        results.append({'id': case_id, 'group': group, 'desc': desc,
                        'status': 'fail', 'detail': msg,
                        'trace': traceback.format_exc(limit=2)})


# ---------------------------------------------------------------- A alias
def a1_alias_schema():
    rows = dim_rows('dim_alias.csv')
    required = {'game', 'etype', 'entity_key', 'sid', 'alias', 'alias_norm', 'status'}
    require(rows, 'dim_alias.csv 无数据行')
    missing = required - set(rows[0])
    require(not missing, 'dim_alias 缺列 %s' % sorted(missing))
    bad_status = [r['entity_key'] for r in rows if r['status'] not in ('active', 'candidate')]
    require(not bad_status, '非法 status 行 %s' % bad_status)
    bad_norm = [r['entity_key'] for r in rows if r['alias_norm'] != nr.norm(r['alias'])]
    require(not bad_norm, 'alias_norm != norm(alias): %s' % bad_norm)
    return 'rows=%d active=%d candidate=%d' % (
        len(rows),
        sum(r['status'] == 'active' for r in rows),
        sum(r['status'] == 'candidate' for r in rows))


def a2_active_entity_exists():
    idx = nr.NameIndex()
    rows = dim_rows('dim_alias.csv')
    checked = 0
    for r in rows:
        if r['status'] != 'active':
            continue
        ent = idx.entities(r['game'], r['etype']).get(r['sid'])
        require(ent is not None,
                'active 别名指向不存在的实体 %s %s/%s' % (r['entity_key'], r['game'], r['etype']))
        require(r['entity_key'] == nr.entity_key(r['game'], r['etype'], r['sid']),
                'entity_key 与字段不一致 %s' % r['entity_key'])
        checked += 1
    return 'active=%d 全部命中实体' % checked


def a3_active_resolves_uniquely():
    idx = nr.NameIndex()
    rows = dim_rows('dim_alias.csv')
    checked = 0
    for r in rows:
        if r['status'] != 'active':
            continue
        res = idx.resolve(r['game'], r['etype'], r['alias'])
        require(res['status'] == 'alias',
                '%s 解析状态 %s（应为 alias）' % (r['entity_key'], res['status']))
        require(res['ids'] == [r['sid']],
                '%s 解析 ids=%s（应为 [%s]）' % (r['entity_key'], res['ids'], r['sid']))
        require(res['keys'] == [r['entity_key']],
                '%s 解析 keys=%s' % (r['entity_key'], res['keys']))
        checked += 1
    return 'active=%d 均唯一命中' % checked


def a4_active_alias_unique():
    rows = dim_rows('dim_alias.csv')
    seen = {}
    for r in rows:
        if r['status'] != 'active':
            continue
        k = (r['game'], r['etype'], r['alias_norm'])
        require(k not in seen, '同一 (game,etype) active 别名重复 %s <- %s / %s' % (
            k, seen.get(k), r['entity_key']))
        seen[k] = r['entity_key']
    return 'active 归一值唯一 %d 组' % len(seen)


def a5_active_no_canonical_collision():
    idx = nr.NameIndex()
    rows = dim_rows('dim_alias.csv')
    checked = 0
    for r in rows:
        if r['status'] != 'active':
            continue
        keycol = idx.keycol(r['game'], r['etype'])
        hits = idx.name_hits(r['game'], r['etype'], r['alias'])
        other = [str(h[keycol]) for h in hits if str(h[keycol]) != r['sid']]
        require(not other,
                '%s 别名 %r 与同表其他实体撞名 %s' % (r['entity_key'], r['alias'], other))
        checked += 1
    return 'active=%d 无 canonical 撞名' % checked


def a6_candidate_inert():
    idx = nr.NameIndex()
    rows = dim_rows('dim_alias.csv')
    checked = 0
    for r in rows:
        if r['status'] != 'candidate':
            continue
        res = idx.resolve(r['game'], r['etype'], r['alias'])
        require(res['status'] != 'alias',
                'candidate %s 参与了解析: %s' % (r['entity_key'], res))
        require(r['sid'] not in res['ids'],
                'candidate %s 的 sid 出现在解析结果 %s' % (r['entity_key'], res['ids']))
        checked += 1
    return 'candidate=%d 均未参与解析' % checked


def a7_candidate_no_shadow_active():
    rows = dim_rows('dim_alias.csv')
    active = {(r['game'], r['etype'], r['alias_norm']) for r in rows if r['status'] == 'active'}
    bad = [r['entity_key'] for r in rows if r['status'] == 'candidate'
           and (r['game'], r['etype'], r['alias_norm']) in active]
    require(not bad, 'candidate 与 active 共用归一别名: %s' % bad)
    return 'candidate 未遮蔽 active'


def a8_alias_key_matches_columns():
    rows = dim_rows('dim_alias.csv')
    for r in rows:
        p = parse_key(r['entity_key'])
        require(p is not None, 'entity_key 不可解析: %r' % r['entity_key'])
        require(p['game'] == r['game'], 'entity_key game 与列不一致 %s' % r['entity_key'])
        require(p['etype'] == ETYPE_LETTER[r['etype']],
                'entity_key etype 与列不一致 %s / %s' % (r['entity_key'], r['etype']))
        require(p['sid'] == r['sid'], 'entity_key sid 与列不一致 %s / %s' % (r['entity_key'], r['sid']))
    return 'alias entity_key 与 game/etype/sid 列一致 %d 行' % len(rows)


# ------------------------------------------------------------ B augment 1:N
def b1_whitelist_schema():
    rows = dim_rows('name_1n_whitelist.csv')
    require(rows, '白名单为空')
    for r in rows:
        require(r['game'] in GAMES, '白名单 game 非法 %r' % r['game'])
        require(r['etype'] == 'augment', '白名单 etype 非 augment %r' % r['etype'])
        require(r.get('status', 'active') == 'active', '白名单非 active 行 %s' % r['name'])
        require(r['name_norm'] == nr.norm(r['name']),
                '白名单 name_norm 不等于 norm(name): %r / %r' % (r['name_norm'], r['name']))
        ids = [x for x in (r.get('allowed_sids') or '').split('|') if x]
        require(len(ids) >= 2, '白名单 %s 少于 2 个 sid' % r['name'])
        require(str(len(ids)) == str(r['count']),
                '白名单 %s count=%s 实际 %d' % (r['name'], r['count'], len(ids)))
        require(len(ids) == len(set(ids)), '白名单 %s allowed_sids 有重复' % r['name'])
    return '白名单行=%d' % len(rows)


def _augment_groups():
    """返回 {(game, name_norm): set(ids)}，只含同名多 id 的组。"""
    out = {}
    for game in GAMES:
        fname = 'dim_%s_augment.csv' % game
        rows = dim_rows(fname)
        grp = collections.defaultdict(set)
        for r in rows:
            grp[nr.norm(r['name'])].add(str(r['augment_id']))
        for name, ids in grp.items():
            if len(ids) > 1:
                out[(game, name)] = ids
    return out


def _whitelist_groups():
    out = {}
    for r in dim_rows('name_1n_whitelist.csv'):
        if r.get('status', 'active') != 'active':
            continue
        out[(r['game'], r['name_norm'])] = {
            x for x in (r.get('allowed_sids') or '').split('|') if x}
    return out


def b2_whitelist_bidirectional():
    actual = _augment_groups()
    registered = _whitelist_groups()
    unregistered = sorted(set(actual) - set(registered))
    stale = sorted(set(registered) - set(actual))
    require(not unregistered, '库内同名多 id 未登记: %s' % unregistered)
    require(not stale, '白名单行在库内无同名多 id: %s' % stale)
    mismatch = [(k, sorted(actual[k]), sorted(registered[k]))
                for k in sorted(set(actual) & set(registered)) if actual[k] != registered[k]]
    require(not mismatch, '白名单 sid 集合不一致: %s' % mismatch[:5])
    return '同名多 id 组=%d，白名单=%d，双向一致' % (len(actual), len(registered))


def b3_name_unique_index_falsifier():
    """执行“禁止”的做法：给 augment 建名称唯一索引，必须因同名多 id 而失败。"""
    actual = _augment_groups()
    registered = _whitelist_groups()
    require(actual, 'augment 表无同名多 id，无法证明 1:N 白名单被使用')
    # 若强行套用名称唯一索引，这些键会冲突；冲突必须 100% 落在白名单内。
    colliding = set(actual)
    require(colliding <= set(registered),
            '名称唯一索引冲突未登记: %s' % sorted(colliding - set(registered)))
    require(len(colliding) == len(registered),
            '冲突组 %d != 白名单有效行 %d' % (len(colliding), len(registered)))
    # 明确断言：不允许用名称作为唯一键（至少 2 个 id 撞同一名称）。
    require(any(len(v) >= 2 for v in actual.values()), '无任何同名多 id 冲突')
    return '名称唯一索引冲突组=%d（全部登记），每游戏: %s' % (
        len(colliding),
        dict(collections.Counter(g for g, _ in colliding)))


def b4_resolve_name_1n():
    idx = nr.NameIndex()
    rows = dim_rows('name_1n_whitelist.csv')
    for r in rows:
        if r.get('status', 'active') != 'active':
            continue
        res = idx.resolve(r['game'], r['etype'], r['name'])
        want = sorted(x for x in (r.get('allowed_sids') or '').split('|') if x)
        require(res['status'] == 'name_1n',
                '%s/%s 解析状态 %s（应为 name_1n）' % (r['game'], r['name'], res['status']))
        require(sorted(res['ids']) == want,
                '%s/%s 解析 ids=%s（应为 %s）' % (r['game'], r['name'], res['ids'], want))
        require(all(k.startswith(r['game'] + ':a:') for k in res['keys']),
                '%s/%s 解析 keys 前缀异常 %s' % (r['game'], r['name'], res['keys']))
    return '白名单名称均解析为 name_1n 且 id 集合完整'


def b5_augment_id_is_key():
    for game in GAMES:
        fname = 'dim_%s_augment.csv' % game
        rows = dim_rows(fname)
        ids = [str(r['augment_id']) for r in rows]
        require(len(ids) == len(set(ids)), '%s augment_id 不唯一' % game)
        for r in rows:
            require(r['augment_key'] == nr.entity_key(game, 'augment', r['augment_id']),
                    '%s augment_key 与 id 不一致 %s' % (game, r['augment_key']))
        # 名称可重复，但重复名必须已在白名单登记（B2 已做，此处只证明 id 才是键）。
        require(len(rows) == len(set(ids)), '%s 行数与唯一 id 数不一致' % game)
    return 'augment 主键唯一，名称不作连接键'


# ------------------------------------------------------------- C cross-line
def c1_taliyah_not_merged():
    idx = nr.NameIndex()
    tft = idx.resolve('tft', 'unit', '塔莉垭')
    jjc = idx.resolve('jjc', 'unit', '塔莉娅')
    require(tft['status'] == 'name' and tft['keys'] == ['tft:u:100643'],
            'TFT 塔莉垭 解析异常: %s' % tft)
    require(jjc['status'] == 'name' and jjc['keys'] == ['jjc:u:15563'],
            'JJC 塔莉娅 解析异常: %s' % jjc)
    require(nr.norm('塔莉垭') != nr.norm('塔莉娅'), '塔莉垭/塔莉娅 被归一成同一写法')
    cross_t = idx.resolve('tft', 'unit', '塔莉娅')
    cross_j = idx.resolve('jjc', 'unit', '塔莉垭')
    require(cross_t['status'] == 'not_found',
            'TFT 线内解析到了 JJC 写法 塔莉娅: %s' % cross_t)
    require(cross_j['status'] == 'not_found',
            'JJC 线内解析到了 TFT 写法 塔莉垭: %s' % cross_j)
    return 'tft:u:100643 / jjc:u:15563 各自命中，跨线 not_found'


def c2_akali_width_display_only():
    idx = nr.NameIndex()
    tft_name = '阿卡丽（真实伤害）'   # 全角括号
    jjc_name = '阿卡丽(真实伤害)'    # 半角括号
    require(nr.norm(tft_name) == nr.norm(jjc_name), '全角/半角括号未归一为同一展示值')
    tft = idx.entities('tft', 'unit')
    jjc = idx.entities('jjc', 'unit')
    require(tft.get('100574', {}).get('name') == tft_name,
            'TFT 100574 名称异常: %r' % tft.get('100574', {}).get('name'))
    require(jjc.get('15551', {}).get('name') == jjc_name,
            'JJC 15551 名称异常: %r' % jjc.get('15551', {}).get('name'))
    r_t = idx.resolve('tft', 'unit', jjc_name)   # 用半角写法查 TFT
    r_j = idx.resolve('jjc', 'unit', tft_name)   # 用全角写法查 JJC
    require(r_t['ids'] == ['100574'] and r_t['keys'] == ['tft:u:100574'],
            'TFT 半角输入未命中 100574: %s' % r_t)
    require(r_j['ids'] == ['15551'] and r_j['keys'] == ['jjc:u:15551'],
            'JJC 全角输入未命中 15551: %s' % r_j)
    require(r_t['keys'][0] != r_j['keys'][0], '全半角差异导致跨线合并到同一主键')
    return 'norm 相等，但 tft:u:100574 != jjc:u:15551，只作展示差异'


def c3_no_cross_game_resolution():
    idx = nr.NameIndex()
    rows = dim_rows('dim_alias.csv')
    for r in rows:
        if r['status'] != 'active':
            continue
        res = idx.resolve(r['game'], r['etype'], r['alias'])
        for k in res['keys']:
            require(k.startswith(r['game'] + ':'),
                    '跨线解析泄漏: %s 查询 %r 得到 %s' % (r['game'], r['alias'], k))
    return 'active 别名解析结果全部限定在查询线内'


def c4_namespaces_disjoint_but_same_names():
    idcol = {'unit': 'unit_id', 'trait': 'trait_id',
             'item': 'item_id', 'augment': 'augment_id'}
    overlap = {}
    shared_keys = 0
    for etype in ('unit', 'trait', 'item', 'augment'):
        t_rows = dim_rows('dim_tft_%s.csv' % etype)
        j_rows = dim_rows('dim_jjc_%s.csv' % etype)
        t_keys = {nr.entity_key('tft', etype, r[idcol[etype]]) for r in t_rows}
        j_keys = {nr.entity_key('jjc', etype, r[idcol[etype]]) for r in j_rows}
        require(not (t_keys & j_keys), '%s 跨线主键重复 %s' % (etype, sorted(t_keys & j_keys)[:5]))
        t_names = {nr.norm(r['name']) for r in t_rows
                   if not (etype == 'unit' and r.get('is_primary') == '0')}
        j_names = {nr.norm(r['name']) for r in j_rows
                   if not (etype == 'unit' and r.get('is_primary') == '0')}
        if etype != 'augment':  # augment 同名跨线极多，且 1:N 由 B 组单独约束
            overlap[etype] = len(t_names & j_names)
        shared_keys += len(t_keys & j_keys)
    require(sum(overlap.values()) > 0, '两线不存在任何同名实体，用例失去意义')
    require(shared_keys == 0, '存在跨线共享主键')
    notes.append('跨线同名（只报告不判失败）: %s' % overlap)
    return '同名 %s，共享主键 0' % overlap


def c5_akali_li_variant_not_alias():
    idx = nr.NameIndex()
    # 阿卡莉（莉）不是当前任一维表实体，也不得被别名表错误合并。
    for game in GAMES:
        res = idx.resolve(game, 'unit', '阿卡莉')
        require(res['status'] == 'not_found',
                '%s 线把 阿卡莉 解析成了实体: %s' % (game, res))
        names = {nr.norm(r['name']) for r in dim_rows('dim_%s_unit.csv' % game)}
        require(nr.norm('阿卡莉') not in names, '%s 线存在 阿卡莉 实体' % game)
    return '阿卡莉 在两线均 not_found，未被并入 阿卡丽'


def c6_jjc_akali_width_roundtrip():
    idx = nr.NameIndex()
    half = idx.resolve('jjc', 'unit', '阿卡丽(K/DA)')
    full = idx.resolve('jjc', 'unit', '阿卡丽（K/DA）')
    require(half['keys'] == ['jjc:u:15550'], 'JJC 半角输入异常: %s' % half)
    require(full['keys'] == ['jjc:u:15550'], 'JJC 全角输入异常: %s' % full)
    require(half['ids'] == full['ids'], '全半角输入解析到不同实体')
    return '全角/半角括号输入均命中 jjc:u:15550'


def c7_game_registry():
    rows = read_csv(os.path.join(DIM, 'dim_game.csv'))
    games = {r['game'] for r in rows}
    require(games == set(GAMES), 'dim_game game 集合 %s != %s' % (sorted(games), sorted(GAMES)))
    for r in rows:
        require(r['patch_prefix'] == r['game'] + ':', 'patch_prefix 异常 %s' % r['game'])
    return 'dim_game 仅 tft/jjc，patch_prefix 正确'


# ------------------------------------------------------------ D primary key
def d1_entity_keys_parse():
    checked = 0
    for fname, keycol, etype in ENTITY_TABLES:
        rows = dim_rows(fname)
        for r in rows:
            p = parse_key(r[keycol])
            require(p is not None, '%s 主键不可解析: %r' % (fname, r[keycol]))
            require(p['game'] == r['game'],
                    '%s 主键 game 与行不一致: %s / %s' % (fname, r[keycol], r['game']))
            require(p['etype'] == ETYPE_LETTER[etype],
                    '%s 主键 etype 与表不符: %s' % (fname, r[keycol]))
            require(p['sid'] == str(r.get(keycol.replace('_key', '_id'), '')),
                    '%s 主键 sid 与 *_id 不一致: %s' % (fname, r[keycol]))
            checked += 1
    return '实体主键 %d 行全部严格可解析' % checked


def d2_entity_key_unique():
    checked = 0
    for fname, keycol, _ in ENTITY_TABLES:
        rows = dim_rows(fname)
        vals = [r[keycol] for r in rows]
        dup = [v for v, c in collections.Counter(vals).items() if c > 1]
        require(not dup, '%s 主键重复: %s' % (fname, dup[:5]))
        checked += len(vals)
    return '主键唯一 %d 行' % checked


def d3_alias_key_format():
    rows = dim_rows('dim_alias.csv')
    for r in rows:
        p = parse_key(r['entity_key'])
        require(p is not None, 'alias entity_key 非法: %r' % r['entity_key'])
        require(p['game'] in GAMES, 'alias game 非 tft/jjc: %r' % p['game'])
    return 'alias 主键 %d 行合法' % len(rows)


def d4_parser_negative_cases():
    bad = ['', 'tft:u:', ':u:1', 'lol:u:1', 'TFT:u:1', 'tft:x:1', 'x:u:1',
           'tft:u:12:34', 'tft:u:abc', 'tft:u:1#x', 'tft:i', 'tft:u: 1', ' tft:u:1']
    accepted = [s for s in bad if parse_key(s) is not None]
    require(not accepted, '非法主键被接受: %s' % accepted)
    good = ['tft:u:100573', 'jjc:u:15563', 'tft:t:10513', 'jjc:i:1001',
            'tft:a:173748', 'jjc:l:5017']
    rejected = [s for s in good if parse_key(s) is None]
    require(not rejected, '合法主键被拒绝: %s' % rejected)
    return '拒绝 %d 个非法样例，接受 %d 个合法样例' % (len(bad), len(good))


def d5_xwalk_documented_exception():
    rows = dim_rows('dim_tft_unit_xwalk.csv')
    composite = []
    for r in rows:
        key = r['entity_key']
        if KEY_RE.match(key):
            p = parse_key(key)
            require(p['game'] == 'tft', 'xwalk game 非 tft: %s' % key)
            require(p['etype'] == 'u', 'xwalk etype 非 u: %s' % key)
            require(p['sid'] == r['sid'], 'xwalk sid 与列不一致: %s / %s' % (key, r['sid']))
        elif KEY_COMPOSITE_RE.match(key):
            composite.append(r)
            p = parse_key(key.split('#')[0])
            require(p is not None, '复合键基座不可解析: %s' % key)
            require(p['sid'] == r['sid'], '复合键 sid 与列不一致: %s / %s' % (key, r['sid']))
            require(r.get('confidence') == 'ambiguous_variant',
                    '复合键未标 ambiguous_variant: %s' % key)
            base = '%s:%s:%s' % (p['game'], p['etype'], p['sid'])
            require(base in {x['entity_key'] for x in rows}, '复合键基座不在 xwalk: %s' % base)
        else:
            raise AssertionError('xwalk 主键既非严格格式也无登记例外: %r' % key)
    return 'xwalk %d 行，复合变体键 %d 个（均标 ambiguous_variant）' % (len(rows), len(composite))


def d6_entity_key_builder():
    for game in GAMES:
        for etype, letter in ETYPE_LETTER.items():
            key = nr.entity_key(game, etype, '123')
            p = parse_key(key)
            require(p == {'game': game, 'etype': letter, 'sid': '123'},
                    'entity_key() 生成不可解析: %s' % key)
    # 构造器只查 etype 字母表；game 取值由严格解析器与数据校验把关。
    for bad_etype in ('unitx', 'x', ''):
        try:
            nr.entity_key('tft', bad_etype, '1')
        except KeyError:
            continue
        raise AssertionError('entity_key() 接受了非法 etype %r' % bad_etype)
    for bad_game in ('lol', 'TFT', ''):
        built = nr.entity_key(bad_game, 'unit', '1')
        require(parse_key(built) is None,
                '严格解析器接受了非法 game 构造的主键: %s' % built)
    notes.append('src/name_resolve.entity_key() 不校验 game 取值；'
                 'game∈{tft,jjc} 由 tests/test_naming.py 解析器 D4/D6 与 dim_game C7 把关')
    return 'entity_key() 生成可解析；非法 game 输出被严格解析器拒绝'


# ------------------------------------------------------------------- runner
def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    before = {p: sha256(os.path.join(ROOT, p)) for p in READONLY_FILES}

    cases = [
        ('A1', 'alias', '别名表结构与归一值', a1_alias_schema),
        ('A2', 'alias', 'active 别名命中实体', a2_active_entity_exists),
        ('A3', 'alias', 'active 别名唯一解析', a3_active_resolves_uniquely),
        ('A4', 'alias', 'active 别名归一值唯一', a4_active_alias_unique),
        ('A5', 'alias', 'active 别名不撞 canonical 名', a5_active_no_canonical_collision),
        ('A6', 'alias', 'candidate 不参与解析', a6_candidate_inert),
        ('A7', 'alias', 'candidate 不遮蔽 active', a7_candidate_no_shadow_active),
        ('A8', 'alias', 'alias 主键与列一致', a8_alias_key_matches_columns),

        ('B1', 'augment_1n', '1:N 白名单结构', b1_whitelist_schema),
        ('B2', 'augment_1n', '白名单与库内重复名双向一致', b2_whitelist_bidirectional),
        ('B3', 'augment_1n', '名称唯一索引 falsifier', b3_name_unique_index_falsifier),
        ('B4', 'augment_1n', '同名多 id 解析为 name_1n', b4_resolve_name_1n),
        ('B5', 'augment_1n', 'augment_id 才是主键', b5_augment_id_is_key),

        ('C1', 'cross_line', '塔莉娅/塔莉垭 不合并', c1_taliyah_not_merged),
        ('C2', 'cross_line', '阿卡丽全半角只作展示差异', c2_akali_width_display_only),
        ('C3', 'cross_line', '解析结果不跨线', c3_no_cross_game_resolution),
        ('C4', 'cross_line', '跨线主键命名空间不重叠', c4_namespaces_disjoint_but_same_names),
        ('C5', 'cross_line', '阿卡莉 未被错误合并', c5_akali_li_variant_not_alias),
        ('C6', 'cross_line', 'JJC 全半角输入往返', c6_jjc_akali_width_roundtrip),
        ('C7', 'cross_line', '游戏注册表仅 tft/jjc', c7_game_registry),

        ('D1', 'primary_key', '实体主键格式', d1_entity_keys_parse),
        ('D2', 'primary_key', '实体主键唯一', d2_entity_key_unique),
        ('D3', 'primary_key', 'alias 主键格式', d3_alias_key_format),
        ('D4', 'primary_key', '解析器拒绝非法 game/格式', d4_parser_negative_cases),
        ('D5', 'primary_key', 'xwalk 复合键为已登记例外', d5_xwalk_documented_exception),
        ('D6', 'primary_key', 'entity_key() 构造器', d6_entity_key_builder),
    ]
    for cid, group, desc, fn in cases:
        run_case(cid, group, desc, fn)

    after = {p: sha256(os.path.join(ROOT, p)) for p in READONLY_FILES}
    changed = sorted(p for p in READONLY_FILES if before[p] != after[p])
    if changed:
        results.append({'id': 'R1', 'group': 'readonly', 'desc': '维表只读未变',
                        'status': 'fail', 'detail': '文件被改动: %s' % changed})
    else:
        results.append({'id': 'R1', 'group': 'readonly', 'desc': '维表只读未变',
                        'status': 'pass',
                        'detail': '%d 个维表文件 sha256 未变' % len(READONLY_FILES)})

    groups = collections.OrderedDict()
    for g in ('alias', 'augment_1n', 'cross_line', 'primary_key', 'readonly'):
        sub = [r for r in results if r['group'] == g]
        groups[g] = {
            'total': len(sub),
            'passed': sum(r['status'] == 'pass' for r in sub),
            'failed': sum(r['status'] == 'fail' for r in sub),
        }

    failures = [{'id': r['id'], 'group': r['group'], 'detail': r['detail']}
                for r in results if r['status'] == 'fail']
    passed = sum(r['status'] == 'pass' for r in results)
    result = {
        'checked_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'script': 'tests/test_naming.py',
        'readonly': True,
        'dim_files_hashed': len(READONLY_FILES),
        'summary': {
            'total': len(results),
            'passed': passed,
            'failed': len(failures),
            'groups': groups,
        },
        'passed': not failures,
        'failures': failures,
        'notes': notes,
        'cases': results,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    for r in results:
        print('%s %-4s %-12s %s' % ('PASS' if r['status'] == 'pass' else 'FAIL',
                                    r['id'], r['group'], r['desc']))
        if r['status'] == 'fail':
            print('     %s' % r['detail'])
    print('-' * 72)
    for g, c in groups.items():
        print('%-12s %d/%d passed' % (g, c['passed'], c['total']))
    print('NAMING_TEST_%s %d/%d, failed %d' % (
        'PASS' if not failures else 'FAIL', passed, len(results), len(failures)))
    print('result -> %s' % OUT)
    return 0 if not failures else 1


if __name__ == '__main__':
    sys.exit(main())
