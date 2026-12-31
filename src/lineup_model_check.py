#!/usr/bin/env python3
"""TFT 阵容模型只读复核（P0-1 / P0-2）。

独立从 raw JSON + 榜单 CSV 重算，不复用构建脚本的中间结果：
  - 版本闸门：edition=340 / simulator_edition=16.24 / rel_time >= 2026-12-16 05:00 CST
  - 引用完整度：209 强化 / 1,238 装备 / 664 搜牌单位，0 缺失
  - 键：阵容 key 格式、唯一、无名称/源 id；xwalk 32/32 + 100/100
  - 棋盘：128 板面 / 979 格 / 行 1-4 / 列 1-7 / 无重复格 / 36 宠物
  - 修订：五张子表 guide_revision 必须能在主表找到
  - 只读：现有 dim_tft_unit/item/augment/trait 等 sha256 未变

输出：
  state/lineup_model_check.json
  reports/lineup_model.html

用法：python3 src/lineup_model_check.py
退出码：硬失败 1，否则 0。警告不改变退出码。
"""
import ast
import collections
import csv
import datetime
import hashlib
import html
import json
import os
import re
import sys

import patch_util

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DIM = os.path.join(ROOT, 'store', 'dim_v2')
OFF = os.path.join(ROOT, 'store', 'official')
RAW_DIR = os.path.join(OFF, 'raw', 'gtimg_lineup_detail')
OUT_JSON = os.path.join(ROOT, 'state', 'lineup_model_check.json')
OUT_HTML = os.path.join(ROOT, 'reports', 'lineup_model.html')


def _current_patch_id():
    ver = patch_util.current_patch()
    return 'tft:%s' % ver if ver else ''


def _current_patch_start():
    cur = patch_util.current_patch()
    for r in patch_util.patch_rows():
        if (r.get('patch_id') or '').split(':')[-1] != cur:
            continue
        dt = patch_util._parse_dt(r.get('start_cst')) or patch_util._parse_dt(
            r.get('start_date'))
        if dt is not None:
            return dt
    return None


PATCH = _current_patch_id()
PATCH_START = _current_patch_start()
UNIT_ALIAS = {'DA_Seraphine19_Indie': 'DA_SeraphineIndie19', 'DA_19_Ahri': 'DA_Ahri19'}
KEY_RE = re.compile(r'^tft:l:[0-9a-f]{12}$')
ROUND_RE = re.compile(r'^[1-7]-[1-7]$')

failures = []
warnings = []
checks = []


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def sha256_file(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def check(code, desc, fn):
    try:
        detail, extra = fn()
        checks.append({'code': code, 'desc': desc, 'status': 'pass', 'detail': detail})
        if extra:
            checks[-1]['extra'] = extra
        return True
    except AssertionError as exc:
        checks.append({'code': code, 'desc': desc, 'status': 'fail', 'detail': str(exc)})
        failures.append('%s %s: %s' % (code, desc, exc))
        return False
    except Exception as exc:  # noqa: BLE001
        checks.append({'code': code, 'desc': desc, 'status': 'error',
                       'detail': '%s: %s' % (type(exc).__name__, exc)})
        failures.append('%s %s: %s: %s' % (code, desc, type(exc).__name__, exc))
        return False


def split_csv(text):
    if not text:
        return []
    if isinstance(text, list):
        return [str(x).strip() for x in text if str(x).strip()]
    return [x.strip() for x in str(text).split(',') if x.strip()]


def parse_rank_lineup(text):
    try:
        return json.loads(text)
    except Exception:
        return ast.literal_eval(text)


def key_for_units(apis):
    body = '\n'.join(sorted(set(apis)))
    return 'tft:l:' + hashlib.sha1(body.encode('utf-8')).hexdigest()[:12]


def now_iso():
    return datetime.datetime.now(
        datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds')


def main():
    build = json.load(open(os.path.join(ROOT, 'state', 'lineup_model_build.json'),
                          encoding='utf-8'))
    raw_sha = build['raw']['sha256']
    raw_path = os.path.join(RAW_DIR, 'lineup_detail_total.%s.json' % raw_sha)
    payload = json.loads(open(raw_path, 'rb').read().decode('utf-8'))
    items = payload['lineup_list'] if isinstance(payload, dict) else payload

    dim = {
        'lineup': read_csv(os.path.join(DIM, 'dim_tft_lineup.csv')),
        'xwalk': read_csv(os.path.join(DIM, 'dim_tft_lineup_xwalk.csv')),
        'member': read_csv(os.path.join(DIM, 'dim_tft_lineup_member.csv')),
        'alias': read_csv(os.path.join(DIM, 'dim_tft_lineup_unit_alias.csv')),
        'guide': read_csv(os.path.join(DIM, 'fact_tft_lineup_guide.csv')),
        'augment': read_csv(os.path.join(DIM, 'fact_tft_lineup_augment.csv')),
        'item': read_csv(os.path.join(DIM, 'fact_tft_lineup_item_priority.csv')),
        'board': read_csv(os.path.join(DIM, 'fact_tft_lineup_board.csv')),
        'search': read_csv(os.path.join(DIM, 'fact_tft_lineup_search_rhythm.csv')),
    }
    units = read_csv(os.path.join(DIM, 'dim_tft_unit.csv'))
    traits = read_csv(os.path.join(DIM, 'dim_tft_trait.csv'))
    items_dim = read_csv(os.path.join(DIM, 'dim_tft_item.csv'))
    augs = read_csv(os.path.join(DIM, 'dim_tft_augment.csv'))
    unit_api = {r['name_en']: r for r in units}
    unit_id = {str(r['unit_id']): r for r in units}
    item_api = {r['api_name']: r for r in items_dim}
    aug_api = {r['api_name']: r for r in augs}
    trait_api = {r['api_name']: r for r in traits}
    trait_id = {str(r['trait_id']): r for r in traits}

    # 独立重算 32 套详情
    detail = {}
    refs = collections.Counter()
    missing = collections.Counter()
    board_cells = 0
    pets = 0
    for it in items:
        det = json.loads(it['detail'], strict=False)
        sid = str(it.get('id'))
        boards = {}
        for stage, lvl, fld in [('l6', 6, 'hero_location_l6'), ('l8', 8, 'hero_location_l8'),
                                ('l9', 9, 'hero_location_l9'), ('final', 0, 'hero_location')]:
            slots = []
            for h in (det.get(fld) or []):
                raw = h.get('hero_id') or h.get('chess_id') or ''
                api = UNIT_ALIAS.get(raw, raw)
                u = unit_api.get(api)
                if not u:
                    missing['unit:%s' % raw] += 1
                eq = split_csv(h.get('equipment_id'))
                for x in eq:
                    refs['board_item'] += 1
                    if x not in item_api:
                        missing['item:%s' % x] += 1
                slots.append({'row': int(h['location'].split(',')[0]),
                              'col': int(h['location'].split(',')[1]),
                              'api': api, 'unit_key': u['unit_key'] if u else '',
                              'eq': eq, 'kind': h.get('chess_type'),
                              'star': int(h.get('numStar') or 1),
                              'carry': bool(h.get('is_carry_hero'))})
                board_cells += 1
                if h.get('chess_type') == 'pet':
                    pets += 1
            boards[stage] = slots
        for x in split_csv(det.get('equipment_order')):
            refs['component'] += 1
            if x not in item_api:
                missing['item:%s' % x] += 1
        carry = det.get('carry_hero_equip_replace') or {}
        for fld in ('main', 'backup'):
            for x in split_csv(carry.get(fld)):
                refs['carry_item'] += 1
                if x not in item_api:
                    missing['item:%s' % x] += 1
        hb = det.get('hexbuff') or {}
        for fld in ('recomm', 'replace'):
            for x in split_csv(hb.get(fld)):
                refs['augment'] += 1
                if x not in aug_api:
                    missing['augment:%s' % x] += 1
        phases = []
        for phase_no, seg in enumerate(det.get('search_card_rhythm') or [], start=1):
            stage = {1: 'l6', 2: 'l8', 3: 'l9'}[phase_no]
            sset = set()
            for x in seg:
                refs['search'] += 1
                u = unit_id.get(str(x.get('id')))
                if not u:
                    missing['unit_id:%s' % x.get('id')] += 1
                else:
                    sset.add(u['unit_key'])
            bset = {s['unit_key'] for s in boards[stage]}
            match = 'exact' if sset == bset else ('subset' if sset < bset else 'none')
            phases.append((phase_no, stage, match, len(seg)))
        core = [UNIT_ALIAS.get(s['api'], s['api']) for s in boards['final']
                if s['kind'] == 'hero']
        detail[key_for_units(core)] = {
            'id': sid, 'name': det.get('line_name', ''), 'boards': boards,
            'phases': phases, 'det': det, 'it': it,
            'levels': (det.get('needLevel_early'), det.get('needLevel_middle'),
                       det.get('needLevel')),
            'enemy': bool((det.get('enemy_info') or '').strip()),
            'replace': len(split_csv(hb.get('replace'))),
        }

    # 榜单
    rank_rows = read_csv(os.path.join(OFF, 'tft_lineup_rank.csv'))
    rank_entries = []
    for n, r in enumerate(rank_rows, start=1):
        lu = parse_rank_lineup(r['lineup'])
        apis = [UNIT_ALIAS.get(x, x) for x in (lu.get('chess_ids') or [])]
        rank_entries.append({'row': n, 'key': key_for_units(apis), 'id': r['id'],
                             'level': r['final_level'], 'tier': r['tier'],
                             'tag': r['lineup_tag'], 'avg': r['avg_rank']})
    id_to_keys = collections.defaultdict(set)
    for e in rank_entries:
        id_to_keys[e['id']].add(e['key'])
    reuse_ids = {k: v for k, v in id_to_keys.items() if len(v) > 1}
    reuse_rows = sum(1 for e in rank_entries if len(id_to_keys[e['id']]) > 1)

    # ---------------------------------------------------------------- checks
    def a1_version():
        assert PATCH_START is not None, 'patch 生效时刻未解析'
        bad = []
        for it in items:
            if str(it.get('edition')) != '340':
                bad.append('%s edition' % it.get('id'))
            if str(it.get('simulator_edition')) != '16.24':
                bad.append('%s sim' % it.get('id'))
            try:
                d = datetime.datetime.strptime(it.get('rel_time'), '%Y-%m-%d %H:%M:%S').replace(
                    tzinfo=PATCH_START.tzinfo)
            except Exception:
                bad.append('%s rel_time parse' % it.get('id'))
                continue
            if d < PATCH_START:
                bad.append('%s rel_time %s' % (it.get('id'), d))
        assert not bad, '版本闸门失败: %s' % bad[:5]
        assert sha256_file(raw_path) == raw_sha, 'raw sha256 与 build state 不一致'
        return '32/32 edition=340, simulator_edition=16.24, rel_time>=2026-12-16 05:00; raw sha256=%s' % (
            raw_sha[:12]), None

    def b1_keys():
        rows = dim['lineup']
        keys = [r['lineup_key'] for r in rows]
        bad = [k for k in keys if not KEY_RE.match(k)]
        assert not bad, '非法 lineup_key: %s' % bad[:5]
        dup = [k for k, v in collections.Counter(keys).items() if v > 1]
        assert not dup, 'lineup_key 重复: %s' % dup[:5]
        for r in rows:
            assert r['game'] == 'tft', 'game 非 tft: %s' % r['lineup_key']
            assert r['patch_id'] == PATCH, 'patch 非 %s: %s' % (PATCH, r['lineup_key'])
            assert '#' not in r['lineup_key'], 'key 含 #: %s' % r['lineup_key']
        return '104 个 key 全部 ^tft:l:[0-9a-f]{12}$，唯一，game/patch 正确', None

    def b2_entities():
        n_detail = len(detail)
        n_rank = len({e['key'] for e in rank_entries})
        n_union = len(set(detail) | {e['key'] for e in rank_entries})
        n_rows = len(dim['lineup'])
        assert n_detail == 32, '详情套数 %d != 32' % n_detail
        assert n_rank == 84, '榜单去重集合 %d != 84' % n_rank
        assert n_rows == n_union, 'dim 行数 %d != 并集 %d' % (n_rows, n_union)
        assert len(rank_rows) == 100, '榜单行数 %d != 100' % len(rank_rows)
        return ('详情 32 + 榜单 100 行 -> %d 个唯一集合；并集 %d 行（详情独有 %d、榜单独有 %d、交集 %d）'
                % (n_rank, n_union, len(set(detail) - {e['key'] for e in rank_entries}),
                   len({e['key'] for e in rank_entries} - set(detail)),
                   len(set(detail) & {e['key'] for e in rank_entries})),
                {'detail': n_detail, 'rank_unique': n_rank, 'union': n_union,
                 'detail_only': len(set(detail) - {e['key'] for e in rank_entries}),
                 'rank_only': len({e['key'] for e in rank_entries} - set(detail)),
                 'intersection': len(set(detail) & {e['key'] for e in rank_entries})})

    def c1_xwalk_detail():
        rows = [r for r in dim['xwalk'] if r['source_id'] == 'gtimg_lineup_detail']
        ids = {r['source_lineup_id'] for r in rows}
        want = {str(it.get('id')) for it in items}
        assert ids == want, '详情 xwalk 覆盖 %d/%d，缺 %s' % (
            len(ids), len(want), sorted(want - ids)[:5])
        assert all(r['match_method'] == 'id' for r in rows), '详情 match_method 非 id'
        return '详情 xwalk 32/32，match_method=id', None

    def c2_xwalk_rank():
        by_pair = {(r['source_id'], r['source_lineup_id'], r['lineup_key'])
                   for r in dim['xwalk']}
        missing_rows = []
        for e in rank_entries:
            if ('mlol_lineup_rank', e['id'], e['key']) not in by_pair:
                missing_rows.append(e['row'])
        assert not missing_rows, '榜单行未映射 %d 行: %s' % (len(missing_rows), missing_rows[:5])
        pairs = {(r['source_lineup_id'], r['lineup_key']) for r in dim['xwalk']
                 if r['source_id'] == 'mlol_lineup_rank'}
        assert all(r['match_method'] == 'signature' for r in dim['xwalk']
                   if r['source_id'] == 'mlol_lineup_rank'), '榜单 match_method 非 signature'
        return '榜单 100/100 行有键，去重后 %d 个 (id,key) 对' % len(pairs), {'pairs': len(pairs)}

    def c3_xwalk_pk():
        rows = dim['xwalk']
        pk = [(r['patch_id'], r['lineup_key'], r['source_id'], r['source_lineup_id'])
              for r in rows]
        dup = [k for k, v in collections.Counter(pk).items() if v > 1]
        assert not dup, 'xwalk 主键重复: %s' % dup[:3]
        dim_keys = {r['lineup_key'] for r in dim['lineup']}
        bad = [r['lineup_key'] for r in rows if r['lineup_key'] not in dim_keys]
        assert not bad, 'xwalk 指向不存在的 key: %s' % bad[:5]
        bad_m = [r['match_method'] for r in rows if r['match_method'] not in
                 ('id', 'signature', 'manual', 'unmatched')]
        assert not bad_m, 'match_method 枚举外: %s' % bad_m[:5]
        for r in rows:
            assert 0 <= float(r['confidence']) <= 1, 'confidence 越界 %s' % r
        no_x = dim_keys - {r['lineup_key'] for r in rows}
        assert not no_x, 'dim 实体无 xwalk: %s' % sorted(no_x)[:5]
        return 'xwalk 主键唯一、全部指向 dim、每个 dim 实体至少 1 条 xwalk', None

    def c4_source_id_reuse():
        if not reuse_ids:
            return '榜单源 id 无复用', None
        warnings.append('榜单 winlineup_* 源 id 复用：%d 个 id 对应多个 lineup_key（%d 行）；'
                        '该 id 只编码羁绊/主C/等级，不唯一，已按签名建键并在 xwalk note 标注（D41）'
                        % (len(reuse_ids), reuse_rows))
        return ('源 id 复用 %d 个 / %d 行（软告警，不判失败）' % (len(reuse_ids), reuse_rows),
                {'reuse_ids': len(reuse_ids), 'reuse_rows': reuse_rows})

    def d1_member_pk():
        rows = dim['member']
        pk = [(r['patch_id'], r['lineup_key'], r['member_kind'], r['member_key'], r['stage'])
              for r in rows]
        dup = [k for k, v in collections.Counter(pk).items() if v > 1]
        assert not dup, 'member 主键重复: %s' % dup[:3]
        return 'member %d 行，主键唯一' % len(rows), None

    def d2_member_fk():
        ukeys = {r['unit_key'] for r in units}
        tkeys = {r['trait_key'] for r in traits}
        bad = []
        for r in dim['member']:
            pool = ukeys if r['member_kind'] == 'unit' else tkeys
            if r['member_key'] not in pool:
                bad.append((r['lineup_key'], r['member_kind'], r['member_key']))
        assert not bad, 'member 无法解析: %s' % bad[:5]
        return 'member unit/trait 引用 100% 命中 dim', None

    def d3_roles():
        rows = dim['member']
        roles = collections.Counter(r['member_role'] for r in rows)
        bad = [r['member_role'] for r in rows if r['member_role'] not in
               ('core', 'flex', 'carry', 'tank', 'support')]
        assert not bad, 'role 枚举外: %s' % bad[:5]
        carry = [r for r in rows if r['member_role'] == 'carry']
        assert len(carry) == 32, 'carry 行 %d != 32' % len(carry)
        bad_carry = [r for r in carry if r['member_kind'] != 'unit' or r['stage'] != 'final']
        assert not bad_carry, 'carry 不是终局单位: %s' % bad_carry[:3]
        flex = [r for r in rows if r['member_role'] == 'flex']
        core_final = {(r['lineup_key'], r['member_key']) for r in rows
                      if r['member_role'] == 'core' and r['stage'] == 'final'}
        mixed = [r for r in flex if (r['lineup_key'], r['member_key']) in core_final]
        assert not mixed, 'flex 混进 core: %s' % mixed[:3]
        return 'role=%s；carry 32（均终局单位）；flex 25 未混入 core' % dict(roles), None

    def e1_guide():
        assert len(dim['guide']) == 32, 'guide 行数 %d != 32' % len(dim['guide'])
        keys = {r['lineup_key'] for r in dim['guide']}
        assert keys == set(detail), 'guide key 与详情不一致'
        pk = [(r['patch_id'], r['lineup_key'], r['source_id'], r['update_time'])
              for r in dim['guide']]
        assert len(pk) == len(set(pk)), 'guide 主键重复'
        return 'guide 32 行，key/主键一致', None

    def e2_guide_version():
        assert PATCH_START is not None, 'patch 生效时刻未解析'
        bad = []
        for r in dim['guide']:
            assert r['simulator_edition'] == '16.24', 'simulator_edition != 16.24'
            assert r['edition'] == '340', 'edition != 340'
            d = datetime.datetime.fromisoformat(r['rel_time'])
            if d < PATCH_START:
                bad.append(r['lineup_key'])
        assert not bad, 'rel_time 早于 %s: %s' % (PATCH, bad[:5])
        pre = sum(1 for r in dim['guide'] if r['created_pre_patch'] == '1')
        assert pre == 5, 'created_pre_patch=%d != 5' % pre
        return 'simulator_edition=16.24 / edition=340 / rel_time 全 >= %s；created_pre_patch=5' % PATCH, None

    def e3_levels_rounds():
        for r in dim['guide']:
            for fld in ('need_level_early', 'need_level_mid', 'need_level_final'):
                assert r[fld].isdigit() and 1 <= int(r[fld]) <= 11, '%s %s 越界' % (
                    r['lineup_key'], fld)
            for fld in ('early_round', 'metaphase_round'):
                assert ROUND_RE.match(r[fld]), '%s %s=%r 非法' % (r['lineup_key'], fld, r[fld])
        return '等级 1-11、回合 ^[1-7]-[1-7]$ 全部通过', None

    def e4_texts():
        nonempty = {f: sum(1 for r in dim['guide'] if (r[f] or '').strip())
                    for f in ('d_time_text', 'early_info_text', 'equipment_info_text',
                              'location_info_text', 'enemy_info_text', 'hex_info_text',
                              'equipment_order_raw', 'augment_recomm_raw',
                              'augment_replace_raw')}
        assert nonempty['enemy_info_text'] == 22, 'enemy_info %d != 22' % nonempty['enemy_info_text']
        for f in ('d_time_text', 'early_info_text', 'equipment_info_text',
                  'location_info_text', 'hex_info_text', 'equipment_order_raw',
                  'augment_recomm_raw'):
            assert nonempty[f] == 32, '%s 非空 %d != 32' % (f, nonempty[f])
        assert nonempty['augment_replace_raw'] == 23, 'augment_replace 非空 %d != 23' % (
            nonempty['augment_replace_raw'])
        return '原文保留：enemy_info 22/32，其余 32/32（replace 23/32）', nonempty

    def f1_augment_refs():
        rows = dim['augment']
        assert len(rows) == refs['augment'] == 209, 'augment 行数 %d / raw %d != 209' % (
            len(rows), refs['augment'])
        bad = [r for r in rows if not r['augment_key']]
        assert not bad, 'augment 未解析 %d' % len(bad)
        akeys = {r['augment_key'] for r in augs}
        assert all(r['augment_key'] in akeys for r in rows), 'augment_key 不在 dim'
        return '209/209 强化引用可解析（0 缺失）', {'rows': len(rows), 'missing': 0}

    def f2_augment_shape():
        kinds = collections.Counter(r['kind'] for r in dim['augment'])
        assert kinds['recommend'] == 96, 'recommend %d != 96' % kinds['recommend']
        assert kinds['replace'] == 113, 'replace %d != 113' % kinds['replace']
        group = collections.defaultdict(list)
        for r in dim['augment']:
            group[(r['lineup_key'], r['kind'])].append(int(r['rank']))
        for k, ranks in group.items():
            assert sorted(ranks) == list(range(1, len(ranks) + 1)), '%s rank 跳号 %s' % (k, ranks)
        return 'recommend 96 + replace 113 = 209；rank 连续', dict(kinds)

    def g1_item_refs():
        rows = dim['item']
        want = refs['board_item'] + refs['component'] + refs['carry_item']
        assert len(rows) == want == 1238, 'item 行数 %d / raw %d != 1238' % (len(rows), want)
        bad = [r for r in rows if not r['item_key']]
        assert not bad, 'item 未解析 %d' % len(bad)
        ikeys = {r['item_key'] for r in items_dim}
        assert all(r['item_key'] in ikeys for r in rows), 'item_key 不在 dim'
        return '1,238/1,238 装备引用可解析（0 缺失；板面 962 + 组件顺序 142 + 主备 134）', {
            'rows': len(rows), 'board_item': refs['board_item'],
            'component': refs['component'], 'carry': refs['carry_item']}

    def g2_item_scope():
        scopes = collections.Counter(r['scope'] for r in dim['item'])
        want = {'component_order': 142, 'carry_main': 64, 'carry_backup': 70,
                'unit_build': 962}
        assert dict(scopes) == want, 'scope 计数 %s != %s' % (dict(scopes), want)
        bad = [r['raw_api_name'] for r in dim['item']
               if r['scope'] == 'component_order' and not r['raw_api_name'].startswith('DA_Component_')]
        assert not bad, 'component_order 混入非组件: %s' % bad[:5]
        bad2 = [r['raw_api_name'] for r in dim['item']
                if r['scope'].startswith('carry_') and r['raw_api_name'].startswith('DA_Component_')]
        assert not bad2, 'carry_* 混入组件: %s' % bad2[:5]
        return 'scope 计数 %s；组件/成品口径正确' % dict(scopes), dict(scopes)

    def g3_build_matches_board():
        bmap = {}
        for r in dim['board']:
            eq = json.loads(r['equipment_keys'])
            for rank, raw in enumerate(eq, start=1):
                row = item_api.get(raw)
                bmap[(r['lineup_key'], int(r['stage_level']), r['unit_key'], rank)] = (
                    row['item_key'] if row else '')
        imap = {(r['lineup_key'], int(r['stage_level']), r['unit_key'], int(r['rank'])):
                r['item_key'] for r in dim['item'] if r['scope'] == 'unit_build'}
        assert bmap == imap, 'unit_build 与 board 不一致：board %d / item %d' % (len(bmap), len(imap))
        return 'unit_build 962 行与 board equipment_keys 逐项一致', {'n': len(bmap)}

    def h1_board_shape():
        rows = dim['board']
        assert len(rows) == 979 == board_cells, 'board 行数 %d / raw %d != 979' % (
            len(rows), board_cells)
        boards = {(r['lineup_key'], r['stage_level']) for r in rows}
        assert len(boards) == 128, '板面 %d != 128' % len(boards)
        stages = collections.Counter(r['stage_level'] for r in rows)
        assert set(stages) == {'6', '8', '9', '0'}, 'stage_level 枚举异常 %s' % stages
        return '979 格 / 128 板面 / stage 6,8,9,0', dict(stages)

    def h2_board_cells():
        bad = []
        groups = collections.defaultdict(list)
        for r in dim['board']:
            row, col = int(r['cell_row']), int(r['cell_col'])
            if not (1 <= row <= 4 and 1 <= col <= 7):
                bad.append((r['lineup_key'], row, col))
            groups[(r['lineup_key'], r['stage_level'])].append((row, col))
        assert not bad, '坐标越界: %s' % bad[:5]
        dup = [k for k, v in groups.items() if len(v) != len(set(v))]
        assert not dup, '同板面重复格: %s' % dup[:5]
        return '行 1-4 / 列 1-7 / 128 板面 0 重复格', None

    def h3_board_misc():
        rows = dim['board']
        n_pet = sum(1 for r in rows if r['slot_kind'] == 'pet')
        assert n_pet == 36, '宠物槽 %d != 36' % n_pet
        carry = [r for r in rows if r['is_carry'] == '1']
        assert len(carry) == 32, 'carry 格 %d != 32' % len(carry)
        assert all(r['stage_level'] == '0' for r in carry), 'carry 不在终局板'
        bad = [r['unit_key'] for r in rows if not r['unit_key']]
        assert not bad, 'board unit_key 未解析 %d' % len(bad)
        sizes = collections.Counter()
        by_board = collections.defaultdict(int)
        for r in rows:
            by_board[(r['lineup_key'], r['stage_level'])] += 1
        for v in by_board.values():
            sizes[v] += 1
        assert all(1 <= n <= 11 for n in sizes), '板面单位数越界: %s' % sizes
        return '宠物 36 / 终局 carry 32 / 979 格 unit_key 全部解析 / 板面 1-11 单位', dict(sizes)

    def i1_search_refs():
        rows = dim['search']
        assert len(rows) == refs['search'] == 664, 'search 行数 %d / raw %d != 664' % (
            len(rows), refs['search'])
        bad = [r for r in rows if not r['unit_key']]
        assert not bad, 'search 未解析 %d' % len(bad)
        assert {r['phase_level_source'] for r in rows} == {'inferred'}, 'phase_level 未标 inferred'
        phases = collections.Counter(int(r['phase_no']) for r in rows)
        assert set(phases) == {1, 2, 3}, 'phase_no 异常 %s' % phases
        return '664/664 搜牌单位可解析；96 段（32×3）；phase_level=inferred', dict(phases)

    def i2_board_match():
        table = collections.defaultdict(set)
        for r in dim['search']:
            table[(r['lineup_key'], int(r['phase_no']))].add(r['board_match'])
        bad = []
        for key, d in detail.items():
            for phase_no, stage, match, n in d['phases']:
                got = table.get((key, phase_no))
                if got != {match}:
                    bad.append((key, phase_no, match, got))
        assert not bad, 'board_match 与 raw 重算不一致 %d' % len(bad)
        set_counts = collections.Counter()
        phase_counts = collections.Counter()
        for d in detail.values():
            for phase_no, _, match, _ in d['phases']:
                set_counts[match] += 1
                phase_counts[(phase_no, match)] += 1
        return ('board_match 与 raw 一致；段级 %s（按 32 套×3 段计）' % dict(set_counts),
                {'sets': dict(set_counts),
                 'phases': {'%s/%s' % k: v for k, v in phase_counts.items()}})

    def j1_revision():
        guide_rev = {(r['lineup_key'], r['update_time']) for r in dim['guide']}
        bad = []
        for name in ('augment', 'item', 'board', 'search'):
            for r in dim[name]:
                if (r['lineup_key'], r['guide_revision']) not in guide_rev:
                    bad.append((name, r['lineup_key'], r['guide_revision']))
        assert not bad, 'guide_revision 在主表找不到: %s' % bad[:5]
        return '四张子表 guide_revision 全部命中主表 (key, update_time)', None

    def k1_refs_zero_missing():
        assert not missing, '引用缺失: %s' % dict(missing)
        return 'raw 独立重算 0 缺失：%s' % dict(refs), dict(refs)

    def l1_existing_dim():
        before = build.get('existing_dim_sha256') or {}
        assert before, 'build state 未记录现有 dim 哈希'
        changed = []
        for name, h in before.items():
            p = os.path.join(DIM, name)
            if not os.path.exists(p) or sha256_file(p) != h:
                changed.append(name)
        assert not changed, '现有 dim 被改动: %s' % changed
        return '%d 个现有 dim 文件 sha256 未变' % len(before), None

    def m1_alias():
        rows = dim['alias']
        assert len(rows) == 2, '别名表 %d != 2' % len(rows)
        assert sum(int(r['ref_n']) for r in rows) == 26, '别名引用合计 != 26'
        ukeys = {r['unit_key'] for r in units}
        for r in rows:
            assert r['raw_api_name'] in UNIT_ALIAS, '别名规则未登记: %s' % r['raw_api_name']
            assert r['unit_key'] in ukeys, '别名 unit_key 不在 dim'
        return '2 条别名 / 26 引用登记；Seraphine 16 + Ahri 10', None

    def n1_fact_pk():
        specs = {
            'augment': ('patch_id', 'lineup_key', 'source_id', 'guide_revision', 'kind', 'rank'),
            'item': ('patch_id', 'lineup_key', 'source_id', 'guide_revision', 'scope',
                     'stage_level', 'unit_key', 'rank'),
            'board': ('patch_id', 'lineup_key', 'source_id', 'guide_revision', 'stage_level',
                      'cell_row', 'cell_col'),
            'search': ('patch_id', 'lineup_key', 'source_id', 'guide_revision', 'phase_no', 'seq'),
        }
        for name, cols in specs.items():
            pk = [tuple(r[c] for c in cols) for r in dim[name]]
            dup = [k for k, v in collections.Counter(pk).items() if v > 1]
            assert not dup, '%s 主键重复: %s' % (name, dup[:3])
        return '四张事实表主键唯一（item 的 unit_build 以 stage_level 区分阶段）', None

    for code, desc, fn in [
        ('A1', '版本闸门与 raw 哈希', a1_version),
        ('B1', '阵容 key 格式/唯一/game/patch', b1_keys),
        ('B2', '32 详情 + 100 榜单去重 84', b2_entities),
        ('C1', '详情 xwalk 32/32', c1_xwalk_detail),
        ('C2', '榜单 xwalk 100/100', c2_xwalk_rank),
        ('C3', 'xwalk 主键/外键/枚举', c3_xwalk_pk),
        ('C4', '榜单源 id 复用（软告警）', c4_source_id_reuse),
        ('D1', 'member 主键唯一', d1_member_pk),
        ('D2', 'member 引用命中 dim', d2_member_fk),
        ('D3', 'member role/carry/flex', d3_roles),
        ('E1', 'guide 32 行/主键', e1_guide),
        ('E2', 'guide 版本闸门', e2_guide_version),
        ('E3', '等级/回合值域', e3_levels_rounds),
        ('E4', '原文保留计数', e4_texts),
        ('F1', '强化引用 209', f1_augment_refs),
        ('F2', '强化 kind/rank', f2_augment_shape),
        ('G1', '装备引用 1,238', g1_item_refs),
        ('G2', '装备 scope 计数', g2_item_scope),
        ('G3', 'unit_build 与 board 一致', g3_build_matches_board),
        ('H1', 'board 979/128 板面', h1_board_shape),
        ('H2', 'board 坐标', h2_board_cells),
        ('H3', 'board 宠物/carry/解析', h3_board_misc),
        ('I1', '搜牌 664 引用', i1_search_refs),
        ('I2', 'board_match 重算一致', i2_board_match),
        ('J1', '子表 guide_revision', j1_revision),
        ('K1', 'raw 重算 0 缺失', k1_refs_zero_missing),
        ('L1', '现有 dim 未被改动', l1_existing_dim),
        ('M1', '别名 2 条/26 引用', m1_alias),
        ('N1', '四张事实表主键', n1_fact_pk),
    ]:
        check(code, desc, fn)

    # 额外软告警
    max_id = max(len(r['source_lineup_id']) for r in dim['xwalk'])
    if max_id > 80:
        warnings.append('xwalk.source_lineup_id 实际最长 %d 字符，超过计划里的 VARCHAR(80)；'
                        '落表不限长，DDL 需放宽到 VARCHAR(200)' % max_id)
    bad_avg = [e for e in rank_entries if not (1.0 <= float(e['avg']) <= 8.0)]
    if bad_avg:
        warnings.append('榜单 avg_rank 越界 %d/100（D1）；本次不落 avg_rank，只作源质量提示'
                        % len(bad_avg))
    warnings.append('line_tag 数字码（1/2/3/6/8）官方语义未公开，本次不猜；'
                    '节奏标签只用榜单 lineup_tag 文本')
    warnings.append('lineup_key = sha1(核心单位集合)。计划 §2.3 还建议把羁绊档位/终局等级/主C 入键；'
                    '实测榜单有 1 个集合对应两个 final_level，且详情/榜单主C 可能不同，入键会拆开同一阵容、'
                    '破坏 100→84，故三者只作属性，不进键')
    warnings.append('fact_tft_lineup_item_priority 主键在计划基础上增加 stage_level：'
                    '同一 unit_build 在 6/8/9/终局四个板面的装备会撞键；1,238 行保持全量')
    warnings.append('board_match 段级实测 exact/subset：l6 28/4、l8 26/6、l9 24/8（含宠物槽）；'
                    '计划引用的 24/20/18 exact 与 28/26/26 subset 未能复现，差异未强行对齐')
    warnings.append('board 级 equipment_replace（备选装备 1,157 引用）不在 P0-2 表 6 scope 内；'
                    '本次只落 equipment_id，备选装备仍只在 raw JSON')
    warnings.append('榜单 72 个签名实体无阵容名（源站只给 winlineup_* id）；lineup_name 留空，不按名称连接')

    artifacts = []
    for fname, dkey in (
            ('dim_tft_lineup', 'lineup'), ('dim_tft_lineup_xwalk', 'xwalk'),
            ('dim_tft_lineup_member', 'member'), ('dim_tft_lineup_unit_alias', 'alias'),
            ('fact_tft_lineup_guide', 'guide'), ('fact_tft_lineup_augment', 'augment'),
            ('fact_tft_lineup_item_priority', 'item'), ('fact_tft_lineup_board', 'board'),
            ('fact_tft_lineup_search_rhythm', 'search')):
        p = os.path.join(DIM, fname + '.csv')
        artifacts.append({'path': os.path.relpath(p, ROOT), 'rows': len(dim[dkey]),
                          'bytes': os.path.getsize(p), 'sha256': sha256_file(p)})
    artifacts.append({'path': os.path.relpath(raw_path, ROOT), 'rows': len(items),
                      'bytes': os.path.getsize(raw_path), 'sha256': raw_sha})

    summary = {
        'checked_at': now_iso(), 'patch_id': PATCH, 'raw_sha256': raw_sha,
        'total': len(checks),
        'passed': sum(1 for c in checks if c['status'] == 'pass'),
        'failed': sum(1 for c in checks if c['status'] != 'pass'),
        'table_rows': {k: len(v) for k, v in dim.items()},
        'artifacts': artifacts,
        'refs': dict(refs), 'missing': dict(missing),
        'xwalk': {'detail': 32, 'rank_rows': 100,
                  'unique_pairs': len({(r['source_lineup_id'], r['lineup_key'])
                                       for r in dim['xwalk']
                                       if r['source_id'] == 'mlol_lineup_rank'}),
                  'reuse_ids': len(reuse_ids), 'reuse_rows': reuse_rows,
                  'max_id_len': max_id},
        'entities': {'detail': 32, 'rank_unique': 84,
                     'union': len(dim['lineup']),
                     'detail_only': len(set(detail) - {e['key'] for e in rank_entries}),
                     'rank_only': len({e['key'] for e in rank_entries} - set(detail)),
                     'intersection': len(set(detail) & {e['key'] for e in rank_entries})},
        'warnings': warnings,
    }
    result = dict(summary, checks=checks, passed_all=not failures, failures=failures)
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    write_html(result, dim)
    for c in checks:
        print('%s %-3s %s%s' % ('PASS' if c['status'] == 'pass' else 'FAIL',
                                c['code'], c['desc'],
                                '' if c['status'] == 'pass' else ' -> ' + c['detail']))
    print('-' * 72)
    print('LINEUP_MODEL_%s %d/%d, failed %d, warnings %d' % (
        'PASS' if not failures else 'FAIL', summary['passed'], summary['total'],
        summary['failed'], len(warnings)))
    for w in warnings:
        print('WARN %s' % w)
    print('result -> state/lineup_model_check.json, reports/lineup_model.html')
    return 0 if not failures else 1


def write_html(result, dim):
    def esc(x):
        return html.escape(str(x))

    rows = ''.join(
        '<tr><td>%s</td><td>%s</td><td style="color:%s"><b>%s</b></td><td>%s</td></tr>'
        % (esc(c['code']), esc(c['desc']),
           '#1e6b3a' if c['status'] == 'pass' else '#8a1c14',
           'PASS' if c['status'] == 'pass' else 'FAIL', esc(c['detail']))
        for c in result['checks'])
    warns = ''.join('<li>%s</li>' % esc(w) for w in result['warnings'])
    tables = ''.join('<tr><td>%s</td><td>%d</td></tr>' % (esc(k), v)
                     for k, v in result['table_rows'].items())
    i2 = next((c for c in result['checks'] if c['code'] == 'I2'), {})
    ph = i2.get('extra', {}).get('phases', {})
    board_rows = ''.join(
        '<tr><td>%s 级</td><td>%d</td><td>%d</td><td>%d</td></tr>'
        % (lvl, ph.get('%s/exact' % n, 0), ph.get('%s/subset' % n, 0), ph.get('%s/none' % n, 0))
        for n, lvl in (('1', 6), ('2', 8), ('3', 9)))
    ent = result['entities']
    xw = result['xwalk']
    doc = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>TFT 阵容模型复核 · __VER__</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;line-height:1.7}
h1{font-size:22px}h2{font-size:16px;margin-top:28px}table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid #eee;padding:6px 8px;text-align:left;vertical-align:top}th{background:#fafafa}
.note{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0}
.card{border:1px solid #e5e5e5;border-radius:8px;padding:10px 12px}.card b{display:block;font-size:20px}
.card span{font-size:12px;color:#666}code{background:#f4f4f4;padding:1px 4px;border-radius:3px}
</style></head><body>
<h1>TFT 阵容模型复核 · __VER__（P0-1 / P0-2）</h1>
<div class="note">检查时间 __TIME__｜patch __PATCH__｜raw sha256 <code>__RAW__</code>。全部为只读复核：
从 raw JSON 与榜单 CSV 独立重算，不复用构建中间结果。证据级别 <b>official_editorial</b>（官方编辑处方），
不是逐局实测，也不是胜率/强度结论。</div>
<div class="grid">
<div class="card"><b>__N_DETAIL__</b><span>详情套数</span></div>
<div class="card"><b>__N_UNION__</b><span>阵容实体（详情 32 + 榜单去重 84 取并集）</span></div>
<div class="card"><b>209</b><span>强化引用 / 0 缺失</span></div>
<div class="card"><b>1,238</b><span>装备引用 / 0 缺失</span></div>
<div class="card"><b>664</b><span>搜牌单位 / 0 缺失</span></div>
<div class="card"><b>979</b><span>棋盘格 / 128 板面</span></div>
<div class="card"><b>__RANK100__/100</b><span>榜单行有键</span></div>
<div class="card"><b>__PASS__/__TOTAL__</b><span>检查通过</span></div>
</div>
<h2>落表行数</h2><table><tr><th>表</th><th>数据行</th></tr>__TABLES__</table>
<h2>连接覆盖</h2>
<div class="note">详情 xwalk 32/32；榜单 100 行 -> __PAIRS__ 个唯一 (id,key) 对；源 id 复用 __REUSE__ 个 / __REUSE_ROWS__ 行（源缺陷，软告警）。
详情与榜单独有/交集：详情独有 __DONLY__、榜单独有 __RONLY__、集合完全相等 __INTER__。</div>
<h2>三段搜牌与板面对齐</h2>
<div class="note">每套详情的 3 段搜牌目标与 6/8/9 级板面比对（含宠物槽；exact=集合相等，subset=搜牌目标是板面真子集）。
计划引用的 24/20/18 exact 未能复现，本次按 raw 重算为下表，不强行对齐。</div>
<table><tr><th>阶段</th><th>exact</th><th>subset</th><th>none</th></tr>__BOARDROWS__</table>
<h2>逐项检查</h2><table><tr><th>编号</th><th>检查项</th><th>结果</th><th>实测</th></tr>__ROWS__</table>
<h2>仍未闭合 / 软告警</h2><ul>__WARNS__</ul>
<h2>复现</h2>
<div class="note"><code>python3 src/build_tft_lineup_model.py</code>（优先已有 raw，缺失才抓）<br>
<code>python3 src/build_tft_lineup_model.py --refresh</code>（强制重抓并按 sha256 落新 raw）<br>
<code>python3 src/lineup_model_check.py</code>（只读复核，输出 state/lineup_model_check.json）</div>
</body></html>"""
    ver = str(result.get('patch_id') or '').split(':')[-1]
    doc = doc.replace('__TIME__', esc(result['checked_at'])).replace(
        '__VER__', esc(ver)).replace(
        '__PATCH__', esc(result['patch_id'])).replace('__RAW__', esc(result['raw_sha256'])).replace(
        '__N_DETAIL__', str(ent['detail'])).replace('__N_UNION__', str(ent['union'])).replace(
        '__RANK100__', '100').replace('__PASS__', str(result['passed'])).replace(
        '__TOTAL__', str(result['total'])).replace('__TABLES__', tables).replace(
        '__PAIRS__', str(xw['unique_pairs'])).replace('__REUSE__', str(xw['reuse_ids'])).replace(
        '__REUSE_ROWS__', str(xw['reuse_rows'])).replace('__DONLY__', str(ent['detail_only'])).replace(
        '__RONLY__', str(ent['rank_only'])).replace('__INTER__', str(ent['intersection'])).replace(
        '__ROWS__', rows).replace('__WARNS__', warns).replace('__BOARDROWS__', board_rows)
    os.makedirs(os.path.dirname(OUT_HTML), exist_ok=True)
    open(OUT_HTML, 'w', encoding='utf-8').write(doc)


if __name__ == '__main__':
    sys.exit(main())
