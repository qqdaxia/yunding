#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从缓存源重建 JJC 19.19.3 官方阵容表（44 行），并与 store/dim/dim_jjc_lineup.csv 逐字段对拍。

只读输入
--------
raw/jjc_19193/lineup_19193.json     44 套官方阵容（detail 是 JSON 字符串）
store/dim/dim_jjc_champion.csv      94 个可购名（仅作名称集合校验）
store/dim/dim_jjc_champion_cid.csv  115 个 1★ cid（cid -> name/traits 解析）
store/dim/dim_jjc_trait.csv         49 条羁绊（breakpoints / name）
store/dim/dim_jjc_item.csv          172 件装备（equip_id -> name）

说明：任务指定的名称级 dim_jjc_champion.csv 只有 94 个代表 cid，板面 95 个 cid 中有 3 个
（17555 / 17559 / 18560）不在该表内，无法单独完成 cid 解析；因此补充读取同目录的 cid 级
dim_jjc_champion_cid.csv 作为解析源。18575 在两张表中都不存在，按现有表口径跳过（不猜名）。

唯一输出
--------
state/lineup_rebuild_diff.json    44 行逐字段差异（重建值 vs 现有 dim 值）

不覆盖、不写入任何 store/dim 表。
运行：python3 src/build_jjc_lineup.py
"""
import collections
import csv
import hashlib
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw', 'jjc_19193')
DIM = os.path.join(ROOT, 'store', 'dim')
STATE = os.path.join(ROOT, 'state', 'lineup_rebuild_diff.json')

PATCH = '19.19.3'
FETCH_DATE = '2026-12-17'
LINEUP_URL = ('https://game.gtimg.cn/images/lol/act/jkzlkauto/json/lineupJson/'
              'm20/11/19/lineup_detail_total.json')
STALE_BEFORE = '2026-12-16'

INPUTS = [
    os.path.join(RAW, 'lineup_19193.json'),
    os.path.join(DIM, 'dim_jjc_champion.csv'),
    os.path.join(DIM, 'dim_jjc_champion_cid.csv'),
    os.path.join(DIM, 'dim_jjc_trait.csv'),
    os.path.join(DIM, 'dim_jjc_item.csv'),
]
DIM_TABLE = os.path.join(DIM, 'dim_jjc_lineup.csv')

# 对拍字段，顺序与现有 dim_jjc_lineup.csv 列一致（BOM 由 utf-8-sig 处理）
COLUMNS = ['game', 'lineup_id', 'name', 'quality', 'pop', 'units', 'carry',
           'core_equips', 'traits_active', 'text_vs_board_gap', 'star3', 'd_time',
           'early_info', 'rel_time', 'patch_check', 'source_url', 'fetch_date']


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def seq(s):
    return [x for x in str(s or '').split('|') if x]


def seqc(s):
    return [x for x in str(s or '').split(',') if x]


def norm(s):
    return re.sub(r'[\s/|&.]', '', s).lower()


def build_context():
    cid_rows = read_csv(os.path.join(DIM, 'dim_jjc_champion_cid.csv'))
    name_rows = read_csv(os.path.join(DIM, 'dim_jjc_champion.csv'))
    trait_rows = read_csv(os.path.join(DIM, 'dim_jjc_trait.csv'))
    item_rows = read_csv(os.path.join(DIM, 'dim_jjc_item.csv'))

    name_by_cid = {r['chess_id']: r['name'] for r in cid_rows}
    traits_by_cid = {r['chess_id']: r['traits'] for r in cid_rows}
    bp_by_name = {r['name']: [int(x) for x in seq(r['breakpoints'])] for r in trait_rows}
    equip_name = {r['equip_id']: r['name'] for r in item_rows}

    return {
        'name_by_cid': name_by_cid,
        'traits_by_cid': traits_by_cid,
        'bp_by_name': bp_by_name,
        'equip_name': equip_name,
        'champion_names': {r['name'] for r in name_rows},
        'needles': [(norm(n), n) for n in bp_by_name],
    }


def trait_counts(ctx, board):
    """按板面 cid 统计羁绊名计数（同名按出现次数累加）。"""
    cnt = collections.Counter()
    for b in board:
        for t in seq(ctx['traits_by_cid'].get(str(b['hero_id']), '')):
            if t and t != '0':
                cnt[t] += 1
    return cnt


def active_traits(ctx, cnt):
    """只保留达到最低档的羁绊；档位显示为'已达到的最高 breakpoint'，不是原始计数。"""
    act = []
    for name, c in cnt.items():
        br = ctx['bp_by_name'].get(name, [])
        reached = max([b for b in br if c >= b], default=None)
        if reached is not None:
            act.append((name, c, reached))
    act.sort(key=lambda x: (-x[2], -x[1]))
    return act


def text_vs_board_gap(ctx, line_name, cnt):
    """阵容名里宣称的羁绊 vs 板面基础计数：仅登记'基础计数 < 最低档'的缺口，不裁决。"""
    claimed = re.findall(r'(\d+)([\u4e00-\u9fa5A-Za-z/&.]{2,10})', line_name or '')
    gaps = []
    for c, tok in claimed:
        t2 = norm(tok)
        hit = None
        for nn, raw in ctx['needles']:
            if nn and (nn in t2 or (t2 in nn and len(t2) >= 2)):
                if hit is None or len(nn) > len(hit[0]):
                    hit = (nn, raw)
        if not hit:
            continue
        base = cnt.get(hit[1], 0)
        br = ctx['bp_by_name'].get(hit[1], [])
        if br and base < br[0]:
            gaps.append('%s%s(板面基础计数%d<最低档%d)' % (c, hit[1], base, br[0]))
    return '|'.join(gaps)


def rebuild_one(entry, ctx):
    detail = json.loads(entry['detail'])
    level_map = detail.get('levelMap') or {}
    pop = max((int(k) for k in level_map if level_map[k]), default=9)
    board = detail.get('hero_location') or []

    cnt = trait_counts(ctx, board)
    act = active_traits(ctx, cnt)

    units = [ctx['name_by_cid'][str(b['hero_id'])] for b in board
             if str(b['hero_id']) in ctx['name_by_cid']]
    carry_entry = next((b for b in board if b['is_carry_hero']), None)
    carry = ctx['name_by_cid'].get(str(carry_entry['hero_id']), '') if carry_entry else ''
    eqids = seqc(carry_entry['equipment_id']) if carry_entry else []
    eqnames = [ctx['equip_name'][x] for x in eqids if x in ctx['equip_name']]
    star3 = [ctx['name_by_cid'][x] for x in seqc(detail.get('level_3_heros'))
             if x in ctx['name_by_cid']]

    rel_time = entry['rel_time']
    return {
        'game': 'jjc',
        'lineup_id': str(entry['id']),
        'name': detail.get('line_name', ''),
        'quality': entry['quality'],
        'pop': str(pop),
        'units': '|'.join(units),
        'carry': carry,
        'core_equips': '|'.join(eqnames),
        'traits_active': ' / '.join('%s%d' % (a[0], a[2]) for a in act),
        'text_vs_board_gap': text_vs_board_gap(ctx, detail.get('line_name', ''), cnt),
        'star3': '|'.join(star3),
        'd_time': (detail.get('d_time') or '').replace('\n', ' '),
        'early_info': (detail.get('early_info') or '').replace('\n', ' '),
        'rel_time': rel_time,
        'patch_check': 'pre_19.19.3' if rel_time[:10] < STALE_BEFORE else 'current',
        'source_url': LINEUP_URL,
        'fetch_date': FETCH_DATE,
    }


def main():
    missing = [p for p in INPUTS + [DIM_TABLE] if not os.path.exists(p)]
    if missing:
        print('MISSING_INPUT: ' + ', '.join(os.path.relpath(p, ROOT) for p in missing),
              file=sys.stderr)
        print('未写入任何文件（不回退到其他路径）。', file=sys.stderr)
        return 2

    ctx = build_context()
    lineups = json.load(open(INPUTS[0], encoding='utf-8'))['lineup_list']
    lineups.sort(key=lambda x: int(x['id']))
    dim = {r['lineup_id']: r for r in read_csv(DIM_TABLE)}

    rebuilt = [rebuild_one(e, ctx) for e in lineups]
    field_match = {c: 0 for c in COLUMNS}
    diffs = []
    unresolved = set()
    unknown_units = set()
    for row in rebuilt:
        d = dim.get(row['lineup_id'])
        if d is None:
            diffs.append({'lineup_id': row['lineup_id'], 'field': '__row__',
                          'rebuilt': 'present', 'dim': 'missing'})
            continue
        for c in COLUMNS:
            if row[c] == d[c]:
                field_match[c] += 1
            else:
                diffs.append({'lineup_id': row['lineup_id'], 'field': c,
                              'rebuilt': row[c], 'dim': d[c]})
        for name in seq(row['units']):
            if name not in ctx['champion_names']:
                unknown_units.add(name)

    # 板面里存在但维表解析不到的 cid（按现有口径跳过）
    for e in lineups:
        detail = json.loads(e['detail'])
        for b in detail.get('hero_location') or []:
            if str(b['hero_id']) not in ctx['name_by_cid']:
                unresolved.add(str(b['hero_id']))

    extra_dim = sorted(set(dim) - {r['lineup_id'] for r in rebuilt})
    for lid in extra_dim:
        diffs.append({'lineup_id': lid, 'field': '__row__', 'rebuilt': 'missing', 'dim': 'present'})

    total = len(rebuilt)
    report = {
        'scope': 'JJC 19.19.3 官方阵容 44 行；从缓存源重建后与现有 dim_jjc_lineup.csv 逐字段对拍',
        'patch': PATCH,
        'lineup_snapshot_time': json.load(open(INPUTS[0], encoding='utf-8')).get('time', ''),
        'inputs': {os.path.relpath(p, ROOT): {'sha256': sha256(p), 'bytes': os.path.getsize(p)}
                   for p in INPUTS + [DIM_TABLE]},
        'resolver_note': ('cid 级解析用 dim_jjc_champion_cid.csv；名称级 dim_jjc_champion.csv '
                          '仅 94 个代表 cid，缺 17555/17559/18560。18575 两表皆无，按现有表口径跳过。'),
        'field_order': COLUMNS,
        'lineup_count': total,
        'field_match': field_match,
        'exact_rows': total - len({d['lineup_id'] for d in diffs}),
        'diff_count': len(diffs),
        'unresolved_cids': sorted(unresolved),
        'names_not_in_champion_dim': sorted(unknown_units),
        'diffs': diffs,
        'status': 'PASS' if not diffs else 'DIFF',
    }
    with open(STATE, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
        f.write('\n')

    print('JJC_LINEUP_REBUILD_%s rows=%d exact=%d diffs=%d fields=%s' % (
        report['status'], total, report['exact_rows'], len(diffs),
        ','.join('%s:%d' % (c, field_match[c]) for c in COLUMNS)))
    if diffs:
        for d in diffs[:20]:
            print('  DIFF', d)
    return 0 if not diffs else 1


if __name__ == '__main__':
    sys.exit(main())
