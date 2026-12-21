import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import hypotheses_b as hb

def board(costs, placement=4.0, level=8):
    return {'costs': costs, 'placement': placement, 'level': level}

def test_exposure_definitions_fixed():
    assert hb.classify(board([5, 5, 4, 2])) == ('A', None)
    assert hb.classify(board([4, 4, 3])) == ('B', None)
    assert hb.classify(board([5, 4, 4])) == (None, 'n5_eq_1')
    assert hb.classify(board([7, 5])) == (None, 'max_cost_7')
    assert hb.classify(board([3, 2, 1])) == (None, 'other')

def test_pairs_and_exclusion_counts():
    boards = {('m1', 'p1'): board([5, 5]), ('m1', 'p2'): board([4, 4]),
              ('m2', 'p1'): board([5, 4]), ('m2', 'p2'): board([7])}
    A, B, excl = hb.pairs(boards)
    assert len(A) == 1 and len(B) == 1
    assert excl == {'n5_eq_1': 1, 'max_cost_7': 1}

def test_mh_pairing_requires_same_match():
    A = {('m1', 'p1'): board([5, 5], 3.0), ('m2', 'p1'): board([5, 5], 5.0)}
    B = {('m1', 'p2'): board([4, 4], 4.0)}
    assert hb.mh_paired(A, B) == -1.0

def test_strata_detect_reversal():
    A = {('m%d' % i, 'p'): board([5, 5], 4.0 if i % 2 else 6.0, 8) for i in range(60)}
    B = {('m%d' % i, 'q'): board([4, 4], 5.0, 8) for i in range(60)}
    st = hb.strata(A, B)
    assert st['8-8']['delta'] is not None

def test_verdict_blocks_when_gate_short():
    res = {'n_matches_a': 100, 'n_b': 100, 'delta': -0.3, 'ci': [-0.5, -0.1]}
    assert hb.verdict(res, {}, -0.4) == 'inconclusive'

def test_inactive_on_192(capsys):
    assert hb.main(['--patch', '19.2', '--snapshot', 'x']) == 0
    assert 'H_B_NOT_ACTIVE' in capsys.readouterr().out
