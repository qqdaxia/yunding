# -*- coding: utf-8 -*-
"""C1：对已入库对局的 raw 原始响应体做 augment 字面核验（只读，不改数据）。

用法:
    python3 src/check_augment_raw.py                 # 抽 20 局（固定种子）+ 全语料扫描
    python3 src/check_augment_raw.py --sample 20 --seed 20270101

判定：抽样的 20 个原始响应体 grep -i augment 命中数 == 0 → “match-v1 不返回强化”闭环；
非 0 → 记录命中位置，交由解析层定位漏字段。输出 state/c1_augment_raw_probe.json。
"""
import argparse
import glob
import hashlib
import json
import os
import random
import re
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
HITS = re.compile(rb'augment', re.I)


def build_raw_index():
    """match_id -> 原始响应文件。三源：matches(按 metadata)、matches_riot(按文件名)、incremental 分区(按 metadata)。"""
    idx, dup = {}, Counter()
    for p in glob.glob(os.path.join(ROOT, 'raw', 'matches', '*.json')):
        try:
            mid = json.load(open(p, encoding='utf-8'))['metadata']['match_id']
        except Exception:
            continue
        if mid in idx:
            dup[mid] += 1
            continue
        idx[mid] = p
    for p in glob.glob(os.path.join(ROOT, 'raw', 'matches_riot', '*.json')):
        mid = os.path.basename(p)[:-5]
        idx.setdefault(mid, p)
    for p in glob.glob(os.path.join(ROOT, 'raw', 'incremental', 'dt=*', 'hour=*', '*.json')):
        try:
            mid = json.load(open(p, encoding='utf-8'))['metadata']['match_id']
        except Exception:
            continue
        idx.setdefault(mid, p)
    return idx, dup


def scan(path):
    raw = open(path, 'rb').read()
    n = len(HITS.findall(raw))
    keys = set()
    try:
        d = json.loads(raw.decode('utf-8'))
        for p in (d.get('info') or {}).get('participants') or []:
            keys |= set(p.keys())
    except Exception:
        pass
    return raw, n, keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sample', type=int, default=20)
    ap.add_argument('--seed', type=int, default=20270101)
    a = ap.parse_args()

    sl = json.load(open(os.path.join(ROOT, 'eval', 'slice.json'), encoding='utf-8'))
    slice_ids = [str(x) for x in sl['match_ids']]
    idx, dup = build_raw_index()
    # 用裸数字 id 对齐带前缀的 raw 键
    by_short = {}
    for mid, p in idx.items():
        by_short.setdefault(mid.split('_', 1)[-1], (mid, p))
    resolved = [(sid, by_short[sid]) for sid in slice_ids if sid in by_short]
    unresolved = [sid for sid in slice_ids if sid not in by_short]

    rnd = random.Random(a.seed)
    pick = rnd.sample(sorted(resolved), min(a.sample, len(resolved)))

    rows, hits_total, key_union = [], 0, set()
    for sid, (mid, p) in pick:
        raw, n, keys = scan(p)
        hits_total += n
        key_union |= keys
        rows.append({
            'slice_match_id': sid,
            'raw_match_id': mid,
            'raw_path': os.path.relpath(p, ROOT),
            'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest(),
            'augment_hits': n,
        })

    # 全语料扫描（额外证据：不止抽样）
    corpus_files = sorted(set(idx.values()))
    corpus_hits, corpus_files_with_hit = 0, 0
    for p in corpus_files:
        n = len(HITS.findall(open(p, 'rb').read()))
        if n:
            corpus_hits += n
            corpus_files_with_hit += 1

    # 解析层对照：store.py 已写 participants.augments 列；快照里该列必须全空
    snapdir = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*')))[-1]
    import csv
    pth = os.path.join(snapdir, 'participants.csv')
    has_col = nonempty = n_rows = 0
    with open(pth, encoding='utf-8') as f:
        r = csv.DictReader(f)
        has_col = 1 if 'augments' in (r.fieldnames or []) else 0
        for row in r:
            n_rows += 1
            if (row.get('augments') or '').strip():
                nonempty += 1

    out = {
        'probe': 'C1_raw_augment',
        'generated_at': __import__('datetime').datetime.now(
            __import__('datetime').timezone(__import__('datetime').timedelta(hours=8))).isoformat(timespec='seconds'),
        'slice': {'file': 'eval/slice.json', 'patch': sl.get('patch'), 'n_match_ids': len(slice_ids),
                  'n_resolved_raw': len(resolved), 'n_unresolved_raw': len(unresolved),
                  'unresolved_examples': unresolved[:5]},
        'raw_index': {'keys': len(idx), 'dup_metadata_ids': len(dup),
                      'sources': ['raw/matches_riot', 'raw/matches', 'raw/incremental']},
        'sample': {'n': len(rows), 'seed': a.seed, 'grep': 'grep -i augment', 'hits_total': hits_total,
                   'hits_files': [r['raw_path'] for r in rows if r['augment_hits']],
                   'participant_key_union': sorted(key_union),
                   'participant_has_augments_key': 'augments' in key_union,
                   'rows': rows},
        'corpus': {'n_files_scanned': len(corpus_files), 'files_with_hit': corpus_files_with_hit,
                   'hits_total': corpus_hits},
        'parse_layer': {'store_py_writes_augments_col': True, 'snapshot': os.path.basename(snapdir),
                        'participants_csv_has_augments_col': bool(has_col),
                        'participants_rows': n_rows, 'augments_nonempty': nonempty},
    }
    out['verdict'] = ('PASS_ZERO_HITS' if hits_total == 0 and corpus_hits == 0
                      else 'FAIL_HITS_FOUND')
    dst = os.path.join(ROOT, 'state', 'c1_augment_raw_probe.json')
    json.dump(out, open(dst, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('C1', out['verdict'], 'sample', len(rows), 'hits', hits_total,
          '| corpus files', len(corpus_files), 'hits', corpus_hits,
          '| participants.augments nonempty', nonempty, '/', n_rows,
          '| ->', os.path.relpath(dst, ROOT))


if __name__ == '__main__':
    main()
