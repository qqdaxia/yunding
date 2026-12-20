# -*- coding: utf-8 -*-
"""复算发现数 d 与 q_current / q_gate，落盘 state/qbudget.json。"""
import csv
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
VALID_UNITS = {'player-match', 'match', 'unit-row'}


def q_of_d(d, r, lv):
    if lv <= 0 or d >= lv:
        return 0.0
    x = d / lv
    return (1.0 - x) / (r + 1.0 - x)


def main():
    cfg = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
    st = cfg.get('stats') or {}
    r = int(st.get('r', 9))
    lv = int(st.get('loss_budget_lv', 20))
    q_target = float(st.get('q_target', 0.05))
    pi0 = float(st.get('pi0', 1.0))

    hp = os.path.join(ROOT, 'eval', 'hypotheses.json')
    H = json.load(open(hp, encoding='utf-8'))
    meta = H.get('meta') or {}
    hyps = {k: v for k, v in H.items() if k != 'meta' and isinstance(v, dict)}
    reg_p = os.path.join(ROOT, 'experiments', 'registry.csv')
    reg = {row['id']: row for row in csv.DictReader(open(reg_p, encoding='utf-8'))}

    # fail-closed：缺 unit / verdict、或与 registry 的 unit 不一致即失败
    fails = []
    for k, v in hyps.items():
        if 'unit' not in v or 'verdict' not in v:
            fails.append('missing_unit_or_verdict:%s' % k)
            continue
        if k not in reg:
            fails.append('not_registered:%s' % k)
        elif reg[k].get('unit') != v['unit']:
            fails.append('unit_mismatch:%s' % k)
        if v['verdict'] == 'pass' and v['unit'] not in VALID_UNITS:
            fails.append('invalid_pass_unit:%s' % k)
    if fails:
        print('QBUDGET_FAIL', '; '.join(fails))
        return 1

    d = sum(1 for v in hyps.values() if v.get('verdict') == 'pass')
    q_current = round(q_of_d(d, r, lv), 4)
    q_gate = round(min(q_target, q_current), 4)
    out = {
        'meta': {
            'generated_by': 'src/qbudget.py',
            'formula': 'q_current=(1-d/L_v)/(r+1-d/L_v); q_gate=min(q_target, q_current)',
            'slice_sha256': meta.get('slice_sha256'),
            'result_hash': meta.get('result_hash'),
        },
        'r': r,
        'L_v': lv,
        'q_target': q_target,
        'pi0': pi0,
        'N_total': len(reg),
        'm_report': len(hyps),
        'd': d,
        'rejected': sum(1 for v in hyps.values() if v.get('verdict') == 'rejected'),
        'q_current': q_current,
        'q_gate': q_gate,
        'hypotheses': {k: {'unit': v['unit'], 'verdict': v['verdict']} for k, v in sorted(hyps.items())},
    }
    os.makedirs(os.path.join(ROOT, 'state'), exist_ok=True)
    op = os.path.join(ROOT, 'state', 'qbudget.json')
    json.dump(out, open(op, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('QBUDGET d=%d q_current=%.4f q_gate=%.4f -> %s' % (d, q_current, q_gate, op))
    return 0


if __name__ == '__main__':
    sys.exit(main())
