"""自检：不对就非零退出。"""
import csv, glob, json, os, subprocess, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ok = []
snap = sorted(glob.glob(os.path.join(ROOT, 'store/snapshots/dt=*')))[-1]
M = list(csv.DictReader(open(os.path.join(snap, 'matches.csv'))))
P = list(csv.DictReader(open(os.path.join(snap, 'participants.csv'))))
ok.append(('名次均衡', {p['placement'] for p in P} == {str(i) for i in range(1, 9)}))
ok.append(('每局八人', all(v == 8 for v in __import__('collections').Counter(p['match_id'] for p in P).values())))
ok.append(('单赛季', len({m['tft_set'] for m in M}) == 1))
ok.append(('参与人数=局数×8', len(P) == len(M) * 8))
V = json.load(open(os.path.join(ROOT, 'eval/verdict.json')))
ok.append(('存在结果哈希', len(V['result_hash']) == 64))
ok.append(('未达发布门槛不得判 pass', V['verdict'] != 'pass' or len(M) >= 5600))
bad = [k for k, v in ok if not v]
for k, v in ok: print(('PASS' if v else 'FAIL'), k)
print('SELFTEST', 'OK' if not bad else 'FAILED')
sys.exit(1 if bad else 0)
