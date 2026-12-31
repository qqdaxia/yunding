# -*- coding: utf-8 -*-
"""CDragon Set19 强化对账：CDragon TFTSet19 augments vs 团队 dim_tft_augment（只读，不改数）。

用法:
    python3 src/reconcile_augments_cdragon.py            # 无缓存则联网抓取并落缓存
    python3 src/reconcile_augments_cdragon.py --refetch  # 强制重抓

输出：
    store/wiki/cdragon_tft_set19_augments.json   抓取快照（含源 URL / 抓取时间 / 全文件 sha256）
    state/cdragon_augment_reconcile.json         逐条对账结果
    state/cdragon_augment_reconcile.md           人读证据
"""
import argparse
import collections
import csv
import datetime
import hashlib
import json
import os
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
URL = 'https://raw.communitydragon.org/latest/cdragon/tft/zh_cn.json'
CACHE = os.path.join(ROOT, 'store', 'wiki', 'cdragon_tft_set19_augments.json')
TEAM = os.path.join(ROOT, 'store', 'dim_v2', 'dim_tft_augment.csv')
MUTATOR = 'TFTSet19'
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/158.0.0.0 Safari/537.36'}


def cst():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds')


def fetch(team_names):
    req = urllib.request.Request(URL, headers=UA)
    raw = urllib.request.urlopen(req, timeout=120).read()
    d = json.loads(raw.decode('utf-8'))
    s = [x for x in d['setData'] if x.get('mutator') == MUTATOR][0]
    lst = s['augments']
    uniq = set(lst)
    detail = {}
    name_idx = collections.defaultdict(list)
    for it in d['items']:
        a = it.get('apiName')
        if a in uniq:
            detail[a] = {'name': it.get('name'), 'tier': it.get('tier'), 'isAugment': it.get('isAugment'),
                         'id': it.get('id')}
        # 同名条目索引：只留团队表出现过的名字，控制体积
        if it.get('name') in team_names:
            name_idx[it['name']].append({'apiName': a, 'isAugment': it.get('isAugment'),
                                         'tags': it.get('tags') or []})
    return {
        'source_url': URL,
        'fetched_at': cst(),
        'file_sha256': hashlib.sha256(raw).hexdigest(),
        'file_bytes': len(raw),
        'mutator': MUTATOR,
        'set_name': s.get('name'),
        'augment_list': lst,
        'augment_detail': detail,
        'name_index_for_team_names': dict(name_idx),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--refetch', action='store_true')
    a = ap.parse_args()

    team_rows = list(csv.DictReader(open(TEAM, encoding='utf-8-sig')))
    team = {r['api_name']: r for r in team_rows}
    team_names = {r['name'] for r in team_rows}

    if a.refetch or not os.path.exists(CACHE):
        snap = fetch(team_names)
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        json.dump(snap, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    else:
        snap = json.load(open(CACHE, encoding='utf-8'))

    lst = snap['augment_list']
    det = snap['augment_detail']
    cd_uniq = set(lst)
    dup = {k: v for k, v in collections.Counter(lst).items() if v > 1}
    cd_name = {a: det[a]['name'] for a in cd_uniq if a in det}
    name_to_cd = collections.defaultdict(list)
    for api, n in cd_name.items():
        name_to_cd[n].append(api)

    team_only = sorted(set(team) - cd_uniq)
    cd_only = sorted(cd_uniq - set(team))
    matched = sorted(set(team) & cd_uniq)

    # 改名对：同名且同档位（团队 tier 1/2/3 对应 Silver/Gold/Prismatic）
    tier_map = {'1': 'Silver', '2': 'Gold', '3': 'Prismatic'}
    rename_pairs, t_left, c_left = [], [], list(cd_only)
    for api in team_only:
        r = team[api]
        cand = name_to_cd.get(r['name'], [])
        hit = None
        for c in cand:
            if c in c_left and (det.get(c) or {}).get('tier') == tier_map.get(r['tier'], ''):
                hit = c
                break
        if hit:
            c_left.remove(hit)
            rename_pairs.append({'team_api': api, 'team_id': r['augment_id'], 'name': r['name'],
                                 'team_tier': r['tier'], 'cd_api': hit, 'cd_tier': det[hit]['tier']})
        else:
            t_left.append(api)
    cd_left = sorted(c_left)

    # 未配对的团队条目分三类：① CDragon 用重复 apiName 条目承载（未单列名字）② CDragon 归为装备条目 ③ 真缺
    idx = snap['name_index_for_team_names']
    team_unmatched, dup_covered = [], []
    for api in t_left:
        r = team[api]
        base = None
        for i in range(len(api) - 1, 0, -1):
            p = api[:i]
            if p in dup and p != api:
                base = p
                break
        if base:
            dup_covered.append({'team_api': api, 'team_id': r['augment_id'], 'name': r['name'],
                                'team_tier': r['tier'], 'cd_dup_apiname': base,
                                'cd_dup_entries': dup[base]})
            continue
        same = [x for x in idx.get(r['name'], []) if not x['isAugment']]
        team_unmatched.append({
            'team_api': api, 'team_id': r['augment_id'], 'name': r['name'], 'team_tier': r['tier'],
            'cdragon_same_name_entries': same,
            'class': 'cdragon_as_item' if same else 'absent_in_cdragon',
        })
    cd_unmatched = [{'cd_api': api, 'name': cd_name.get(api), 'cd_tier': (det.get(api) or {}).get('tier'),
                     'is_in_team': False} for api in cd_left]

    out = {
        'reconcile': 'cdragon_set19_augments_vs_dim_tft_augment',
        'generated_at': cst(),
        'cdragon': {'source_url': snap['source_url'], 'fetched_at': snap['fetched_at'],
                    'file_sha256': snap['file_sha256'], 'mutator': snap['mutator'],
                    'augments_list_len': len(lst), 'augments_unique_apiname': len(cd_uniq),
                    'duplicate_entries': dup, 'entries_without_detail': sorted(cd_uniq - set(det))},
        'team': {'file': 'store/dim_v2/dim_tft_augment.csv', 'rows': len(team_rows),
                 'unique_apiname': len(team), 'unique_name': len({r['name'] for r in team_rows}),
                 'src_url': team_rows[0]['src_url'], 'src_version': team_rows[0]['src_version'],
                 'src_season': team_rows[0]['src_season'], 'ingested_at': team_rows[0]['ingested_at']},
        'counts': {'matched_apiname': len(matched), 'team_only_apiname': len(team_only),
                   'cdragon_only_apiname': len(cd_only), 'rename_pairs': len(rename_pairs),
                   'team_only_after_rename': len(t_left),
                   'cdragon_dup_covered': len(dup_covered),
                   'team_only_absent_or_item': len(team_unmatched),
                   'cdragon_only_after_rename': len(cd_left),
                   'name_intersection': len(team_names & set(cd_name.values()))},
        'rename_pairs': rename_pairs,
        'rename_note': '同名同档位组内不唯一（盲盒/盲盒II 各 3/2 条同档），组内配对仅示意，不得据此定 id 映射',
        'cdragon_dup_covered': dup_covered,
        'team_only_unmatched': team_unmatched,
        'cdragon_only_unmatched': cd_unmatched,
        'verdict': ('NO_SIMPLE_TWO_ROW_GAP' if (len(team_only) != 2 and len(cd_only) != 2) else 'TWO_ROW_GAP'),
    }
    dst = os.path.join(ROOT, 'state', 'cdragon_augment_reconcile.json')
    json.dump(out, open(dst, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('CDRAGON_RECONCILE', out['verdict'], 'list', len(lst), 'uniq', len(cd_uniq),
          '| matched', len(matched), '| team_only', len(team_only), '| cd_only', len(cd_only),
          '| rename', len(rename_pairs), '| team_unmatched', len(t_left), '| cd_unmatched', len(cd_left),
          '| ->', os.path.relpath(dst, ROOT))


if __name__ == '__main__':
    main()
