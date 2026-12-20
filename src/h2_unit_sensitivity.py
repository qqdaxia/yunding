# -*- coding: utf-8 -*-
"""H2 口径复核：棋子行级 / 玩家-局 / 同局配对（只读 eval，不改已发布结果）。

只读：store/snapshots 最新快照、eval/slice.json、eval/hypotheses.json。
只写：state/h2_unit_sensitivity.json。

三个估计量对应同一个假设（"三件套成装比两件套平均名次更低"）的三种单位：
  unit_row    以棋子行为单位（现行实现；n 是行数，同一玩家按成装单元数重复计数）
  player_game 以玩家-局为单位（每人在每臂最多计 1 次；与随机化/观测单位一致）
  pair        仅取两臂共存的局，局内配对（MH 权重 nA*nB/(nA+nB)），消掉大厅强度

CI：对 match_id 做配对簇自助（B=2000、seed 取自 config，与 hypotheses.py 同法）。
"""
import collections
import csv
import glob
import json
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
SNAP = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*')))[-1]
B = int(CFG.get('bootstrap_B', 2000))
SEED = int(CFG.get('bootstrap_seed', 20261216))
ARM_A_MIN_ITEMS = 3   # 成装：一件棋子带满 3 件
ARM_B_ITEMS = 2       # 对照：恰好 2 件


def load_ids():
    p = os.path.join(ROOT, 'eval', 'slice.json')
    if not os.path.exists(p):
        return None
    return set(json.load(open(p, encoding='utf-8'))['match_ids'])


def load_units(ids):
    rows = []
    with open(os.path.join(SNAP, 'units.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if ids is not None and r['match_id'] not in ids:
                continue
            its = [x for x in (r.get('items') or '').split('|') if x]
            rows.append((r['match_id'], r['puuid'], float(r['placement']), len(its)))
    return rows


def agg_rows(rows):
    """行级：按局聚合两臂的 (和, 计数)。"""
    ag = collections.defaultdict(lambda: [0.0, 0, 0.0, 0])
    for m, _p, y, k in rows:
        a = ag[m]
        if k >= ARM_A_MIN_ITEMS:
            a[0] += y; a[1] += 1
        elif k == ARM_B_ITEMS:
            a[2] += y; a[3] += 1
    return dict(ag)


def agg_cells(cells):
    """玩家-局级（两臂各自计入，不互斥）：cells -> [(placement, has_A, has_B)]。

    同一玩家-局只要有一件 3 件成装就计入 A 臂一次，只要有一件 2 件就计入 B 臂一次，
    因此两臂可以重叠——重叠本身是 positivity 的诊断量，不当成错误。
    """
    ag = collections.defaultdict(lambda: [0.0, 0, 0.0, 0])
    for (m, _k), (y, has_a, has_b) in cells.items():
        a = ag[m]
        if has_a:
            a[0] += y; a[1] += 1
        if has_b:
            a[2] += y; a[3] += 1
    return dict(ag)


def agg_cells_exclusive(cells):
    """玩家-局级（按最高成装数互斥分类）：max≥3 → A，max==2 → B。"""
    ag = collections.defaultdict(lambda: [0.0, 0, 0.0, 0])
    for (m, _k), (mx, y) in cells.items():
        a = ag[m]
        if mx >= ARM_A_MIN_ITEMS:
            a[0] += y; a[1] += 1
        elif mx == ARM_B_ITEMS:
            a[2] += y; a[3] += 1
    return dict(ag)


def boot_paired_cluster(ag, B=B, seed=SEED):
    """配对簇自助：对局为簇，一次抽样同时进入两臂（与 hypotheses.boot_delta 同法）。"""
    keys = sorted(ag)
    rnd = random.Random(seed)
    out = []
    for _ in range(B):
        sa = sb = na = nb = 0.0
        for k in [rnd.choice(keys) for _ in keys]:
            v = ag[k]
            sa += v[0]; na += v[1]; sb += v[2]; nb += v[3]
        if na and nb:
            out.append(sa / na - sb / nb)
    out.sort()
    lo = out[int(0.025 * len(out))]
    hi = out[int(0.975 * len(out)) - 1]
    return round(lo, 4), round(hi, 4)


def pooled_delta(ag):
    sa = sum(v[0] for v in ag.values()); na = sum(v[1] for v in ag.values())
    sb = sum(v[2] for v in ag.values()); nb = sum(v[3] for v in ag.values())
    return round(sa / na - sb / nb, 4), round(sa / na, 4), round(sb / nb, 4), int(na), int(nb)


def pair_units(ag):
    """局内配对：只保留两臂共存的局，返回 [(d_m, w_m)]。"""
    out = []
    for m, v in sorted(ag.items()):
        na, nb = v[1], v[3]
        if na and nb:
            d = v[0] / na - v[2] / nb
            w = na * nb / (na + nb)
            out.append((d, w))
    return out


def boot_pair(units, B=B, seed=SEED):
    rnd = random.Random(seed)
    n = len(units)
    out = []
    for _ in range(B):
        sw = sd = 0.0
        for _ in range(n):
            d, w = units[rnd.randrange(n)]
            sw += w; sd += w * d
        if sw:
            out.append(sd / sw)
    out.sort()
    return round(out[int(0.025 * len(out))], 4), round(out[int(0.975 * len(out)) - 1], 4)


def main():
    ids = load_ids()
    rows = load_units(ids)
    # 玩家-局单元：max 成装数 + 名次；同时记录两臂行数用于重叠与相关
    cells = {}
    for m, p, y, k in rows:
        c = cells.get((m, p))
        if c is None:
            cells[(m, p)] = [k, y, 1 if k >= ARM_A_MIN_ITEMS else 0, 1 if k == ARM_B_ITEMS else 0]
        else:
            if k > c[0]:
                c[0] = k
            if k >= ARM_A_MIN_ITEMS:
                c[2] += 1
            elif k == ARM_B_ITEMS:
                c[3] += 1

    ag_row = agg_rows(rows)
    ag_cell = agg_cells({k: (v[1], v[2] > 0, v[3] > 0) for k, v in cells.items()})
    ag_cell_x = agg_cells_exclusive({k: (v[0], v[1]) for k, v in cells.items()})

    d_row, a_row, b_row, na_row, nb_row = pooled_delta(ag_row)
    ci_row = boot_paired_cluster(ag_row)
    d_cell, a_cell, b_cell, na_cell, nb_cell = pooled_delta(ag_cell)
    ci_cell = boot_paired_cluster(ag_cell)
    d_cellx, a_cellx, b_cellx, na_cellx, nb_cellx = pooled_delta(ag_cell_x)

    pu_cell = pair_units(ag_cell)
    d_pair = round(sum(d * w for d, w in pu_cell) / sum(w for _, w in pu_cell), 4)
    ci_pair = boot_pair(pu_cell)
    pu_row = pair_units(ag_row)
    d_pair_row = round(sum(d * w for d, w in pu_row) / sum(w for _, w in pu_row), 4)

    both = sum(1 for v in cells.values() if v[2] > 0 and v[3] > 0)
    only_a = sum(1 for v in cells.values() if v[2] > 0 and v[3] == 0)
    only_b = sum(1 for v in cells.values() if v[2] == 0 and v[3] > 0)
    neither = len(cells) - both - only_a - only_b

    # 名次与"两臂行数差"的皮尔逊相关（解释行级 Δ 的加权机制）
    xs = [v[2] - v[3] for v in cells.values()]
    ys = [v[1] for v in cells.values()]
    mx = sum(xs) / len(xs); my = sum(ys) / len(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs); syy = sum((y - my) ** 2 for y in ys)
    corr = round(sxy / (sxx * syy) ** 0.5, 4)

    pub = None
    hp = os.path.join(ROOT, 'eval', 'hypotheses.json')
    if os.path.exists(hp):
        h = json.load(open(hp, encoding='utf-8'))
        pub = (h.get('H2') or {}).get('delta')

    out = {
        'meta': {
            'snapshot': os.path.basename(SNAP),
            'slice_matches': len(ids) if ids is not None else len({r[0] for r in rows}),
            'source': 'riot_match_v1',
            'bootstrap_B': B,
            'bootstrap_seed': SEED,
            'cluster': 'match_id',
            'arms': {'A': '棋子行 ≥%d 件成装' % ARM_A_MIN_ITEMS, 'B': '棋子行 ==%d 件' % ARM_B_ITEMS},
            'generated_by': 'src/h2_unit_sensitivity.py',
        },
        'unit_row': {
            'n_units': {'A': na_row, 'B': nb_row},
            'n_player_games': {'A': sum(1 for v in cells.values() if v[2] > 0),
                               'B': sum(1 for v in cells.values() if v[3] > 0)},
            'avg': {'A': a_row, 'B': b_row},
            'delta': d_row,
            'ci': list(ci_row),
        },
        'player_game': {
            'n_player_games': {'A': na_cell, 'B': nb_cell},
            'arms_overlap': True,
            'avg': {'A': a_cell, 'B': b_cell},
            'delta': d_cell,
            'ci': list(ci_cell),
        },
        'player_game_exclusive': {
            'n_player_games': {'A': na_cellx, 'B': nb_cellx},
            'avg': {'A': a_cellx, 'B': b_cellx},
            'delta': d_cellx,
            'note': '按最高成装数互斥分类；B 臂只剩 %d 个玩家-局，两臂不是互斥总体' % nb_cellx,
        },
        'same_lobby_pair': {
            'n_matches_both_arms': len(pu_cell),
            'weight': 'nA*nB/(nA+nB)',
            'delta': d_pair,
            'ci': list(ci_pair),
            'supplementary_row_level_delta': d_pair_row,
        },
        'overlap': {
            'player_games_total': len(cells),
            'both_arms': both,
            'only_A': only_a,
            'only_B': only_b,
            'neither': neither,
        },
        'correlation': {
            'pearson_placement_vs_row_gap': corr,
            'gap_definition': '每玩家-局 (A臂行数 - B臂行数)',
        },
        'consistency': {
            'published_h2_delta': pub,
            'row_recomputed': d_row,
            'match': (pub is not None and abs(pub - d_row) <= 5e-4),
        },
        'notes': [
            'unit_row 的 n 是棋子行数，不是独立单元：同一玩家的多件成装按行数重复计入两臂。',
            'player_game 与观测单位一致（每人在每臂最多计 1 次），两臂允许重叠，是本假设的自然估计量。',
            'player_game_exclusive 按最高成装数互斥分类，B 臂只剩 177 个玩家-局：说明几乎不存在"从不做满三件"的玩家总体。',
            'pair 只在两臂共存的局内比较，用于消掉大厅/板面强度；覆盖率越高越可信。',
            'overlap 显示 positivity：only_B 极小时，两臂并非两个互斥总体，unit_row 的 Δ 是权重对比而非总体均值差。',
            '三种口径共用同一批数据，差异只来自单位与权重；不代表其中一个"更显著"。',
            '本脚本不改 eval/ 下任何产物，也不参与 run_all.sh；判级仍由 eval/verdict.json 决定。',
        ],
    }
    os.makedirs(os.path.join(ROOT, 'state'), exist_ok=True)
    p = os.path.join(ROOT, 'state', 'h2_unit_sensitivity.json')
    json.dump(out, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('H2_UNIT_SENSITIVITY', 'snapshot', out['meta']['snapshot'], 'matches', out['meta']['slice_matches'])
    print('  unit_row   n=%d/%d delta %+.4f ci %s' % (na_row, nb_row, d_row, list(ci_row)))
    print('  player_game n=%d/%d delta %+.4f ci %s' % (na_cell, nb_cell, d_cell, list(ci_cell)))
    print('  player_game_exclusive n=%d/%d delta %+.4f' % (na_cellx, nb_cellx, d_cellx))
    print('  pair       matches=%d delta %+.4f ci %s (row-level %+.4f)' % (len(pu_cell), d_pair, list(ci_pair), d_pair_row))
    print('  overlap both=%d onlyA=%d onlyB=%d neither=%d corr=%+.4f' % (both, only_a, only_b, neither, corr))
    print('  consistency published %s vs recomputed %s -> %s' % (pub, d_row, out['consistency']['match']))
    print('  ->', p)
    return 0


if __name__ == '__main__':
    sys.exit(main())
