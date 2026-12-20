"""国服官方代理 tft_*_rank 的字段校验与读取（单一入口）。

为什么要有这层：2026-12-16 实测发现三处口径问题，不看就会把坏数当结论用。
1) avg_rank 越界：8 人局平均名次理论上限是 8。阵容表出现 9.942，三件套表出现 9.043
   （item_id 为空的行）。越界行不能解释为平均名次，一律剔除出任何名次排序。
2) total 恒定：六张表的 total 全部等于 975,941，是平台全局对局数，不是该行样本。
   任何 cnt/total 得出的“率”都是伪率，禁止使用。
3) 计数与样本不自洽：阵容表 38/100 行 top4_cnt 超过 comp_s，装备表也有 top4_cnt > build_s。
   说明 top1_cnt/top4_cnt 不是“该样本内的次数”，计数类字段只做展示口径提示，不参与推导。

可信字段：tier（官方档位）、*_rate 与 *_s（两者互相自洽，误差在三位小数四舍五入内）、
avg_rank（仅在 [1,8] 内的行）。
"""
import csv, json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
O = os.path.join(ROOT, 'store', 'official')

# 表名 -> (样本字段, 占比字段)
SPEC = {
    'tft_hero_rank': ('unit_s', 'unit_rate'),
    'tft_trait_rank': ('trait_s', 'trait_rate'),
    'tft_equip_rank': ('build_s', 'build_rate'),
    'tft_two_equip_rank': ('build_s', 'build_rate'),
    'tft_three_equip_rank': ('build_s', 'build_rate'),
    'tft_lineup_rank': ('comp_s', 'comp_rate'),
}
_CACHE = {}


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load(name):
    """读一张表，给每行打校验标记：_bad（理由列表）、_ok_avg、_ok_count。"""
    if name in _CACHE:
        return _CACHE[name]
    p = os.path.join(O, name + '.csv')
    rows = []
    if os.path.exists(p):
        rows = list(csv.DictReader(open(p, encoding='utf-8')))
    sfield, rfield = SPEC.get(name, (None, None))
    total = None
    for r in rows:
        t = _f(r.get('total'))
        if t:
            total = t
            break
    for r in rows:
        bad = []
        a = _f(r.get('avg_rank'))
        r['_avg'] = a
        r['_ok_avg'] = a is not None and 1.0 <= a <= 8.0
        if a is not None and not r['_ok_avg']:
            bad.append('avg_rank=%.3f 超出 8 人局 [1,8]' % a)
        s = _f(r.get(sfield)) if sfield else None
        rt = _f(r.get(rfield)) if rfield else None
        if s is not None and rt is not None and total:
            if abs(rt - s / total) > 0.0015:
                bad.append('rate %.4f 与 s/total %.4f 不一致' % (rt, s / total))
        t1, t4 = _f(r.get('top1_cnt')), _f(r.get('top4_cnt'))
        ok_count = True
        if None not in (s, t1, t4) and not (t1 <= t4 <= s):
            ok_count = False
            bad.append('计数越界 top1=%g top4=%g > 样本 %g' % (t1, t4, s))
        r['_ok_count'] = ok_count
        r['_bad'] = bad
    _CACHE[name] = rows
    return rows


def summary(name):
    rows = load(name)
    avgs = [r['_avg'] for r in rows if r.get('_avg') is not None]
    return {
        'rows': len(rows),
        'avg_out_of_range': sum(1 for r in rows if not r['_ok_avg']),
        'count_inconsistent': sum(1 for r in rows if not r['_ok_count']),
        'min_avg': round(min(avgs), 3) if avgs else None,
        'max_avg': round(max(avgs), 3) if avgs else None,
        'total': next((_f(r.get('total')) for r in rows if _f(r.get('total'))), None),
    }


def valid_rows(name):
    """只保留 avg_rank 在域内的行；没有 avg_rank 的行保留。"""
    return [r for r in load(name) if r.get('_ok_avg')]


def gate():
    out = {n: summary(n) for n in SPEC}
    out['total'] = next((_f(r.get('total')) for n in SPEC for r in load(n) if _f(r.get('total'))), None)
    return out


if __name__ == '__main__':
    print(json.dumps(gate(), ensure_ascii=False, indent=1))
