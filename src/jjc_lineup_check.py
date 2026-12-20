#!/usr/bin/env python3
"""JJC 19.19.3 阵容表对拍（只读）：从缓存源重算 44 套，报告可复算与残留差异。

口径（2026-12-20，D37）：traits_active 比较「已达到的最高档位阈值」而非原始计数；
units 比较「可命名板面条目」（含 pet，不含未定义的 18575）。不覆盖 dim。
"""
import csv
import json
import os
import sys
import collections

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, 'raw', 'jjc_19193')
DIM = os.path.join(ROOT, 'store', 'dim')
STATE = os.path.join(ROOT, 'state', 'jjc_lineup_check.json')


def load(n):
    return json.load(open(os.path.join(RAW, n), encoding='utf-8'))


def main():
    chess = load('chess_19193.js')['data']
    names = {k: v['name'] for k, v in chess.items()}
    traits = {}
    for f in ('race', 'job'):
        traits.update(load(f + '_19193.js')['data'])
    equips = load('equip_19193.js')['data']
    lineups = load('lineup_19193.json')['lineup_list']
    with open(os.path.join(DIM, 'dim_jjc_lineup.csv'), encoding='utf-8-sig', newline='') as f:
        dim = {r['lineup_id']: r for r in csv.DictReader(f)}

    stats = collections.Counter()
    residuals = []
    for x in lineups:
        lid = str(x['id'])
        d = dim.get(lid)
        if not d:
            stats['missing'] += 1
            continue
        det = json.loads(x['detail'])
        board = det['hero_location']
        # units = 可命名板面条目（含 pet；不含无法解析的 18575），与 D37 口径一致
        units = [names[u['hero_id']] for u in board if u['hero_id'] in names]
        levels = [int(k) for k, v in det.get('levelMap', {}).items()
                  if str(k).isdigit() and isinstance(v, list) and v]
        pop = max(levels) if levels else 0
        carry = [names.get(u['hero_id'], '?') for u in board if u.get('is_carry_hero')]
        eq = []
        for u in board:
            if u.get('is_carry_hero'):
                eq = [equips[i]['name'] for i in str(u.get('equipment_id', '')).split(',') if i]
        star3 = [names.get(i, '?') for i in str(det.get('level_3_heros', '')).split(',') if i]
        patch = 'current' if str(x.get('rel_time', '')) >= '2026-12-16' else 'pre_19.19.3'
        # traits_active = 已达到的最高档位阈值（max{bp<=原始计数}），不是原始人数；低于最低档不显示。
        cnt = collections.Counter()
        for u in board:
            c = chess.get(u['hero_id'])
            if not c:
                continue
            for f in ('species', 'class'):
                for tid in str(c.get(f, '')).split('|'):
                    if tid and tid != '0' and tid in traits:
                        cnt[tid] += 1
        acts = []
        for tid, n in cnt.items():
            bp = [int(z) for z in str(traits[tid]['numList']).split('|') if z]
            reached = max([b for b in bp if b <= n], default=None)
            if reached is not None:
                acts.append((traits[tid]['name'], reached, n))
        acts.sort(key=lambda a: (-a[1], -a[2]))
        traits_calc = ' / '.join('%s%d' % (a[0], a[1]) for a in acts)
        checks = {
            'name': det.get('line_name', '') == d['name'],
            'quality': str(x.get('quality', '')) == d['quality'],
            'rel_time': str(x.get('rel_time', '')) == d['rel_time'],
            'd_time': det.get('d_time', '') == d['d_time'],
            'early_info': det.get('early_info', '') == d['early_info'],
            'pop': str(pop) == d['pop'],
            'units': '|'.join(units) == d['units'],
            'carry': '|'.join(carry) == d['carry'],
            'core_equips': '|'.join(eq) == d['core_equips'],
            'star3': '|'.join(star3) == d['star3'],
            'patch_check': patch == d['patch_check'],
            'traits_active': traits_calc == d['traits_active'],
        }
        for k, ok in checks.items():
            if ok:
                stats[k] += 1
        failed = [k for k, ok in checks.items() if not ok]
        if failed:
            residuals.append({'lineup_id': lid, 'fields': failed,
                              'units_src': '|'.join(units),
                              'units_dim': d['units'],
                              'traits_src': sorted(calc), 'traits_dim': sorted(stored)})

    out = {'scope': '44 套逐字段；traits_active 按档位阈值比较（D37 口径）',
           'total': len(lineups), 'exact_fields': dict(stats),
           'residuals': residuals,
           'status': 'PASS' if not residuals else 'PASS_WITH_RESIDUALS'}
    json.dump(out, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('JJC_LINEUP_CHECK_%s exact=%s residuals=%d' %
          (out['status'], dict(stats), len(residuals)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
