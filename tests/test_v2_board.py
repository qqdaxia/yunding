#!/usr/bin/env python3
"""board 表（对局 × 玩家）生产化回归测试（2027-01-01）。

锁五件事：
  1) 行数与分母：board 行数 = 主口径切片局数 × 8（19.2 冻结口径 9,286 → 74,288）；
     每局 8 人、名次 1..8 各一次，且 board 的局集与 eval/slice.json 完全一致。
  2) 主键唯一：(game, platform, match_id, puuid) 无重复；单 patch。
  3) 与快照对账：participants 键集、units/item_slot/traits 行数与 store/snapshots 逐项相等。
  4) 重建幂等：同一 raw 重跑两次，content_sha256 与 parquet 字节一致。
  5) 泄漏字段禁入：列名过 src/leak_guard.py 规范化集合，命中即失败（LK-01 / D52）。

公开副本没有 raw/、state/、store/snapshots/、eval/slice.json，相关用例自动 skip；
只读 board parquet 的用例在两种副本都跑。

用法：
  python3 -m pytest tests/test_v2_board.py -q
"""
import glob
import hashlib
import json
import os
import subprocess
import sys

import pytest

duckdb = pytest.importorskip('duckdb')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import leak_guard  # noqa: E402

BOARD_GLOB = os.path.join(ROOT, 'store', 'v2', 'fact_board', 'patch_id=*', 'part-*.parquet')
SLICE = os.path.join(ROOT, 'eval', 'slice.json')
HYP = os.path.join(ROOT, 'eval', 'hypotheses.json')
RAW = os.path.join(ROOT, 'raw', 'matches.json')
DB = os.path.join(ROOT, 'state', 'v2_board', 'tft_v2.duckdb')
BUILD = os.path.join(ROOT, 'state', 'v2_board', 'build.json')
SNAPS = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*')))

HAS_BOARD = bool(glob.glob(BOARD_GLOB))
HAS_SLICE = os.path.exists(SLICE)
HAS_RAW = os.path.exists(RAW)
HAS_DB = os.path.exists(DB)
HAS_SNAP = bool(SNAPS)

needs_board = pytest.mark.skipif(not HAS_BOARD, reason='board parquet 未生成（先跑 src/build_v2_board.py）')
needs_slice = pytest.mark.skipif(not (HAS_BOARD and HAS_SLICE), reason='需要 board parquet + eval/slice.json')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def slice_ids():
    return sorted(str(x) for x in json.load(open(SLICE, encoding='utf-8'))['match_ids'])


def board_con():
    files = sorted(glob.glob(BOARD_GLOB))
    lit = '[' + ','.join("'" + f.replace("'", "''") + "'" for f in files) + ']'
    con = duckdb.connect()
    con.execute('CREATE VIEW b AS SELECT * FROM read_parquet(%s, hive_partitioning=false)' % lit)
    return con


@pytest.fixture(scope='module')
def con():
    c = board_con()
    yield c
    c.close()


# ---------------------------------------------------------------- 1. 行数与分母

@needs_board
def test_board_rows_equal_slice_times_eight(con):
    rows, matches = con.execute('SELECT count(*), count(DISTINCT match_id) FROM b').fetchone()
    assert rows == 8 * matches, 'board 粒度必须是 1 行 = 1 玩家 1 局'
    if HAS_SLICE:
        assert matches == len(slice_ids())
        assert rows == len(slice_ids()) * 8


@needs_slice
def test_board_match_set_equals_slice(con):
    ids = slice_ids()
    have = {r[0] for r in con.execute('SELECT DISTINCT match_id FROM b').fetchall()}
    assert have == set(ids), 'board 局集必须与主口径切片同源'


@needs_slice
def test_board_single_patch_matches_slice(con):
    patch = json.load(open(SLICE, encoding='utf-8'))['patch']
    got = [r[0] for r in con.execute('SELECT DISTINCT patch_id FROM b').fetchall()]
    assert got == ['tft:%s' % patch]


@needs_board
def test_board_eight_per_match_and_placement_closure(con):
    bad = con.execute("""
        SELECT count(*) FROM (
          SELECT match_id FROM b GROUP BY match_id
          HAVING count(*) <> 8 OR count(DISTINCT placement) <> 8 OR min(placement) <> 1
              OR max(placement) <> 8)""").fetchone()[0]
    assert bad == 0


# ---------------------------------------------------------------- 2. 主键唯一

@needs_board
def test_board_primary_key_unique(con):
    dup = con.execute("""
        SELECT count(*) FROM (
          SELECT 1 FROM b GROUP BY game, platform, match_id, puuid HAVING count(*) > 1)""").fetchone()[0]
    assert dup == 0


@needs_board
def test_board_key_columns_constants(con):
    assert [r[0] for r in con.execute('SELECT DISTINCT game FROM b').fetchall()] == ['tft']
    assert [r[0] for r in con.execute('SELECT DISTINCT platform FROM b').fetchall()] == ['kr']
    bad = con.execute('SELECT count(*) FROM b WHERE top4 <> (placement <= 4)').fetchone()[0]
    assert bad == 0


# ---------------------------------------------------------------- 3. 与快照对账

@needs_slice
@pytest.mark.skipif(not HAS_SNAP, reason='公开副本不含 store/snapshots')
def test_board_reconcile_with_snapshot_participants(con):
    snap = SNAPS[-1]
    con.execute('CREATE OR REPLACE TEMP TABLE sl(match_id VARCHAR)')
    con.executemany('INSERT INTO sl VALUES (?)', [(x,) for x in slice_ids()])

    p_csv = os.path.join(snap, 'participants.csv')
    miss = con.execute("""
        SELECT count(*) FROM (
          SELECT match_id, puuid FROM read_csv_auto(?, hive_partitioning=false)
          JOIN sl USING (match_id)
          EXCEPT SELECT match_id, puuid FROM b)""", [p_csv]).fetchone()[0]
    extra = con.execute("""
        SELECT count(*) FROM (
          SELECT match_id, puuid FROM b
          EXCEPT SELECT match_id, puuid FROM read_csv_auto(?, hive_partitioning=false)
          JOIN sl USING (match_id))""", [p_csv]).fetchone()[0]
    assert (miss, extra) == (0, 0), 'board 键集必须与快照 participants 完全一致'

    n_p = con.execute("SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) "
                      "JOIN sl USING (match_id)", [p_csv]).fetchone()[0]
    n_no_unit = con.execute("SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) "
                            "JOIN sl USING (match_id) WHERE units_n = 0", [p_csv]).fetchone()[0]
    rows = con.execute('SELECT count(*) FROM b').fetchone()[0]
    no_board = con.execute('SELECT count(*) FROM b WHERE units_n = 0').fetchone()[0]
    assert rows == n_p and no_board == n_no_unit


@needs_slice
@pytest.mark.skipif(not HAS_SNAP, reason='公开副本不含 store/snapshots')
def test_board_reconcile_unit_item_trait_totals(con):
    snap = SNAPS[-1]
    con.execute('CREATE OR REPLACE TEMP TABLE sl2(match_id VARCHAR)')
    con.executemany('INSERT INTO sl2 VALUES (?)', [(x,) for x in slice_ids()])
    units, slots, traits = con.execute(
        'SELECT sum(units_n), sum(item_slot_n), sum(trait_rows + trait_unique_n) FROM b').fetchone()
    for name, total in (('units.csv', units), ('items.csv', slots), ('traits.csv', traits)):
        n = con.execute('SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) '
                        'JOIN sl2 USING (match_id)', [os.path.join(snap, name)]).fetchone()[0]
        assert int(total) == int(n), '%s 行数与 board 聚合不等：%s vs %s' % (name, total, n)


# ---------------------------------------------------------------- 4. 重建幂等

@pytest.mark.skipif(not (HAS_RAW and HAS_SLICE), reason='公开副本不含 raw/slice，无法重跑构建')
def test_board_rebuild_is_idempotent(tmp_path):
    outs = []
    for name in ('a', 'b'):
        out = tmp_path / name
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'src', 'build_v2_board.py'),
                            '--root', ROOT, '--out-root', str(out)],
                           capture_output=True, text=True, cwd=ROOT)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        assert 'BOARD_OK' in r.stdout
        build = json.load(open(out / 'state' / 'v2_board' / 'build.json', encoding='utf-8'))
        parquet = out / 'store' / 'v2' / 'fact_board' / ('patch_id=' + build['main_patch'].replace(':', '_')) / 'part-0.parquet'
        assert parquet.exists()
        outs.append((build, sha256(parquet)))
    (a, pa), (b, pb) = outs
    assert a['content_sha256'] == b['content_sha256'], '同一 raw 重建必须得到同一行内容'
    assert a['facts'] == b['facts']
    assert pa == pb, 'parquet 字节必须稳定，否则 manifest 会随重建抖动'


@pytest.mark.skipif(not HAS_DB, reason='公开副本不含 state/，库文件只在 live 工作副本')
def test_board_build_meta_same_source():
    con = duckdb.connect(DB, read_only=True)
    row = con.execute('SELECT main_patch, slice_sha256, slice_matches, rows_n, pk_columns '
                      'FROM v2_tft.board_build').fetchone()
    con.close()
    patch, slow, sm, rows, pk = row
    assert rows == sm * 8
    assert pk == 'game,platform,match_id,puuid'
    assert slow == sha256(SLICE)
    hyp = json.load(open(HYP, encoding='utf-8'))
    assert slow == (hyp.get('meta') or {}).get('slice_sha256'), 'board 与 hypotheses 必须同源'


# ---------------------------------------------------------------- 5. 泄漏字段禁入

@needs_board
def test_board_columns_exclude_leak_fields(con):
    cols = [r[0] for r in con.execute('DESCRIBE SELECT * FROM b').fetchall()]
    hits = [c for c in cols if leak_guard._norm_key(c) in leak_guard.LEAK_NORMALIZED]
    assert hits == [], 'board 列名命中 LK-01 泄漏字段：%s' % hits


@pytest.mark.skipif(not os.path.exists(BUILD), reason='公开副本不含 state/')
def test_board_build_report_clean_of_leak_fields():
    fails = [h for h in leak_guard.scan_file(BUILD, 'posthoc')]
    assert fails == [], fails


@needs_board
def test_board_has_no_augment_values(con):
    """强化源为空（D33）：只允许 augments_n=0，不得凭空造列或造率。"""
    assert con.execute('SELECT count(*) FROM b WHERE augments_n <> 0').fetchone()[0] == 0
    cols = [r[0] for r in con.execute('DESCRIBE SELECT * FROM b').fetchall()]
    assert 'augments' not in cols


# ---------------------------------------------------------------- 6. DDL 可独立执行

def test_ddl_executes_on_empty_db(tmp_path):
    ddl = os.path.join(ROOT, 'store', 'dim_v2', 'ddl_v2_board.sql')
    c = duckdb.connect(str(tmp_path / 'ddl.duckdb'))
    c.execute(open(ddl, encoding='utf-8').read())
    tables = {r[0] for r in c.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='v2_tft'").fetchall()}
    views = {r[0] for r in c.execute(
        "SELECT table_name FROM information_schema.views WHERE table_schema='v2_tft'").fetchall()}
    c.close()
    assert {'fact_board', 'board_build'} <= tables
    assert {'v_board_main', 'v_board_denominator', 'v_board_placement'} <= views
