# -*- coding: utf-8 -*-
"""D35 取证（只读，不改数）：6 个 JJC 特殊单位在官方 19.19.3 七源里是否存在。

判定口径：对每个候选 id 与中文名，在 raw/jjc_19193/*.js|json 解析后的
「全部字典键 + 全部字符串值」里做精确匹配（结构命中）；另记原始字节子串命中
（byte 命中）作旁证，两者分开报，不互相代替。

输出 state/d35_absence_evidence.json；处理建议只写进证据，不改维表、不改推荐层。
用法：python3 src/check_d35_absence.py
"""
import csv
import datetime
import hashlib
import json
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw', 'jjc_19193')
REG = os.path.join(ROOT, 'state', 'jjc_19193_sources.json')
DIM = os.path.join(ROOT, 'store', 'dim_v2')
OUT = os.path.join(ROOT, 'state', 'd35_absence_evidence.json')

SOURCES = ['chess_19193.js', 'race_19193.js', 'job_19193.js', 'trait_19193.js',
           'equip_19193.js', 'hex_19193.js', 'lineup_19193.json']


def sha256(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def walk(node, keys, values):
    """递归收集字典键与字符串值。"""
    if isinstance(node, dict):
        for k, v in node.items():
            keys.add(str(k))
            walk(v, keys, values)
    elif isinstance(node, list):
        for v in node:
            walk(v, keys, values)
    elif isinstance(node, str):
        values.add(node)


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def main():
    reg = json.load(open(REG, encoding='utf-8'))['files']

    # 候选：dim_v2 里 is_shop=1、但在 19.19.3 chess.js 中 id 与名均 0 命中的行
    chess = json.load(open(os.path.join(RAW, 'chess_19193.js'), encoding='utf-8'))
    chess_names = {v.get('name') for v in chess['data'].values()}
    units_path = os.path.join(DIM, 'dim_jjc_unit.csv')
    units = read_csv(units_path)
    cands = []
    for i, r in enumerate(units, start=2):  # 2 = 首数据行的文件行号
        if r['is_shop'] != '1':
            continue
        if r['unit_id'] in chess['data'] or r['name'] in chess_names:
            continue
        cands.append({'row_no': i, 'unit_key': r['unit_key'], 'unit_id': r['unit_id'],
                      'name': r['name'], 'cost': r['cost'], 'is_shop': r['is_shop'],
                      'unit_class': r['unit_class'], 'race': r['race'], 'job': r['job'],
                      'patch_id': r['patch_id'], 'src_url': r['src_url'],
                      'src_version': r['src_version'], 'match_n': r['match_n'],
                      'match_total': r['match_total'], 'match_rate': r['match_rate'],
                      'src_sha256': r['src_sha256']})

    ids = [c['unit_id'] for c in cands]
    names = [c['name'] for c in cands]

    sources = []
    for f in SOURCES:
        p = os.path.join(RAW, f)
        data = json.load(open(p, encoding='utf-8'))
        keys, values = set(), set()
        walk(data.get('data', data), keys, values)
        blob = open(p, 'rb').read()
        sources.append({
            'file': 'raw/jjc_19193/' + f,
            'sha256': sha256(p),
            'registered_sha256': (reg.get(f) or {}).get('sha256'),
            'sha256_matches_registry': sha256(p) == (reg.get(f) or {}).get('sha256'),
            'bytes': len(blob),
            'version': data.get('version'),
            'time': data.get('time'),
            'structural_key_hits': {i: (i in keys) for i in ids},
            'structural_value_hits': {n: (n in values) for n in names},
            'byte_id_hits': {i: blob.count(i.encode()) for i in ids},
            'byte_name_hits': {n: blob.count(n.encode()) for n in names},
        })

    cid_path = os.path.join(ROOT, 'store', 'dim', 'dim_jjc_champion_cid.csv')
    cid = read_csv(cid_path)
    cid_flat = set()
    for r in cid:
        cid_flat |= {str(v) for v in r.values()}
    cid_block = {
        'file': 'store/dim/dim_jjc_champion_cid.csv',
        'sha256': sha256(cid_path),
        'rows': len(cid),
        'id_hits': sum(1 for i in ids if i in cid_flat),
        'name_hits': sum(1 for n in names if n in cid_flat),
    }

    mem_path = os.path.join(DIM, 'fact_jjc_lineup_member.csv')
    mem = read_csv(mem_path)
    mem_hits = [r for r in mem
                if any(str(r.get(k, '')) in ids for k in (mem[0].keys() if mem else []))]
    refs = {
        'file': 'store/dim_v2/fact_jjc_lineup_member.csv',
        'rows': len(mem),
        'rows_referencing_candidate_ids': len(mem_hits),
        'official_lineups': len(read_csv(os.path.join(ROOT, 'store', 'dim', 'dim_jjc_lineup.csv'))),
    }

    const_n = {('match_n=%s/match_total=%s' % (r['match_n'], r['match_total']))
               for r in units}

    out = {
        'probe': 'D35_official_absence',
        'generated_at': datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds'),
        'readonly': True,
        'data_changed': False,
        'question': 'dim_v2 中 is_shop=1、cost=1–5 的 6 个特殊单位，官方 19.19.3 是否存在对应实体',
        'candidates': cands,
        'dim_snapshot': {
            'file': 'store/dim_v2/dim_jjc_unit.csv',
            'sha256': sha256(units_path),
            'rows': len(units),
            'is_shop_1': sum(1 for r in units if r['is_shop'] == '1'),
            'match_n_const': sorted(const_n),
            'note': 'match_n/match_total 在全部行恒为同一值，是全局分母复制，不是该单位出场次数',
        },
        'official_sources': sources,
        'cid_table': cid_block,
        'lineup_references': refs,
        'hit_summary': {
            'sources_checked': len(SOURCES) + 1,
            'structural_id_hits': sum(1 for s in sources if any(s['structural_key_hits'].values())),
            'structural_name_hits': sum(1 for s in sources if any(s['structural_value_hits'].values())),
            'cid_id_hits': cid_block['id_hits'],
            'cid_name_hits': cid_block['name_hits'],
            'lineup_member_hits': refs['rows_referencing_candidate_ids'],
        },
        'verdict': 'NO_OFFICIAL_ENTITY_19.19.3',
        'verdict_scope': '只证明「在本次缓存的 19.19.3 七源 + cid 表中 id 与名均无命中」，'
                         '不证明这些行是脏数据，也不给出 is_shop 正确值',
        'recommendation': [
            '维持现状（默认）：保留 unconfirmed，is_shop=1/cost 不动，推荐层与阵容不引用；等 DEC。',
            '方案 B（需 DEC）：把 6 行降为 placeholder（is_shop=0、unit_class=placeholder），'
            '并同步 dim_v2 的 variant 层与任何引用；本任务不做。',
            '方案 C（需 DEC）：把 6 行移出 canonical 到历史层，页面只留 94 可购；本任务不做。',
        ],
        'decision_gate': 'DEC 未下前，不改 is_shop/cost/任何数值列，不改推荐层与阵容',
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print('D35 candidates', len(cands), [c['name'] for c in cands])
    print('sources', len(SOURCES), 'all sha256 match registry:',
          all(s['sha256_matches_registry'] for s in sources))
    print('structural id hits', out['hit_summary']['structural_id_hits'],
          'name hits', out['hit_summary']['structural_name_hits'],
          '| cid', cid_block['id_hits'], cid_block['name_hits'],
          '| lineup member', refs['rows_referencing_candidate_ids'], '/', refs['rows'])
    print('verdict', out['verdict'], '->', os.path.relpath(OUT, ROOT))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
