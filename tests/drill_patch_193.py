#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""19.3 补丁日切换演练（隔离沙盒）。

在临时目录里用合成的最小样本，把 docs/patch_day_runbook.md 与
docs/patch-agnostic-contract.md 规定的切换动作走一遍，逐项记录期望/实际：

  A 版本泛化      patch 日历、归属边界、eval G0/G5 复算、release 版本解析
  B 版本钉死      报告版本与日历/维表一致才允许 RELEASE_OK；页面主口径一致
  C 上线时刻      T0 未到不得发布 19.3；T0 写错必须能被发现
  D 覆盖不完整    G2 样本门、G5 完整 patch 计数、“完整”不只等于局数
  E N_complete    覆盖起点不可证时的处理（本次重点缺口）
  F G7 基线       slice 感知基线：同 slice 复现、异 slice 变更、人工 accept
  G 审计门        audit 在最小样本上的 fail-closed 行为

硬约束：只读生产仓（config/eval/state/store 只做 sha256 指纹），
全部写操作落在 --root 指定的临时目录，不写生产 state/raw。

用法：
  python3 tests/drill_patch_193.py --root /tmp/patch193_drill \
      --json /tmp/patch193_drill/result.json
退出码：0 表示演练跑完（不代表全部 PASS）；缺口与失败都记在结果里。
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys

LIVE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CST = datetime.timezone(datetime.timedelta(hours=8))

# 演练用 T0：沿用 19.2 的“PT 13:00 发版 → 次日 05:00 CST”模式（2027-01-06 PT）。
# 契约要求 T0 只能来自 19.3 公告原文 + 首场对局 game_datetime；这里是演练占位值。
T0_OK = datetime.datetime(2027, 1, 7, 5, 0, 0, tzinfo=CST)
# 错误示范：把 19.2 的 05:00 直接照搬成 19.3 的 05:00（早 24h）。
T0_EARLY = datetime.datetime(2027, 1, 6, 5, 0, 0, tzinfo=CST)
# 演练“当前时刻”：19.3 上线之前。
NOW_BEFORE_T0 = datetime.datetime(2027, 1, 6, 12, 0, 0, tzinfo=CST)
# 演练“当前时刻”：19.3 上线之后（用于 A5/B 组发布口径检查）。
NOW_AFTER_T0 = datetime.datetime(2027, 1, 10, 12, 0, 0, tzinfo=CST)

CFG_BASE = None  # 生产 config.json 快照（阈值原样带进沙盒，不做任何改动）

# 演练环境自身不完整的失败标记（用于把“沙盒没铺完”与“被检行为不达标”区分开）
ENV_BAD_TOKENS = ('missing manifest', 'manifest_mismatch', 'hypotheses_or_slice_missing',
                  'hypotheses_slice_hash_mismatch', 'hypotheses_missing_unit',
                  'missing state/qbudget.json', 'qbudget_mismatch',
                  'qbudget_slice_hash_mismatch', 'LK01_LEAK_FIELD_FORBIDDEN',
                  'portal_broken_links')

PROD_WATCH = [
    'config.json',
    'state/g7_baseline.json',
    'store/dim_v2/patch_calendar.csv',
    'eval/metrics.json',
    'eval/verdict.json',
    'state/qbudget.json',
    'state/deviations.json',
]

GAIN_UNITS = ['akalikda', 'akalitruedamage', 'aphelios', 'gwen', 'janna', 'zeri', 'vi', 'teemo']
COST5 = ['akalikda', 'aphelios', 'gwen', 'janna', 'zeri']
COST4 = ['ahri', 'alistar', 'garen', 'jinx']
ITEMS = ['TFT_Item_BlueBuff', 'TFT_Item_InfinityEdge', 'TFT_Item_JeweledGauntlet',
         'TFT_Item_GiantSlayer', 'TFT_Item_BrambleVest']

# B4：扫描发布链路里写死的 19.2（版本钉死残留）
SCAN_192_SNIPPET = (
    "import collections, os\n"
    "pats = ['src/collect_report.py', 'src/quick_report.py', 'src/portal.py', 'src/guide.py',\n"
    "        'src/decision_guide_page.py', 'src/deviations_page.py', 'src/name_resolve.py',\n"
    "        'src/lineup_model_check.py', 'src/model_v2.py', 'src/item_scores.py',\n"
    "        'src/filter_raw.py', 'src/store.py']\n"
    "per = collections.Counter()\n"
    "for p in pats:\n"
    "    if not os.path.exists(p):\n"
    "        continue\n"
    "    for line in open(p, encoding='utf-8', errors='ignore'):\n"
    "        if '19.2' in line and not line.strip().startswith('#'):\n"
    "            per[p] += 1\n"
    "items = ['%s=%d' % (k.split('/')[-1], v) for k, v in per.most_common()]\n"
    "print('HARDCODED', sum(per.values()), '|', ' '.join(items))\n")


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def prod_fingerprint():
    """生产仓只读指纹：只哈希存在的文件，不创建任何东西。"""
    out = {}
    for rel in PROD_WATCH:
        p = os.path.join(LIVE, rel)
        out[rel] = sha256(p) if os.path.exists(p) else None
    raw = os.path.join(LIVE, 'raw', 'matches.json')
    out['raw/matches.json'] = ('%d' % os.path.getsize(raw)) if os.path.exists(raw) else None
    return out


def ms(dt):
    return int(dt.timestamp() * 1000)


def build_audit_subset(root, patch='19.3'):
    """构造最小可 PASS 的 audit 子集根（1 局 × 8 人 + board parquet），验证 --root 模式。"""
    if os.path.exists(root):
        shutil.rmtree(root)
    for d in ('eval', 'state', 'store/snapshots/dt=2027-01-10', 'store/v2'):
        os.makedirs(os.path.join(root, d), exist_ok=True)

    def wcsv(rel, header, rows):
        with open(os.path.join(root, rel), 'w', encoding='utf-8', newline='') as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    slice_bytes = json.dumps({'patch': patch, 'match_ids': ['M1']}).encode('utf-8')
    with open(os.path.join(root, 'eval', 'slice.json'), 'wb') as f:
        f.write(slice_bytes)
    sha = hashlib.sha256(slice_bytes).hexdigest()
    with open(os.path.join(root, 'eval', 'hypotheses.json'), 'w', encoding='utf-8') as f:
        json.dump({'meta': {'slice_sha256': sha, 'slice_matches': 1},
                   'H1': {'unit': 'player-match', 'verdict': 'exploratory_only'}}, f)
    rh = '0' * 64
    with open(os.path.join(root, 'eval', 'metrics.json'), 'w', encoding='utf-8') as f:
        json.dump({'meta': {'patch': patch},
                   'gates': {'G0_single_patch': {'n_in_slice': 1},
                             'G2_sample': {'n_matches': 1}},
                   'result_hash': rh, 'units': [], 'traits': [], 'items': [],
                   'combos': []}, f)
    with open(os.path.join(root, 'eval', 'verdict.json'), 'w', encoding='utf-8') as f:
        json.dump({'result_hash': rh, 'verdict': 'exploratory_only'}, f)
    snap = 'store/snapshots/dt=2027-01-10'
    wcsv(snap + '/matches.csv', ['match_id', 'game_datetime', 'game_length', 'source'],
         [['M1', ms(datetime.datetime(2027, 1, 8, 12, tzinfo=CST)), 1800, 'riot_match_v1']])
    parts, units = [], []
    for i in range(8):
        pu = 'pu%02d' % i
        pl = i + 1
        parts.append(['M1', pu, pl, 1, 100.0])
        units.append(['M1', pu, 0, pl, 'TFT_Unit_Test', 1,
                      1 if i == 0 else 0, 'TFT_Item_Test' if i == 0 else ''])
    wcsv(snap + '/participants.csv',
         ['match_id', 'puuid', 'placement', 'units_n', 'time_eliminated'], parts)
    wcsv(snap + '/units.csv',
         ['match_id', 'puuid', 'unit_seq', 'placement', 'character_id', 'tier',
          'item_n', 'items'], units)
    wcsv(snap + '/items.csv',
         ['match_id', 'puuid', 'unit_seq', 'item_slot', 'item'],
         [['M1', 'pu00', 0, 1, 'TFT_Item_Test']])
    wcsv(snap + '/traits.csv',
         ['match_id', 'puuid', 'placement', 'trait', 'num_units', 'style'],
         [['M1', 'pu00', 1, 'DA_KDA19', 2, 1]])
    import duckdb
    pdir = os.path.join(root, 'store', 'v2', 'fact_board', 'patch_id=tft_%s' % patch)
    os.makedirs(pdir, exist_ok=True)
    pq = os.path.join(pdir, 'part-0.parquet')
    con = duckdb.connect()
    con.execute('CREATE TABLE b(game VARCHAR, platform VARCHAR, match_id VARCHAR, '
                'puuid VARCHAR, patch_id VARCHAR, placement SMALLINT, top4 BOOLEAN, '
                'units_n SMALLINT, item_slot_n SMALLINT, trait_rows SMALLINT, '
                'trait_unique_n SMALLINT)')
    rows = [('tft', 'kr', 'M1', 'pu%02d' % i, 'tft:%s' % patch, i + 1, (i + 1) <= 4,
             1, 1 if i == 0 else 0, 1 if i == 0 else 0, 0) for i in range(8)]
    con.executemany('INSERT INTO b VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
    con.execute("COPY b TO '%s' (FORMAT PARQUET)" % pq.replace("'", "''"))
    con.close()


class Sandbox(object):
    def __init__(self, path):
        self.path = os.path.abspath(path)

    # ---------- 搭建 ----------
    def build(self, cal, dim_rows=None, provenance=None):
        if os.path.exists(self.path):
            shutil.rmtree(self.path)
        os.makedirs(self.path)
        shutil.copytree(os.path.join(LIVE, 'src'), os.path.join(self.path, 'src'),
                        ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(os.path.join(LIVE, 'experiments'), os.path.join(self.path, 'experiments'))
        for d in ('store/wiki', 'store/dim_v2', 'state', 'eval', 'reports', 'store/snapshots', 'raw'):
            os.makedirs(os.path.join(self.path, d), exist_ok=True)
        shutil.copy2(os.path.join(LIVE, 'store', 'wiki', 'ddragon_tft.json'),
                     os.path.join(self.path, 'store', 'wiki', 'ddragon_tft.json'))
        self.write_calendar(cal, dim_rows, provenance=provenance)
        return self

    def write_calendar(self, cal, dim_rows=None, provenance=None):
        """cal: [(YYYY-MM-DDTHH:MM:SS+08:00, '19.3')]；同步 config 与 patch 维表两处。

        生产既有条目（19.1/19.2，含 T0 来源字段）原样保留，只追加演练用的 19.3；
        新条目默认带演练占位来源，provenance 可按 patch 覆盖。
        """
        cfg = json.loads(json.dumps(CFG_BASE))
        base = json.loads(json.dumps(CFG_BASE['patch_calendar_ts']))
        have = {x['patch'] for x in base}
        for s, p in cal:
            if p in have:
                continue
            start = datetime.datetime.fromisoformat(s)
            entry = {
                'patch': p, 'start_cst': s,
                'source_url': 'https://example.invalid/drill/%s' % p,
                'source_sha256': '0' * 64,
                'first_match_ts': (start + datetime.timedelta(seconds=37)).isoformat(),
                'verified_by': 'DRILL', 'verified_at': '2027-01-01T00:00:00+08:00',
            }
            if provenance and p in provenance:
                entry.update(provenance[p])
            base.append(entry)
        cfg['patch_calendar_ts'] = base
        self.write_json('config.json', cfg)
        if dim_rows is None:
            dim_rows = [
                ['tft', 'tft:19.1', 'Set 19', '16.23', '2026-12-02', '2026-12-15', 'x', '', ''],
                ['tft', 'tft:19.2', 'Set 19', '16.24', '2026-12-16', '', 'x', '', ''],
            ]
        with open(os.path.join(self.path, 'store', 'dim_v2', 'patch_calendar.csv'), 'w',
                  encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(['game', 'patch_id', 'season_label', 'official_version', 'start_date',
                        'end_date', 'date_basis', 'data_url', 'note'])
            w.writerows(dim_rows)

    # ---------- 样本 ----------
    def gen_snapshot(self, dt_name, segments):
        """segments: [(first_dt, n_matches, n_days)]，按天均匀铺开。"""
        snap = os.path.join(self.path, 'store', 'snapshots', 'dt=%s' % dt_name)
        os.makedirs(snap, exist_ok=True)
        M, P, U, I, T = [], [], [], [], []
        seq = 0
        for first, n, days in segments:
            for k in range(n):
                seq += 1
                mid = 'D19%06d' % seq
                day = k % max(1, days)
                ts = ms(first + datetime.timedelta(days=day, seconds=(k * 37) % 3600))
                M.append([mid, ts, '19.3.0000000', 19, 1100, 1800, 'riot_match_v1'])
                for pi in range(8):
                    # 名次是 1..8 的轮换（每局必备）；arm 指派用确定性伪随机，
                    # 与名次解耦，否则每局构成相同会让簇稳健 SE 恒为 0（MDE80 自检直接失败）
                    pl = (k * 5 + pi * 3) % 8 + 1
                    pu = 'pu%02d' % pi
                    rnd = random.Random((k * 131 + pi * 17 + 7) * 2654435761 % (2 ** 31))
                    n_it = 3 if rnd.random() < 0.5 else 2
                    cost5 = rnd.random() < 0.5
                    trait_n = 6 if rnd.random() < 0.5 else 4
                    units = [COST5[(k + pi) % len(COST5)] if cost5 else COST4[(k + pi) % len(COST4)]]
                    units.append(GAIN_UNITS[(k + pi) % len(GAIN_UNITS)])
                    unit_rows = []
                    for ui, cid in enumerate(units):
                        its = [ITEMS[(k + pi + j) % len(ITEMS)] for j in range(n_it)] if ui == 0 else []
                        unit_rows.append((ui, cid, its))
                        for slot, it in enumerate(its, 1):
                            I.append([mid, pu, ui, slot, it])
                        U.append([mid, pu, ui, pl, cid, 1, len(its), '|'.join(its)])
                    P.append([mid, pu, pl, 9, 0, 30, 1799.0, '', len(unit_rows), 'DA_KDA19:%d' % trait_n])
                    T.append([mid, pu, pl, 'DA_KDA19', trait_n, 3])
        self.write_csv(os.path.join(snap, 'matches.csv'),
                       ['match_id', 'game_datetime', 'game_version', 'tft_set', 'queue_id',
                        'game_length', 'source'], M)
        self.write_csv(os.path.join(snap, 'participants.csv'),
                       ['match_id', 'puuid', 'placement', 'level', 'gold_left', 'last_round',
                        'time_eliminated', 'augments', 'units_n', 'traits'], P)
        self.write_csv(os.path.join(snap, 'units.csv'),
                       ['match_id', 'puuid', 'unit_seq', 'placement', 'character_id', 'tier',
                        'item_n', 'items'], U)
        self.write_csv(os.path.join(snap, 'items.csv'),
                       ['match_id', 'puuid', 'unit_seq', 'item_slot', 'item'], I)
        self.write_csv(os.path.join(snap, 'traits.csv'),
                       ['match_id', 'puuid', 'placement', 'trait', 'num_units', 'style'], T)
        return snap

    def write_reports(self, ver, main_n, drop_n_from=()):
        pages = ['index.html', 'collect.html', 'quality.html', 'portal.html', 'quick.html',
                 'guide.html', 'set19-stats.html', 'lineups.html', 'lineups_detail.html',
                 'item_scores.html', 'deviations.html', 'jjc.html']
        for name in pages:
            if name in drop_n_from:
                body = '<p>版本 %s</p>' % ver
            else:
                body = '<p>版本 %s · 主口径 %s 局</p>' % (ver, format(main_n, ','))
            with open(os.path.join(self.path, 'reports', name), 'w', encoding='utf-8') as f:
                f.write('<!doctype html><meta charset="utf-8"><title>%s</title>%s' % (name, body))

    # ---------- 执行 ----------
    def run(self, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TZ='Asia/Shanghai')
        p = subprocess.run([sys.executable] + list(args), cwd=self.path, env=env,
                           capture_output=True, text=True)
        return p.returncode, (p.stdout + p.stderr).strip()

    def accept_baseline(self, reason):
        """runbook 里的人工 accept 手工步骤：把 eval 产物写成正式基线。"""
        m = self.read_json('eval/metrics.json')
        slice_sha = sha256(os.path.join(self.path, 'eval', 'slice.json'))
        self.write_json('state/g7_baseline.json', {
            'slice_sha256': slice_sha, 'result_hash': m['result_hash'],
            'recorded_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
            'reason': reason, 'deviations': ['D50']})

    def make_publishable(self):
        """补齐发布链路的其余产物（manifest / hypotheses / qbudget），
        让 release_check 的失败原因只剩“版本与时间”这一类。"""
        sl = os.path.join(self.path, 'eval', 'slice.json')
        sha = sha256(sl)
        n = len(json.load(open(sl, encoding='utf-8'))['match_ids'])
        m = self.read_json('eval/metrics.json')
        self.write_json('eval/hypotheses.json', {
            'meta': {'slice_sha256': sha, 'slice_matches': n,
                     'snapshot': 'dt=synthetic', 'result_hash': m['result_hash']},
            'H1': {'unit': 'player-match', 'verdict': 'exploratory_only'}})
        self.write_json('state/qbudget.json', {
            'meta': {'slice_sha256': sha, 'result_hash': m['result_hash']},
            'r': 9, 'L_v': 20, 'q_target': 0.05, 'd': 0,
            'q_current': 0.1, 'q_gate': 0.05})
        self.run('src/manifest.py')

    def release_probe(self, ver, main_n, drop_n_from=(), now=None):
        """写报告 → 重建 manifest → 跑 release_check，返回 (rc, 输出)。"""
        self.write_reports(ver, main_n, drop_n_from=drop_n_from)
        self.make_publishable()
        args = ['src/release_check.py']
        if now is not None:
            args += ['--now', now.isoformat()]
        return self.run(*args)

    # ---------- IO ----------
    def write_csv(self, path, header, rows):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='') as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    def write_json(self, rel, obj):
        p = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)

    def read_json(self, rel):
        return json.load(open(os.path.join(self.path, rel), encoding='utf-8'))

    def exists(self, rel):
        return os.path.exists(os.path.join(self.path, rel))


class Recorder(object):
    def __init__(self):
        self.steps = []

    def add(self, sid, title, cmd, expected, actual, status, gap=None):
        self.steps.append({'id': sid, 'title': title, 'cmd': cmd, 'expected': expected,
                           'actual': actual, 'status': status, 'gap': gap})
        mark = {'PASS': 'PASS', 'GAP': 'GAP ', 'FAIL': 'FAIL', 'BLOCK': 'BLK '}[status]
        print('[%s] %-4s %s' % (mark, sid, title))
        print('         cmd: %s' % cmd)
        print('         期望: %s' % expected)
        print('         实际: %s' % actual)

    def gaps(self):
        return [s for s in self.steps if s['status'] == 'GAP']

    def counts(self):
        c = {}
        for s in self.steps:
            c[s['status']] = c.get(s['status'], 0) + 1
        return c


def ok(rec, sid, title, cmd, expected, actual):
    rec.add(sid, title, cmd, expected, actual, 'PASS')


def gap(rec, sid, title, cmd, expected, actual, gid):
    rec.add(sid, title, cmd, expected, actual, 'GAP', gid)


def tail(text, n=3):
    lines = [x for x in text.splitlines() if x.strip()]
    return ' / '.join(lines[-n:]) if lines else '(空输出)'


# ---------------------------------------------------------------- A/B/C 组
def group_abc(rec, root):
    # 19.3 未上线：数据只有 19.2，日历已写 19.3（T-1 提前写日历是 runbook 允许的）
    sb = Sandbox(os.path.join(root, 's_abc')).build(
        [(T0_OK.isoformat(), '19.3')],
        dim_rows=[['tft', 'tft:19.1', 'Set 19', '16.23', '2026-12-02', '2026-12-15', 'x', '', ''],
                  ['tft', 'tft:19.2', 'Set 19', '16.24', '2026-12-16', '2027-01-06', 'x', '', ''],
                  ['tft', 'tft:19.3', 'Set 19', '16.25', '2027-01-07', '', 'x', '', '']])
    sb.gen_snapshot('2026-12-31', [(datetime.datetime(2026, 12, 20, 12, tzinfo=CST), 200, 3)])

    rc, out = sb.run('src/eval.py')
    # A1 日历可解析
    rc2, out2 = sb.run('-c', "import sys; sys.path.insert(0,'src'); import patch_util;"
                            "print([(str(s), p) for s, p in patch_util.CAL])")
    want = "('2027-01-07 05:00:00+08:00', '19.3')"
    if rc2 == 0 and want in out2:
        ok(rec, 'A1', '19.3 日历进入 patch_util.CAL 且末项为 T0', 'python3 -c "import patch_util; print(CAL)"',
           '末项 %s' % want, tail(out2, 1)[:160])
    else:
        rec.add('A1', '19.3 日历进入 patch_util.CAL 且末项为 T0', 'python3 src/eval.py',
                '末项 %s' % want, tail(out2, 1)[:160], 'FAIL')

    # A2 归属边界：T0 前后 1 秒分属不同 patch
    rc3, out3 = sb.run('-c', (
        "import sys, datetime; sys.path.insert(0,'src'); import patch_util\n"
        "CST = datetime.timezone(datetime.timedelta(hours=8))\n"
        "b = int(datetime.datetime(2027,1,7,4,59,59,tzinfo=CST).timestamp()*1000)\n"
        "a = int(datetime.datetime(2027,1,7,5,0,0,tzinfo=CST).timestamp()*1000)\n"
        "print('before_T0', patch_util.patch_of(b), 'at_T0', patch_util.patch_of(a))"))
    if 'before_T0 19.2 at_T0 19.3' in out3:
        ok(rec, 'A2', '归属边界按 CST 时间戳严格切在 T0', 'patch_of(T0-1s) / patch_of(T0)',
           'before_T0 19.2 at_T0 19.3', out3.strip().splitlines()[-1])
    else:
        rec.add('A2', '归属边界按 CST 时间戳严格切在 T0', 'patch_of(T0-1s) / patch_of(T0)',
                'before_T0 19.2 at_T0 19.3', tail(out3, 1), 'FAIL')

    # A3 上线前：19.3 无数据 → 主口径仍是 19.2（不能提前切）
    m = sb.read_json('eval/metrics.json') if sb.exists('eval/metrics.json') else {}
    g0 = (m.get('gates') or {}).get('G0_single_patch', {})
    g5 = (m.get('gates') or {}).get('G5_patches', {})
    if g0.get('patch') == '19.2' and g5.get('n_patches') == 0:
        ok(rec, 'A3', '上线前 eval 不会把 19.2 对局算成 19.3', 'python3 src/eval.py',
           'G0.patch=19.2；G5 由数据复算（小样本 → 0/2，非写死 1/2）',
           'G0.patch=%s G5=%s patch_counts=%s' % (g0.get('patch'), g5,
                                                 (m.get('meta') or {}).get('patch_counts')))
    else:
        rec.add('A3', '上线前 eval 不会把 19.2 对局算成 19.3', 'python3 src/eval.py',
                'G0.patch=19.2 且 G5.n_patches=0',
                'G0.patch=%s G5=%s' % (g0.get('patch'), g5), 'FAIL')

    # C1 日历已写到 T0 之后，19.2 报告是否还能发（期望：仍应能发 19.2）
    n192 = g0.get('n_in_slice') or 200
    sb.accept_baseline('演练：19.2 基线')
    sb.run('src/eval.py')
    rc5, out5 = sb.release_probe('19.2', n192, now=NOW_BEFORE_T0)
    bad5 = [x for x in ENV_BAD_TOKENS if x in out5]
    if rc5 == 0:
        ok(rec, 'C1', 'T0 前（日历已含 19.3）19.2 报告仍可发布', 'python3 src/release_check.py',
           'RELEASE_OK（exit 0）', 'RELEASE_OK')
    elif bad5:
        rec.add('C1', 'T0 前 19.2 报告仍可发布', 'python3 src/release_check.py',
                'RELEASE_OK', '演练环境自身不完整（%s）：%s' % (bad5, tail(out5, 1)[:160]), 'FAIL')
    else:
        gap(rec, 'C1', 'T0 前（日历已含 19.3）19.2 报告仍可发布', 'python3 src/release_check.py',
            'RELEASE_OK（exit 0）', 'RELEASE_FAIL：%s' % tail(out5, 1)[:240], 'GAP-01')

    # C2 T0 前把报告写成 19.3：期望拦下（未到上线时刻不得发布）
    rc6, out6 = sb.release_probe('19.3', n192, now=NOW_BEFORE_T0)
    bad6 = [x for x in ENV_BAD_TOKENS if x in out6]
    if rc6 != 0 and not bad6:
        ok(rec, 'C2', 'T0 前发布 19.3 报告被拦（fail-closed）', 'python3 src/release_check.py',
           'RELEASE_FAIL', tail(out6, 1)[:200])
    elif bad6:
        rec.add('C2', 'T0 前发布 19.3 报告被拦', 'python3 src/release_check.py',
                'RELEASE_FAIL（仅因时间门）', '演练环境自身不完整（%s）' % bad6, 'FAIL')
    else:
        gap(rec, 'C2', 'T0 前发布 19.3 报告被拦（fail-closed）', 'python3 src/release_check.py',
            'RELEASE_FAIL（now=%s < T0=%s）' % (NOW_BEFORE_T0.isoformat(), T0_OK.isoformat()),
            'RELEASE_OK（exit 0）—— 未到上线时刻也能发 19.3', 'GAP-02')

    # C3 T0 写错（照搬 19.2 的 05:00）：能否被发现
    # 来源证据仍是真实首场 2027-01-07 05:00:37，与写错的 T0 相差 24h00m37s > 24h 采集窗口
    sb2 = Sandbox(os.path.join(root, 's_c3')).build(
        [(T0_EARLY.isoformat(), '19.3')],
        provenance={'19.3': {'first_match_ts': (T0_OK + datetime.timedelta(seconds=37)).isoformat()}})
    sb2.gen_snapshot('2027-01-07', [(datetime.datetime(2027, 1, 6, 20, tzinfo=CST), 40, 1)])
    rc7, out7 = sb2.run('src/eval.py')
    if sb2.exists('eval/metrics.json'):
        m2 = sb2.read_json('eval/metrics.json')
        counts = (m2.get('meta') or {}).get('patch_counts') or {}
        t0st = (m2.get('meta') or {}).get('t0_check') or {}
    else:
        counts, t0st = {}, {}
    if rc7 != 0 and not counts:
        ok(rec, 'C3', 'T0 写错必须能被发现（T0 只能来自公告+首场对局）', 'python3 src/eval.py',
           'T0 无法通过来源校验（退出非 0）', 'rc=%s %s' % (rc7, tail(out7, 2)[:200]))
    elif counts.get('19.3'):
        gap(rec, 'C3', 'T0 写错必须能被发现（T0 只能来自公告+首场对局）', 'python3 src/eval.py',
            'T0 提前 24h 时拒绝归属 / 至少给出 T0 来源校验失败',
            'T0=%s 下 2027-01-06 20:00 CST 的对局被静默计入 19.3（patch_counts=%s），无 T0 来源校验'
            % (T0_EARLY.isoformat(), counts), 'GAP-03')
    elif t0st.get('status') != 'fail' or not any('T0_SUSPECT' in x for x in t0st.get('failures', [])):
        rec.add('C3', 'T0 写错必须能被发现', 'python3 src/eval.py',
                'T0_SUSPECT 且 19.3 不计入', 'patch_counts=%s t0_check=%s' % (counts, t0st), 'FAIL')
    else:
        ok(rec, 'C3', 'T0 写错必须能被发现', 'python3 src/eval.py',
           'T0_SUSPECT 且拒绝把 01-06 20:00 的 40 局算进 19.3',
           'patch_counts=%s t0_check=%s' % (counts, tail(str(t0st.get('failures')), 1)[:160]))

    # A4 上线后：加入 19.3 对局 → G0 切到 19.3，G5 由数据复算
    sb.gen_snapshot('2027-01-10', [(datetime.datetime(2026, 12, 20, 12, tzinfo=CST), 200, 3),
                                   (T0_OK, 200, 2)])
    rc8, out8 = sb.run('src/eval.py')
    m3 = sb.read_json('eval/metrics.json')
    g0b = (m3.get('gates') or {}).get('G0_single_patch', {})
    g5b = (m3.get('gates') or {}).get('G5_patches', {})
    if g0b.get('patch') == '19.3' and g5b.get('n_patches') == 0 and g5b.get('need') == 2:
        ok(rec, 'A4', '上线后主口径切到 19.3，G5 由数据复算', 'python3 src/eval.py',
           'G0.patch=19.3；G5 按局数计数（小样本 → 0/2）',
           'G0.patch=%s G5=%s patch_counts=%s'
           % (g0b.get('patch'), g5b, (m3.get('meta') or {}).get('patch_counts')))
    else:
        rec.add('A4', '上线后主口径切到 19.3，G5 由数据复算', 'python3 src/eval.py',
                'G0.patch=19.3 且 G5.n_patches=0', 'G0.patch=%s G5=%s' % (g0b.get('patch'), g5b), 'FAIL')

    # A5 发布口径版本解析：从 patch 维表按当前生效时刻取，不写死
    rc9, out9 = sb.run('-c', "import sys; sys.path.insert(0,'src'); import release_check;"
                            "print(release_check.version_meta(at='%s'))" % NOW_AFTER_T0.isoformat())
    if "('19.3', 'set19')" in out9:
        ok(rec, 'A5', 'release_check 版本/赛季由 patch 维表解析（19.3 / set19）',
           'release_check.version_meta(at=NOW_AFTER_T0)',
           "('19.3', 'set19')", tail(out9, 1))
    else:
        rec.add('A5', 'release_check 版本/赛季由 patch 维表解析', 'version_meta()',
                "('19.3', 'set19')", tail(out9, 1), 'FAIL')

    # B1 版本钉死：报告还是 19.2 → 必须失败（此时 now 已在 T0 之后）
    n193 = ((m3.get('gates') or {}).get('G0_single_patch') or {}).get('n_in_slice') or 400
    sb.accept_baseline('演练：切换后基线')
    sb.run('src/eval.py')
    rc10, out10 = sb.release_probe('19.2', n193, now=NOW_AFTER_T0)
    if rc10 != 0 and 'no_version' in out10:
        ok(rec, 'B1', '切换后报告未改版本 → RELEASE_FAIL', 'python3 src/release_check.py',
           'RELEASE_FAIL 且含 no_version', tail(out10, 1)[:200])
    else:
        rec.add('B1', '切换后报告未改版本 → RELEASE_FAIL', 'python3 src/release_check.py',
                'RELEASE_FAIL 且含 no_version', 'rc=%s %s' % (rc10, tail(out10, 1)), 'FAIL')

    # B2 报告全 19.3 → 通过
    rc11, out11 = sb.release_probe('19.3', n193, now=NOW_AFTER_T0)
    if rc11 == 0 and 'RELEASE_OK' in out11:
        ok(rec, 'B2', '报告版本与维表一致 → RELEASE_OK', 'python3 src/release_check.py',
           'RELEASE_OK', tail(out11, 1)[:200])
    else:
        rec.add('B2', '报告版本与维表一致 → RELEASE_OK', 'python3 src/release_check.py',
                'RELEASE_OK', 'rc=%s %s' % (rc11, tail(out11, 1)), 'FAIL')

    # B3 页面主口径与切片不一致 → PAGE_CHECK_FAIL
    sb.write_reports('19.3', n193, drop_n_from=('index.html',))
    rc12, out12 = sb.run('src/page_check.py')
    if rc12 != 0 and 'PAGE_CHECK_FAIL' in out12:
        ok(rec, 'B3', '页面主口径与 G0 切片不一致 → PAGE_CHECK_FAIL', 'python3 src/page_check.py',
           'PAGE_CHECK_FAIL', tail(out12, 2)[:200])
    else:
        rec.add('B3', '页面主口径与 G0 切片不一致 → PAGE_CHECK_FAIL', 'python3 src/page_check.py',
                'PAGE_CHECK_FAIL', 'rc=%s %s' % (rc12, tail(out12, 1)), 'FAIL')

    # B4 版本钉死残留扫描：发布链路里还有多少写死的 19.2
    rc13, out13 = sb.run('-c', SCAN_192_SNIPPET)
    line = tail(out13, 1)
    n_hit = int(line.split()[1]) if line.startswith('HARDCODED') else -1
    if n_hit == 0:
        ok(rec, 'B4', '发布链路无写死的 19.2', '扫描 src 发布链路 19.2 字面量', '0 处', line[:200])
    else:
        gap(rec, 'B4', '发布链路无写死的 19.2（版本钉死残留）', '扫描 src 发布链路 19.2 字面量',
            '0 处', '%d 处未泛化：%s' % (n_hit, line.split('|', 1)[-1].strip()[:220]), 'GAP-08')

    # B5 日历双源：只改 config.json（eval 归属用）忘改 patch 维表（发布口径用）
    sb3 = Sandbox(os.path.join(root, 's_b5')).build(
        [(T0_OK.isoformat(), '19.3')],
        dim_rows=[['tft', 'tft:19.1', 'Set 19', '16.23', '2026-12-02', '2026-12-15', 'x', '', ''],
                  ['tft', 'tft:19.2', 'Set 19', '16.24', '2026-12-16', '', 'x', '', '']])
    sb3.gen_snapshot('2027-01-10', [(datetime.datetime(2026, 12, 20, 12, tzinfo=CST), 100, 2),
                                    (T0_OK, 100, 2)])
    sb3.run('src/eval.py')
    sb3.accept_baseline('演练：B5 基线')
    sb3.run('src/eval.py')
    m5 = sb3.read_json('eval/metrics.json')
    g05 = (m5.get('gates') or {}).get('G0_single_patch', {})
    n5 = g05.get('n_in_slice') or 100
    rc14, out14 = sb3.release_probe('19.2', n5, now=NOW_AFTER_T0)
    if rc14 == 0 and g05.get('patch') == '19.3':
        gap(rec, 'B5', '日历双源不一致必须被检出（归属用 config、发布口径用维表）',
            'config 有 19.3 / 维表无 19.3 → python3 src/release_check.py',
            'RELEASE_FAIL（数据 19.3 而发布口径 19.2，口径错配）',
            'RELEASE_OK：eval G0.patch=%s，但 report 写 19.2 仍通过（%s）'
            % (g05.get('patch'), tail(out14, 1)[:120]), 'GAP-07')
    else:
        ok(rec, 'B5', '日历双源不一致被检出', 'config 有 19.3 / 维表无 19.3 → release_check',
           'RELEASE_FAIL', 'rc=%s G0.patch=%s' % (rc14, g05.get('patch')))



# ---------------------------------------------------------------- D/E 组
def group_de(rec, root):
    # D1：19.3 已有 5,700 局但只跨 2 个自然日（远低于 ≥7 天 / coverage_ratio ≥0.70）
    sb = Sandbox(os.path.join(root, 's_d')).build([(T0_OK.isoformat(), '19.3')])
    sb.gen_snapshot('2027-01-12', [(datetime.datetime(2026, 12, 16, 5, tzinfo=CST), 6096, 22),
                                   (T0_OK, 5700, 2)])
    sb.run('src/eval.py')  # 首次无基线 → G7 fail，然后按 runbook 人工 accept
    sb.accept_baseline('演练：D 组基线')
    rc, out = sb.run('src/eval.py')
    m = sb.read_json('eval/metrics.json')
    v = sb.read_json('eval/verdict.json')
    g5 = (m.get('gates') or {}).get('G5_patches', {})
    if g5.get('n_patches') == 1:
        ok(rec, 'D1', '19.3 只有 2 个自然日 → 不算第 2 个完整 patch', 'python3 src/eval.py',
           'G5.n_patches=1（exploratory_only）', 'G5=%s verdict=%s' % (g5, v.get('verdict')))
    else:
        gap(rec, 'D1', '19.3 只有 2 个自然日 → 不算第 2 个完整 patch', 'python3 src/eval.py',
            'G5.n_patches=1（完整 patch 需 ≥7 天且 coverage_ratio ≥0.70，见 TFT-HARNESS-V1 §5.4）',
            'G5=%s verdict=%s（仅按局数 ≥5,600 计数，天数/覆盖率未进代码）'
            % (g5, v.get('verdict')), 'GAP-04')

    # D2：19.3 差 1 局未到样本门 → 仍是 1 个完整 patch（G2 降级正确）
    sb2 = Sandbox(os.path.join(root, 's_d2')).build([(T0_OK.isoformat(), '19.3')])
    sb2.gen_snapshot('2027-01-12', [(datetime.datetime(2026, 12, 16, 5, tzinfo=CST), 6096, 22),
                                    (T0_OK, 5599, 9)])
    sb2.run('src/eval.py')
    sb2.accept_baseline('演练：D2 基线')
    rc2, out2 = sb2.run('src/eval.py')
    m2 = sb2.read_json('eval/metrics.json')
    v2 = sb2.read_json('eval/verdict.json')
    g2 = (m2.get('gates') or {}).get('G5_patches', {})
    if g2.get('n_patches') == 1 and v2.get('verdict') == 'exploratory_only':
        ok(rec, 'D2', '19.3 差 1 局未过样本门 → 降级 exploratory_only', 'python3 src/eval.py',
           'G5.n_patches=1 且 verdict=exploratory_only', 'G5=%s verdict=%s' % (g2, v2.get('verdict')))
    else:
        rec.add('D2', '19.3 差 1 局未过样本门 → 降级 exploratory_only', 'python3 src/eval.py',
                'n_patches=1 且 exploratory_only', 'G5=%s verdict=%s' % (g2, v2.get('verdict')), 'FAIL')

    # E1：覆盖起点不可证 → 契约要求 N_complete/coverage 落字段并锁死判级
    keys = set((m.get('gates') or {}).keys()) | set((m.get('meta') or {}).keys())
    has_cov = any('coverage' in k or 'n_complete' in k.lower() for k in keys)
    if has_cov:
        ok(rec, 'E1', '评估产物含覆盖起点/完整性字段', 'python3 src/eval.py → metrics.json 键',
           'coverage_ratio / n_complete 字段存在', '实际键：%s' % sorted(keys))
    else:
        gap(rec, 'E1', '覆盖起点不可证时的 N_complete 处理', 'python3 src/eval.py → metrics.json 键',
            'metrics.meta 至少有 coverage_start_source / n_complete / coverage_ratio，'
            '起点不可证时 n_complete=0 并把 G5 锁在 exploratory_only',
            '无任何 coverage/n_complete 字段（现有键：%s）' % ','.join(sorted(keys)), 'GAP-05')


# ---------------------------------------------------------------- F 组（G7）
def group_f(rec, root):
    sb = Sandbox(os.path.join(root, 's_f')).build([(T0_OK.isoformat(), '19.3')])
    sb.gen_snapshot('2027-01-10', [(datetime.datetime(2026, 12, 20, 12, tzinfo=CST), 120, 2),
                                   (T0_OK, 120, 2)])
    # F1 无基线 → fail-closed
    rc, out = sb.run('src/eval.py')
    m = sb.read_json('eval/metrics.json')
    g7 = (m.get('gates') or {}).get('G7_reproducible', {})
    if g7.get('status') == 'fail' and g7.get('reason') == 'baseline_missing':
        ok(rec, 'F1', '缺持久基线 → G7 fail-closed', 'python3 src/eval.py',
           'G7.status=fail reason=baseline_missing', 'reason=%s verdict=%s'
           % (g7.get('reason'), sb.read_json('eval/verdict.json').get('verdict')))
    else:
        rec.add('F1', '缺持久基线 → G7 fail-closed', 'python3 src/eval.py',
                'fail/baseline_missing', 'G7=%s' % g7, 'FAIL')

    # F2 人工 accept 后同 slice 复跑 → pass（真复现）
    sb.accept_baseline('演练：人工 accept（同 slice 复现）')
    sb.run('src/eval.py')
    m2 = sb.read_json('eval/metrics.json')
    g72 = (m2.get('gates') or {}).get('G7_reproducible', {})
    if g72.get('status') == 'pass' and not g72.get('warning'):
        ok(rec, 'F2', '人工 accept 后同 slice 复跑 → G7 pass（真复现）', 'python3 src/eval.py',
           'G7.status=pass 无 warning', 'G7=%s' % {'status': g72.get('status'), 'warning': g72.get('warning')})
    else:
        rec.add('F2', '人工 accept 后同 slice 复跑 → G7 pass', 'python3 src/eval.py',
                'pass 无 warning', 'G7=%s' % g72, 'FAIL')

    # F3 同 slice 异 result_hash → fail（非确定性，不许用改基线掩盖）
    base = sb.read_json('state/g7_baseline.json')
    base['result_hash'] = 'f' * 64
    sb.write_json('state/g7_baseline.json', base)
    sb.run('src/eval.py')
    g73 = (sb.read_json('eval/metrics.json').get('gates') or {}).get('G7_reproducible', {})
    if g73.get('status') == 'fail' and g73.get('reason') == 'result_hash_mismatch':
        ok(rec, 'F3', '同 slice 异 result_hash → G7 fail（非确定性）', '改基线 result_hash 后跑 eval.py',
           'fail/result_hash_mismatch', 'reason=%s' % g73.get('reason'))
    else:
        rec.add('F3', '同 slice 异 result_hash → G7 fail', '改基线 result_hash 后跑 eval.py',
                'fail/result_hash_mismatch', 'G7=%s' % g73, 'FAIL')

    # F4 slice 变化 → pass + G7_SLICE_CHANGED + 写 next，正式基线不动（等人 accept）
    sb.accept_baseline('演练：F4 前重置基线')
    before = sha256(os.path.join(sb.path, 'state', 'g7_baseline.json'))
    sb.gen_snapshot('2027-01-10', [(datetime.datetime(2026, 12, 20, 12, tzinfo=CST), 120, 2),
                                   (T0_OK, 120, 2)])
    # 追加 1 局 19.3 → slice 变化
    with open(os.path.join(sb.path, 'store', 'snapshots', 'dt=2027-01-10', 'matches.csv'), 'a',
              encoding='utf-8') as f:
        f.write('D19EXTRA1,%d,19.3.0000000,19,1100,1800,riot_match_v1\n' % ms(T0_OK + datetime.timedelta(days=1)))
    rc4, out4 = sb.run('src/eval.py')
    g74 = (sb.read_json('eval/metrics.json').get('gates') or {}).get('G7_reproducible', {})
    after = sha256(os.path.join(sb.path, 'state', 'g7_baseline.json'))
    next_exists = sb.exists('state/g7_baseline.next.json')
    if (g74.get('status') == 'pass' and g74.get('warning') == 'G7_SLICE_CHANGED'
            and next_exists and before == after):
        ok(rec, 'F4', 'slice 变化 → pass + G7_SLICE_CHANGED，正式基线不被自动覆盖',
           '追加 1 局后跑 eval.py', 'status=pass warning=G7_SLICE_CHANGED next 已写、正式基线 sha 不变',
           'warning=%s next=%s baseline_unchanged=%s' % (g74.get('warning'), next_exists, before == after))
    else:
        rec.add('F4', 'slice 变化 → pass + G7_SLICE_CHANGED，正式基线不被自动覆盖', '追加 1 局后跑 eval.py',
                'pass + warning + next 写出 + 基线不变',
                'G7=%s next=%s unchanged=%s' % (g74, next_exists, before == after), 'FAIL')

    # F5 人工 accept：走正式入口（带署名/时间戳、成功后清 next）→ 复跑无 warning
    rc_acc, out_acc = sb.run('src/g7_accept.py',
                             '--from', 'state/g7_baseline.next.json',
                             '--by', 'DRILL',
                             '--note', '演练：正式 accept（F5）')
    sb.run('src/eval.py')
    g75 = (sb.read_json('eval/metrics.json').get('gates') or {}).get('G7_reproducible', {})
    if rc_acc == 0 and g75.get('status') == 'pass' and not g75.get('warning'):
        ok(rec, 'F5', '人工 accept（正式入口 next → 正式基线）后复跑 → G7 pass 无 warning',
           'python3 src/g7_accept.py --from state/g7_baseline.next.json --by DRILL --note ... && python3 src/eval.py',
           'accept 成功；status=pass 无 warning',
           'accept_rc=%s status=%s warning=%s' % (rc_acc, g75.get('status'), g75.get('warning')))
    else:
        rec.add('F5', '人工 accept 后复跑 → G7 pass',
                'python3 src/g7_accept.py ... && python3 src/eval.py',
                'accept rc=0 且 pass 无 warning',
                'accept_rc=%s %s G7=%s' % (rc_acc, tail(out_acc, 1)[:120], g75), 'FAIL')

    # F6 accept 留痕/命令/next 清理：基线必须有署名与时间戳，accept 后 next 不得残留
    base_obj = sb.read_json('state/g7_baseline.json')
    bkeys = set(base_obj.keys())
    want = {'accepted_by', 'accepted_at', 'accepted_note'}
    next_left = sb.exists('state/g7_baseline.next.json')
    if (want <= bkeys and str(base_obj.get('accepted_by') or '').strip()
            and str(base_obj.get('accepted_at') or '').strip() and not next_left):
        ok(rec, 'F6', '人工 accept 有留痕字段且 next 残留已清',
           'state/g7_baseline.json 键 + accept 后 next 是否残留',
           '基线含 accepted_by/accepted_at/accepted_note；next 不存在',
           'by=%s at=%s next_exists=%s' % (base_obj.get('accepted_by'),
                                           base_obj.get('accepted_at'), next_left))
    else:
        gap(rec, 'F6', '人工 accept 无留痕、无命令、next 可与正式基线并存',
            'state/g7_baseline.json 键 + 复跑后 next 是否残留',
            '基线含 accepted_by/accepted_at/accepted_note；accept 由脚本执行并删除 next',
            '基线键=%s；accept 后 next 仍存在=%s'
            % (sorted(bkeys), next_left), 'GAP-06')

    # F7 基线 reason 空 → fail-closed
    b = sb.read_json('state/g7_baseline.json')
    b['reason'] = '   '
    sb.write_json('state/g7_baseline.json', b)
    sb.run('src/eval.py')
    g77 = (sb.read_json('eval/metrics.json').get('gates') or {}).get('G7_reproducible', {})
    if g77.get('status') == 'fail' and g77.get('reason') == 'baseline_reason_empty':
        ok(rec, 'F7', '基线 reason 为空 → G7 fail-closed', '把基线 reason 置空后跑 eval.py',
           'fail/baseline_reason_empty', 'reason=%s' % g77.get('reason'))
    else:
        rec.add('F7', '基线 reason 为空 → G7 fail-closed', '把基线 reason 置空后跑 eval.py',
                'fail/baseline_reason_empty', 'G7=%s' % g77, 'FAIL')


# ---------------------------------------------------------------- G 组（审计门）
def group_g(rec, root):
    sb = Sandbox(os.path.join(root, 's_g')).build([(T0_OK.isoformat(), '19.3')])
    sb.gen_snapshot('2027-01-10', [(datetime.datetime(2026, 12, 20, 12, tzinfo=CST), 80, 2),
                                   (T0_OK, 80, 2)])
    sb.run('src/eval.py')
    sb.accept_baseline('演练：G 组基线')
    sb.run('src/eval.py')
    rc_h, out_h = sb.run('src/hypotheses.py')
    rc_q, out_q = sb.run('src/qbudget.py')
    rc_a, out_a = sb.run('src/audit.py')
    if rc_a != 0 and 'v2_board_missing' in out_a:
        ok(rec, 'G1', '隔离最小样本上 audit 缺 board 层 → AUDIT_FAIL（fail-closed）',
           'python3 src/audit.py', 'AUDIT_FAIL 且含 v2_board_missing', tail(out_a, 1)[:220])
    else:
        rec.add('G1', '隔离最小样本上 audit fail-closed', 'python3 src/audit.py',
                'AUDIT_FAIL 且含 v2_board_missing', 'rc=%s %s' % (rc_a, tail(out_a, 1)), 'FAIL')

    # G2 演练链路本身：eval → hypotheses → qbudget 是否在 19.3 样本上自洽
    if rc_h == 0 and rc_q == 0:
        q = sb.read_json('state/qbudget.json')
        ok(rec, 'G2', '19.3 样本上 eval→hypotheses→qbudget 链路自洽', 'python3 src/hypotheses.py && python3 src/qbudget.py',
           'hypotheses 产物含 meta.slice_sha256；qbudget d=0 / q_current=0.1',
           'd=%s q_current=%s q_gate=%s' % (q.get('d'), q.get('q_current'), q.get('q_gate')))
    else:
        rec.add('G2', 'eval→hypotheses→qbudget 链路自洽', 'python3 src/hypotheses.py && python3 src/qbudget.py',
                '两条命令 exit 0', 'hypotheses rc=%s %s | qbudget rc=%s %s'
                % (rc_h, tail(out_h, 1), rc_q, tail(out_q, 1)), 'FAIL')

    # G3 audit 隔离根/子集模式：补齐 board 层可 AUDIT_PASS；缺快照给错误码不抛栈
    subset = os.path.join(root, 's_g3_subset')
    build_audit_subset(subset, patch='19.3')
    rc_sub, out_sub = sb.run('src/audit.py', '--root', subset)
    empty = os.path.join(root, 's_g3_empty')
    os.makedirs(empty, exist_ok=True)
    rc_empty, out_empty = sb.run('src/audit.py', '--root', empty)
    if (rc_sub == 0 and 'AUDIT_PASS' in out_sub and rc_empty == 2
            and 'AUDIT_FAIL no_snapshot' in out_empty
            and 'Traceback' not in out_empty):
        ok(rec, 'G3', 'audit 支持隔离根/子集快照，缺快照给错误码不抛栈',
           'python3 src/audit.py --root <subset> / --root <empty>',
           'subset=AUDIT_PASS；empty=AUDIT_FAIL no_snapshot（exit 2）',
           '%s | %s' % (tail(out_sub, 1)[:130], tail(out_empty, 1)[:80]))
    else:
        rec.add('G3', 'audit 隔离根/子集模式', 'python3 src/audit.py --root ...',
                'subset AUDIT_PASS 且 empty AUDIT_FAIL no_snapshot(exit 2)',
                'rc_sub=%s %s | rc_empty=%s %s'
                % (rc_sub, tail(out_sub, 1)[:100], rc_empty, tail(out_empty, 1)[:100]),
                'FAIL')


def main():
    global CFG_BASE
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='/tmp/patch193_drill')
    ap.add_argument('--json', default='')
    a = ap.parse_args()
    os.makedirs(a.root, exist_ok=True)
    CFG_BASE = json.load(open(os.path.join(LIVE, 'config.json'), encoding='utf-8'))

    before = prod_fingerprint()
    rec = Recorder()
    print('=== 19.3 切换演练（隔离沙盒）root=%s' % a.root)
    print('T0(演练) = %s   当前时刻(演练) = %s' % (T0_OK.isoformat(), NOW_BEFORE_T0.isoformat()))
    group_abc(rec, a.root)
    group_de(rec, a.root)
    group_f(rec, a.root)
    group_g(rec, a.root)
    after = prod_fingerprint()
    changed = [k for k in before if before[k] != after.get(k)]
    rec.add('S0', '演练全程未改动生产 state/raw/config',
            'sha256 对比 %d 个生产文件 + raw/matches.json 大小' % len(before),
            '全部一致', '一致' if not changed else '变化：%s' % changed,
            'PASS' if not changed else 'FAIL')

    c = rec.counts()
    print('\n=== 汇总：%s' % ' '.join('%s=%d' % (k, c[k]) for k in sorted(c)))
    gids = sorted({s['gap'] for s in rec.gaps()})
    print('=== 缺口 %d 个：%s' % (len(gids), ', '.join(gids)))
    for s in rec.gaps():
        print('  %s %s %s' % (s['gap'], s['id'], s['title']))
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        json.dump({'generated_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                   't0_drill': T0_OK.isoformat(), 'now_drill': NOW_BEFORE_T0.isoformat(),
                   'steps': rec.steps, 'counts': c, 'gaps': gids},
                  open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('=== 结果写入 %s' % a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
