# -*- coding: utf-8 -*-
"""L1P 装备配对检验（只读快照；见 experiments/PREREG.md 的 L1P 段）。

两个模式，严格分离"登记"与"跑数"：
  python3 experiments/item_pair_test.py --register   # 只用计数，写 registry_l1p.csv
  python3 experiments/item_pair_test.py --run        # 只跑 registry_l1p.csv 里登记的对

口径（写死，不随结果改）：
  单位 unit-row；切片 = eval/slice.json；item_n=3 且三件互不相同；
  三件都在 36 件普通成装池（type=2 且不含 纹章/冠冕）；
  分层 (character_id, tier, 共享两件 S)，两臂 = 第三件 a / 第三件 b，只留两臂都有的层；
  Δ = Σ w_s (mean_a,s − mean_b,s)/Σ w_s，w_s = n_a n_b/(n_a+n_b)；
  CR0 对局簇稳健方差（G/(G−1) 校正），另有 20 对自助 SE 核对；
  BH q=0.05，族大小 K = 登记行数。
"""
import argparse
import csv
import hashlib
import json
import math
import os
import sys

import duckdb
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SNAP = os.path.join(ROOT, 'store', 'snapshots', 'dt=2026-12-20')
SLICE = os.path.join(ROOT, 'eval', 'slice.json')
DIM_ITEM = os.path.join(ROOT, 'store', 'dim_v2', 'dim_tft_item.csv')
REG = os.path.join(ROOT, 'experiments', 'registry_l1p.csv')
OUT_MD = os.path.join(ROOT, 'state', 'item_pair_test.md')
OUT_CSV = os.path.join(ROOT, 'state', 'item_pair_test.csv')
OUT_BOOT = os.path.join(ROOT, 'state', 'item_pair_test_boot.csv')

B = 2000
SEED = 20261216
MIN_ARM = 200      # 两臂各自合计 ≥200 单位
MIN_STRATA = 2     # 配对层 ≥2
THRESH = 0.10      # |Δ| ≥ 0.10
Q = 0.05


def sha256(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


def load_pool():
    """36 件普通成装：type=2 且名称不含 纹章 / 冠冕。返回 api_name -> 中文名。"""
    pool = {}
    with open(DIM_ITEM, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if r['type'] == '2' and '纹章' not in r['name'] and '冠冕' not in r['name']:
                pool[r['api_name']] = r['name']
    return pool


def load_units():
    """返回 (rows, meta)。rows = [(match_id, char, tier, placement, (i1,i2,i3))] 三件互不相同。"""
    ids = json.load(open(SLICE, encoding='utf-8'))['match_ids']
    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    con.execute("CREATE TEMP TABLE sl(match_id VARCHAR)")
    con.executemany("INSERT INTO sl VALUES (?)", [(str(x),) for x in ids])
    q = """
      SELECT u.match_id, u.character_id, CAST(u.tier AS INT) tier,
             CAST(u.placement AS INT) placement, u.items
      FROM read_csv_auto('%s/units.csv') u
      JOIN sl USING (match_id)
      WHERE CAST(u.item_n AS INT) = 3 AND coalesce(u.items,'') <> ''
      ORDER BY u.match_id, u.puuid, u.unit_seq
    """ % SNAP
    rows = con.execute(q).fetchall()
    out, dropped_dup = [], 0
    for mid, char, tier, pl, items in rows:
        xs = sorted(items.split('|'))
        if len(set(xs)) < 3:
            dropped_dup += 1
            continue
        out.append((mid, char, int(tier), int(pl), tuple(xs)))
    meta = {'slice': 'eval/slice.json', 'slice_sha256': sha256(SLICE),
            'slice_matches': len(ids), 'snapshot': 'dt=2026-12-20',
            'units_item_n3': len(rows), 'dropped_dup_items': dropped_dup}
    return out, meta


def build(rows, pool):
    """建层并累计每个无序对的两臂行。返回 pair->list[(sid, arm, match_code, placement)] 与层数。"""
    mcode = {}
    strata = {}
    for mid, char, tier, pl, items in rows:
        if not all(x in pool for x in items):
            continue
        if mid not in mcode:
            mcode[mid] = len(mcode)
        m = mcode[mid]
        a, b, c = items
        for S, third in (((b, c), a), ((a, c), b), ((a, b), c)):
            key = (char, tier, S)
            d = strata.get(key)
            if d is None:
                d = strata[key] = {}
            d.setdefault(third, []).append((m, pl))
    sid_of = {}
    pair_rows = {}
    for key, arms in strata.items():
        if len(arms) < 2:
            continue
        sid = sid_of[key] = len(sid_of)
        ths = sorted(arms)
        for i in range(len(ths)):
            for j in range(i + 1, len(ths)):
                a, b = ths[i], ths[j]
                lst = pair_rows.get((a, b))
                if lst is None:
                    lst = pair_rows[(a, b)] = []
                for m, pl in arms[a]:
                    lst.append((sid, 0, m, pl))
                for m, pl in arms[b]:
                    lst.append((sid, 1, m, pl))
    return pair_rows, len(sid_of), len(mcode)


def summarise(pair_rows):
    """每个对的两臂计数、层数（不看名次）。"""
    out = {}
    for p, lst in pair_rows.items():
        na = sum(1 for r in lst if r[1] == 0)
        nb = len(lst) - na
        out[p] = {'n_a': na, 'n_b': nb, 'n_strata': len({r[0] for r in lst})}
    return out


def register(pair_rows):
    summ = summarise(pair_rows)
    elig = sorted([(p, s) for p, s in summ.items()
                   if s['n_a'] >= MIN_ARM and s['n_b'] >= MIN_ARM and s['n_strata'] >= MIN_STRATA])
    with open(REG, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['id', 'item_a', 'item_b', 'n_a', 'n_b', 'n_strata', 'registered_at', 'status'])
        for i, (p, s) in enumerate(elig, 1):
            w.writerow(['L1P-%03d' % i, p[0], p[1], s['n_a'], s['n_b'], s['n_strata'],
                        '2026-12-20', 'registered'])
    print('seen_pairs=%d eligible_K=%d -> %s' % (len(summ), len(elig), os.path.relpath(REG, ROOT)))
    all_arm = [min(s['n_a'], s['n_b']) for _, s in elig]
    print('min_arm: median=%.0f max=%d' % (float(np.median(all_arm)), max(all_arm)))
    print('strata: median=%.0f max=%d' % (float(np.median([s['n_strata'] for _, s in elig])),
                                          max(s['n_strata'] for _, s in elig)))
    return len(elig)


# ---------- 跑数 ----------

def estimate(lst, n_matches):
    """CR0 对局簇稳健估计。lst = [(sid, arm, match, placement)] 已按 (arm,sid) 排序不敏感。
    返回 point, lo, hi, se, n_a, n_b, avg_a, avg_b, n_strata。"""
    sid = np.fromiter((r[0] for r in lst), dtype=np.int64, count=len(lst))
    arm = np.fromiter((r[1] for r in lst), dtype=np.int8, count=len(lst))
    mch = np.fromiter((r[2] for r in lst), dtype=np.int64, count=len(lst))
    y = np.fromiter((r[3] for r in lst), dtype=np.float64, count=len(lst))
    sid = np.unique(sid, return_inverse=True)[1]
    S = int(sid.max()) + 1
    is_a = arm == 0
    is_b = ~is_a
    na = np.bincount(sid[is_a], minlength=S).astype(np.float64)
    nb = np.bincount(sid[is_b], minlength=S).astype(np.float64)
    sa = np.bincount(sid[is_a], weights=y[is_a], minlength=S)
    sb = np.bincount(sid[is_b], weights=y[is_b], minlength=S)
    ma = sa / na
    mb = sb / nb
    w = na * nb / (na + nb)
    W = w.sum()
    delta = float((w * (ma - mb)).sum() / W)

    # 影响函数：a 臂 +w/W(y-mean)/n，b 臂 −w/W(y-mean)/n
    coef = np.where(is_a, w[sid] / W / na[sid], -w[sid] / W / nb[sid])
    mean_i = np.where(is_a, ma[sid], mb[sid])
    infl = coef * (y - mean_i)
    Sg = np.bincount(mch, weights=infl, minlength=n_matches)
    G = int(np.count_nonzero(np.bincount(mch, minlength=n_matches)))
    var = float((Sg ** 2).sum()) * (G / (G - 1.0)) if G > 1 else float('nan')
    se = math.sqrt(var) if var > 0 else float('nan')
    return {'delta': delta, 'se': se, 'lo': delta - 1.96 * se, 'hi': delta + 1.96 * se,
            'n_a': int(na.sum()), 'n_b': int(nb.sum()), 'n_strata': S,
            'avg_a': float(sa.sum() / na.sum()), 'avg_b': float(sb.sum() / nb.sum())}


def boot_se(lst, n_matches, B=B, seed=SEED):
    """只作口径核对：对局簇自助 SE。"""
    sid = np.array([r[0] for r in lst]); arm = np.array([r[1] for r in lst])
    mch = np.array([r[2] for r in lst]); y = np.array([r[3] for r in lst], float)
    sid = np.unique(sid, return_inverse=True)[1]
    S = sid.max() + 1
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(B):
        mult = np.bincount(rng.integers(0, n_matches, n_matches), minlength=n_matches)
        wgt = mult[mch].astype(float)
        na = np.bincount(sid[arm == 0], weights=wgt[arm == 0], minlength=S)
        nb = np.bincount(sid[arm == 1], weights=wgt[arm == 1], minlength=S)
        sa = np.bincount(sid[arm == 0], weights=wgt[arm == 0] * y[arm == 0], minlength=S)
        sb = np.bincount(sid[arm == 1], weights=wgt[arm == 1] * y[arm == 1], minlength=S)
        ok = (na > 0) & (nb > 0)
        ww = na[ok] * nb[ok] / (na[ok] + nb[ok])
        if ww.sum() > 0:
            out.append(float((ww * (sa[ok] / na[ok] - sb[ok] / nb[ok])).sum() / ww.sum()))
    return float(np.std(out, ddof=1))


def bh(pvals):
    p = np.asarray(pvals, dtype=np.float64)
    n = p.size
    order = np.argsort(p)
    q = np.empty(n)
    prev = 1.0
    for rank in range(n, 0, -1):
        i = order[rank - 1]
        prev = min(prev, p[i] * n / rank)
        q[i] = prev
    return q


def p_two_sided(delta, se):
    if not math.isfinite(se) or se <= 0:
        return 1.0
    return math.erfc(abs(delta) / se / math.sqrt(2.0))


def run(rows, pair_rows, n_matches, pool_names):
    reg = list(csv.DictReader(open(REG, encoding='utf-8')))
    K = len(reg)
    print('registry K=%d  rows=%d  matches=%d' % (K, len(rows), n_matches))

    results = []
    for r in reg:
        a, b = r['item_a'], r['item_b']
        lst = pair_rows[(a, b)]
        e = estimate(lst, n_matches)
        e.update({'id': r['id'], 'a': a, 'b': b,
                  'name_a': pool_names.get(a, a), 'name_b': pool_names.get(b, b),
                  'p': p_two_sided(e['delta'], e['se'])})
        results.append(e)

    q = bh([x['p'] for x in results])
    for x, qq in zip(results, q):
        x['q'] = float(qq)
        x['sig'] = bool(abs(x['delta']) >= THRESH and (x['hi'] < 0 or x['lo'] > 0) and qq <= Q)
        x['better'] = x['a'] if x['delta'] < 0 else x['b']

    # 口径核对：随机 20 对（固定种子）对比 CR0 SE 与自助 SE
    rng = np.random.default_rng(SEED)
    chk = [results[i] for i in rng.choice(len(results), size=20, replace=False)]
    devs = []
    for x in chk:
        bs = boot_se(pair_rows[(x['a'], x['b'])], n_matches)
        devs.append(abs(bs - x['se']) / x['se'])
        x['boot_se'] = bs
    print('boot check: median|rel dev|=%.3f max=%.3f' % (float(np.median(devs)), max(devs)))

    results.sort(key=lambda x: x['p'])
    with open(OUT_CSV, 'w', newline='', encoding='utf-8') as f:
        cols = ['id', 'a', 'b', 'name_a', 'name_b', 'n_a', 'n_b', 'n_strata',
                'avg_a', 'avg_b', 'delta', 'se', 'lo', 'hi', 'p', 'q', 'sig', 'better']
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for x in results:
            w.writerow({k: (format(x[k], '.6g') if isinstance(x[k], float) else x[k]) for k in cols})

    sig = [x for x in results if x['sig']]
    print('K=%d sig=%d max|Δ|=%.4f' % (K, len(sig), max(abs(x['delta']) for x in results)))
    for x in sig:
        print('  %s(%s) vs %s(%s) Δ=%.4f [%.4f,%.4f] q=%.3g n=%d/%d strata=%d better=%s'
              % (x['a'], x['name_a'], x['b'], x['name_b'], x['delta'], x['lo'], x['hi'],
                 x['q'], x['n_a'], x['n_b'], x['n_strata'],
                 x['name_a'] if x['better'] == x['a'] else x['name_b']))
    return results, K, max(devs)


def boot_infer(lst, n_matches, B=B, seed=SEED):
    """对局簇自助：返回 percentile CI 与 SE。"""
    sid = np.array([r[0] for r in lst]); arm = np.array([r[1] for r in lst])
    mch = np.array([r[2] for r in lst]); y = np.array([r[3] for r in lst], float)
    sid = np.unique(sid, return_inverse=True)[1]
    S = sid.max() + 1
    ia, ib = arm == 0, arm == 1
    rng = np.random.default_rng(seed)
    draws = np.empty(B)
    for k in range(B):
        mult = np.bincount(rng.integers(0, n_matches, n_matches), minlength=n_matches)
        wgt = mult[mch].astype(float)
        na = np.bincount(sid[ia], weights=wgt[ia], minlength=S)
        nb = np.bincount(sid[ib], weights=wgt[ib], minlength=S)
        sa = np.bincount(sid[ia], weights=wgt[ia] * y[ia], minlength=S)
        sb = np.bincount(sid[ib], weights=wgt[ib] * y[ib], minlength=S)
        ok = (na > 0) & (nb > 0)
        ww = na[ok] * nb[ok] / (na[ok] + nb[ok])
        draws[k] = (ww * (sa[ok] / na[ok] - sb[ok] / nb[ok])).sum() / ww.sum()
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return float(lo), float(hi), float(draws.std(ddof=1))


def stratum_diag(lst):
    """层内样本量与贡献集中度（诊断，不改判定）。"""
    d = {}
    for sid, arm, _m, pl in lst:
        v = d.setdefault(sid, [[], []])
        v[arm].append(pl)
    rec = []
    for sid, (A, B) in d.items():
        if A and B:
            w = len(A) * len(B) / (len(A) + len(B))
            rec.append((w, len(A), len(B), float(np.mean(A) - np.mean(B))))
    if not rec:
        return {}
    W = sum(r[0] for r in rec)
    tot = sum(r[0] * r[3] for r in rec) / W
    contrib = np.array([r[0] * r[3] / W for r in rec])
    k = max(1, int(len(contrib) * 0.05))
    s = np.sort(np.abs(contrib))
    return {'W': W, 'med_arm': float(np.median([min(r[1], r[2]) for r in rec])),
            'p25_arm': float(np.percentile([min(r[1], r[2]) for r in rec], 25)),
            'top5_share': float(s[-k:].sum() / abs(contrib.sum())),
            'same_sign': float(np.mean([(r[3] > 0) == (tot > 0) for r in rec]))}


def boot_all(pair_rows, n_matches, pool_names):
    reg = list(csv.DictReader(open(REG, encoding='utf-8')))
    out = []
    for r in reg:
        a, b = r['item_a'], r['item_b']
        lst = pair_rows[(a, b)]
        e = estimate(lst, n_matches)
        lo, hi, se = boot_infer(lst, n_matches)
        out.append({'id': r['id'], 'a': a, 'b': b,
                    'name_a': pool_names.get(a, a), 'name_b': pool_names.get(b, b),
                    'delta': e['delta'], 'n_a': e['n_a'], 'n_b': e['n_b'],
                    'n_strata': e['n_strata'],
                    'boot_lo': lo, 'boot_hi': hi, 'boot_se': se,
                    'p': p_two_sided(e['delta'], se)})
    q = bh([x['p'] for x in out])
    for x, qq in zip(out, q):
        x['q'] = float(qq)
        x['sig'] = bool(abs(x['delta']) >= THRESH and (x['boot_hi'] < 0 or x['boot_lo'] > 0) and qq <= Q)
    out.sort(key=lambda x: x['p'])
    with open(OUT_BOOT, 'w', newline='', encoding='utf-8') as f:
        cols = ['id', 'a', 'b', 'name_a', 'name_b', 'n_a', 'n_b', 'n_strata', 'delta',
                'boot_se', 'boot_lo', 'boot_hi', 'p', 'q', 'sig']
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for x in out:
            w.writerow({k: (format(x[k], '.6g') if isinstance(x[k], float) else x[k]) for k in cols})
    print('BOOT K=%d sig=%d max|Δ|=%.4f' % (len(out), sum(x['sig'] for x in out),
                                           max(abs(x['delta']) for x in out)))
    return out


def diag_all(pair_rows):
    reg = list(csv.DictReader(open(REG, encoding='utf-8')))
    rows = []
    for r in reg:
        d = stratum_diag(pair_rows[(r['item_a'], r['item_b'])])
        d.update({'id': r['id'], 'a': r['item_a'], 'b': r['item_b']})
        rows.append(d)
    return rows


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--register', action='store_true')
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--boot', action='store_true')
    ap.add_argument('--diag', action='store_true')
    args = ap.parse_args()
    names = load_pool()
    rows, meta = load_units()
    pair_rows, n_strata, n_matches = build(rows, names)
    if args.register:
        k = register(pair_rows)
        print('K=%d  slice_sha256=%s' % (k, meta['slice_sha256'][:12]))
    if args.run:
        run(rows, pair_rows, n_matches, names)
    if args.boot:
        boot_all(pair_rows, n_matches, names)
    if args.diag:
        import json
        ds = diag_all(pair_rows)
        print('med strata-arm size (median over pairs): %.1f' % np.median([d['med_arm'] for d in ds]))
        print('p25 strata-arm size: %.1f' % np.median([d['p25_arm'] for d in ds]))
        print('median top5%% contribution share: %.2f' % np.median([d['top5_share'] for d in ds]))
        print('median same-sign share: %.2f' % np.median([d['same_sign'] for d in ds]))
        print('pairs with same_sign<0.6: %d/%d' % (sum(d['same_sign'] < 0.6 for d in ds), len(ds)))
        print('pairs with top5_share>1: %d/%d' % (sum(d['top5_share'] > 1 for d in ds), len(ds)))
        json.dump(ds, open(os.path.join(ROOT, 'state', 'item_pair_test_diag.json'), 'w'),
                  ensure_ascii=False)
