#!/usr/bin/env python3
"""board 表构建（对局 × 玩家）：raw/matches.json -> v2_tft.fact_board + 视图 + parquet。

为什么要单独一层：
- 现有 store/snapshots/*.csv 是"宽表快照"（unit_seq 是数组下标、无 rarity/tier_current、
  time_eliminated 与 last_round 混在同一行），不能直接当 board 事实层用。
- 本脚本按 docs/data_model_v2.md §4.2/§8.2 的 board 口径，从 raw 重解析成
  「1 行 = 1 玩家 1 局」，并只落主口径切片（19.2 主口径 9,286 局 → 74,288 行）。

硬规则（构建即校验，任一不满足直接失败并以非 0 退出）：
  1. 分母：board 行数 = 切片局数 × 8；每局 8 人、名次 1..8 各一次。
  2. 主键：(game, platform, match_id, puuid) 唯一；unit_seq 为确定性序号。
  3. 与快照 participants/units/items/traits 逐项对账（键集与总量）。
  4. 幂等：同一输入重建，行内容哈希 content_sha256 不变。
  5. 泄漏字段禁入：last_round / time_eliminated / elim_ratio 及同义字段不出现在表里，
     也不读写它们；列名先过 src/leak_guard.py 的 LEAK_NORMALIZED。
  6. 未解析实体只标 *_unresolved_n，不填 0、不猜名字（D47：cost 溯源写 cost_source）。

用法：
    python3 src/build_v2_board.py                       # 生产构建（写 store/v2 与 state/v2_board）
    python3 src/build_v2_board.py --out-root /tmp/x     # 影子构建（幂等测试用，不碰生产路径）
"""
from __future__ import annotations

import argparse
import csv
import datetime
import glob
import hashlib
import json
import os
import sys
import time

import duckdb

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

SCHEMA_VERSION = 2
BUILD_KEY = 'board_main'
PK_COLUMNS = 'game,platform,match_id,puuid'
CST = datetime.timezone(datetime.timedelta(hours=8))


# ---------------------------------------------------------------- 工具

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def read_json(path: str):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def patch_calendar(root: str):
    """config.patch_calendar_ts -> [(patch_id, epoch_ms)]，按时间升序。"""
    cfg = read_json(os.path.join(root, 'config.json'))
    out = []
    for row in cfg.get('patch_calendar_ts') or []:
        start = datetime.datetime.fromisoformat(row['start_cst'])
        out.append(('%s:%s' % (cfg.get('game', 'tft'), row['patch']), int(start.timestamp() * 1000)))
    if not out:
        raise SystemExit('BOARD_FAIL no patch_calendar_ts in config.json')
    return sorted(out, key=lambda x: x[1])


def load_slice(root: str, slice_path: str, hyp_path: str):
    """读主口径切片，并与 hypotheses.json 记录的切片哈希做同源校验。"""
    sl = read_json(os.path.join(root, slice_path))
    ids = sorted(str(x) for x in sl['match_ids'])
    if not ids:
        raise SystemExit('BOARD_FAIL empty slice: %s' % slice_path)
    sha = sha256_file(os.path.join(root, slice_path))
    hyp = read_json(os.path.join(root, hyp_path))
    meta = hyp.get('meta') or {}
    if not meta.get('slice_sha256'):
        raise SystemExit('BOARD_FAIL hypotheses missing slice_sha256')
    if meta['slice_sha256'] != sha:
        raise SystemExit('BOARD_FAIL slice/hypotheses hash mismatch: %s != %s'
                         % (meta['slice_sha256'][:16], sha[:16]))
    if meta.get('slice_matches') not in (None, len(ids)):
        raise SystemExit('BOARD_FAIL hypotheses slice_matches %s != slice ids %d'
                         % (meta.get('slice_matches'), len(ids)))
    return sl.get('patch'), ids, sha


def read_csv_rows(path: str):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def load_dims(con, root: str):
    """维表入内存临时表。名称只作解析键，不进 board 主键。"""
    dim = os.path.join(root, 'store', 'dim_v2')
    units = read_csv_rows(os.path.join(dim, 'dim_tft_unit.csv'))
    items = read_csv_rows(os.path.join(dim, 'dim_tft_item.csv'))
    traits = read_csv_rows(os.path.join(dim, 'dim_tft_trait.csv'))
    alias = read_csv_rows(os.path.join(dim, 'dim_tft_lineup_unit_alias.csv'))

    con.execute('CREATE OR REPLACE TEMP TABLE d_unit(unit_key VARCHAR, name_en VARCHAR, cost SMALLINT)')
    con.executemany('INSERT INTO d_unit VALUES (?,?,?)',
                    [(r['unit_key'], r['name_en'], int(r['cost'] or 0)) for r in units])
    con.execute('CREATE OR REPLACE TEMP TABLE d_item(item_key VARCHAR, api_name VARCHAR)')
    con.executemany('INSERT INTO d_item VALUES (?,?)',
                    [(r['item_key'], r['api_name']) for r in items])
    con.execute('CREATE OR REPLACE TEMP TABLE d_trait(trait_key VARCHAR, api_name VARCHAR)')
    con.executemany('INSERT INTO d_trait VALUES (?,?)',
                    [(r['trait_key'], r['api_name']) for r in traits])
    con.execute('CREATE OR REPLACE TEMP TABLE d_alias(raw_api_name VARCHAR, unit_key VARCHAR)')
    con.executemany('INSERT INTO d_alias VALUES (?,?)',
                    [(r['raw_api_name'], r['unit_key']) for r in alias])
    return {'dim_tft_unit': len(units), 'dim_tft_item': len(items),
            'dim_tft_trait': len(traits), 'dim_tft_lineup_unit_alias': len(alias)}


# ---------------------------------------------------------------- 构建

def build_tables(con, root: str, raw_path: str, ids, calendar):
    """raw -> 临时事实表（matches/participants/units/items/traits），再聚合成 t_board。"""
    con.execute('CREATE OR REPLACE TEMP TABLE t_slice(match_id VARCHAR)')
    con.executemany('INSERT INTO t_slice VALUES (?)', [(x,) for x in ids])

    # 1) 局：一次读入主口径切片，避免对 271MB JSON 反复扫描
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_match AS
        SELECT info.gameId::VARCHAR                     AS match_id,
               metadata.match_id                        AS source_match_id,
               lower(split_part(metadata.match_id, '_', 1)) AS platform,
               info.game_datetime::BIGINT               AS dt_ms,
               info.game_length::DOUBLE                 AS game_length_sec,
               info.queue_id::SMALLINT                  AS queue_id,
               info.tft_set_number::SMALLINT            AS tft_set,
               info.participants                        AS participants
        FROM read_json(?)
        WHERE info.gameId::VARCHAR IN (SELECT match_id FROM t_slice)
    """, [raw_path])

    # 2) 玩家-局（board 骨架）。last_round / time_eliminated 刻意不取，泄漏字段不进链路。
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_part AS
        SELECT m.match_id, m.platform, m.dt_ms, m.game_length_sec,
               p.puuid,
               p.placement::SMALLINT AS placement,
               p.level::SMALLINT     AS level,
               p.gold_left::SMALLINT AS gold_left,
               p.win                 AS win_raw,
               len(p.units)::SMALLINT AS units_n,
               p.units, p.traits
        FROM t_match m, unnest(m.participants) AS p(p)
    """)

    # 3) 单位槽：raw_seq 保留数组原序；unit_seq 按内容确定性排序（重抓/重建不变）
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_unit AS
        SELECT match_id, platform, puuid,
               (x.ord - 1)::SMALLINT          AS raw_seq,
               x.u.character_id               AS character_id_raw,
               x.u.tier::SMALLINT             AS star,
               x.u.rarity::SMALLINT           AS rarity_raw,
               len(x.u.itemNames)::SMALLINT   AS item_n,
               x.u.itemNames                  AS items
        FROM t_part, unnest(t_part.units) WITH ORDINALITY AS x(u, ord)
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_unit_seq AS
        SELECT *, (row_number() OVER (
                     PARTITION BY match_id, platform, puuid
                     ORDER BY character_id_raw, star, array_to_string(items, '|'), raw_seq
                   ) - 1)::SMALLINT AS unit_seq
        FROM t_unit
    """)

    # 4) 费用溯源（D47）：dim 精确 -> 别名 -> raw rarity(0..3) -> none；none 时 cost 必须 NULL
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_unit_cost AS
        SELECT u.*,
               coalesce(d.name_en IS NOT NULL, false) OR coalesce(da.name_en IS NOT NULL, false)
                   AS cost_resolved,
               coalesce(d.unit_key, da.unit_key) AS unit_key,
               CASE WHEN d.name_en IS NOT NULL THEN 'dim_exact'
                    WHEN da.name_en IS NOT NULL THEN 'alias'
                    WHEN u.rarity_raw BETWEEN 0 AND 3 THEN 'rarity'
                    ELSE 'none' END AS cost_source,
               CASE WHEN d.name_en IS NOT NULL THEN 'dim_tft_unit:' || u.character_id_raw
                    WHEN da.name_en IS NOT NULL THEN 'dim_tft_lineup_unit_alias:' || u.character_id_raw
                    WHEN u.rarity_raw BETWEEN 0 AND 3 THEN 'rarity:' || u.rarity_raw::VARCHAR
                    ELSE NULL END AS cost_ref,
               CASE WHEN d.name_en IS NOT NULL THEN d.cost
                    WHEN da.name_en IS NOT NULL THEN da.cost
                    WHEN u.rarity_raw BETWEEN 0 AND 3 THEN u.rarity_raw + 1
                    ELSE NULL END::SMALLINT AS cost
        FROM t_unit_seq u
        LEFT JOIN d_unit d  ON d.name_en = u.character_id_raw
        LEFT JOIN d_alias a ON a.raw_api_name = u.character_id_raw
        LEFT JOIN d_unit da ON da.unit_key = a.unit_key
    """)

    # 5) 装备槽：item_slot 保持 itemNames 顺序（不是合成顺序）
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_item AS
        SELECT i.match_id, i.platform, i.puuid, i.unit_seq,
               x.ord::SMALLINT AS item_slot,
               x.it            AS item_id_raw,
               d.item_key      AS item_key
        FROM t_unit_seq i, unnest(i.items) WITH ORDINALITY AS x(it, ord)
        LEFT JOIN d_item d ON d.api_name = x.it
    """)

    # 6) 羁绊：tier_current / style 是两种刻度，二者都留
    con.execute("""
        CREATE OR REPLACE TEMP TABLE t_trait AS
        SELECT p.match_id, p.platform, p.puuid,
               t.t.name::VARCHAR      AS trait_id_raw,
               t.t.num_units::SMALLINT AS num_units,
               t.t.tier_current::SMALLINT AS tier_current,
               t.t.style::SMALLINT    AS style,
               t.t.tier_total::SMALLINT AS tier_total,
               (t.t.name LIKE '%_UniqueTrait') AS is_unique_trait,
               d.trait_key AS trait_key
        FROM t_part p, unnest(p.traits) AS t(t)
        LEFT JOIN d_trait d ON d.api_name = t.t.name
    """)

    # 7) 聚合到 board（LEFT JOIN 全保留：units_n=0 的 74 人不能丢）
    patch_case = ' '.join("WHEN p.dt_ms >= %d THEN '%s'" % (ms, pid)
                          for pid, ms in reversed(calendar))  # 由新到旧，先命中即最新 patch
    sql = """
        CREATE OR REPLACE TEMP TABLE t_board AS
        WITH ua AS (
            SELECT match_id, platform, puuid,
                   count(*)                                   AS units_cnt,
                   count(DISTINCT character_id_raw)           AS unit_distinct_n,
                   count(*) FILTER (WHERE unit_key IS NULL)   AS unit_unresolved_n,
                   sum(star)                                  AS star_sum,
                   count(*) FILTER (WHERE star = 3)           AS star3_n,
                   count(*) FILTER (WHERE star = 4)           AS star4_n,
                   count(*) FILTER (WHERE item_n = 3)         AS full_item_n,
                   sum(cost)                                  AS cost_sum,
                   max(cost)                                  AS cost_max,
                   count(*) FILTER (WHERE cost IS NULL)       AS cost_unresolved_n,
                   count(*) FILTER (WHERE cost = 7)           AS special_cost7_n,
                   count(*) FILTER (WHERE cost = 0)           AS non_shop_unit_n
            FROM t_unit_cost GROUP BY 1, 2, 3
        ),
        ia AS (
            SELECT match_id, platform, puuid,
                   count(*) FILTER (WHERE slots > 0)          AS item_unit_n,
                   sum(slots)                                 AS item_slot_n,
                   count(*) FILTER (WHERE slots > distinct_items) AS item_dupe_unit_n,
                   sum(unresolved_slots)                      AS item_placeholder_n
            FROM (
                SELECT u.match_id, u.platform, u.puuid, u.unit_seq,
                       count(i.item_id_raw)                        AS slots,
                       count(DISTINCT i.item_id_raw)               AS distinct_items,
                       count(*) FILTER (WHERE i.item_id_raw IS NOT NULL AND i.item_key IS NULL)
                           AS unresolved_slots
                FROM t_unit_cost u
                LEFT JOIN t_item i
                  ON i.match_id = u.match_id AND i.platform = u.platform
                 AND i.puuid = u.puuid AND i.unit_seq = u.unit_seq
                GROUP BY 1, 2, 3, 4
            ) s GROUP BY 1, 2, 3
        ),
        ta AS (
            SELECT match_id, platform, puuid,
                   count(*) FILTER (WHERE NOT is_unique_trait)                    AS trait_rows,
                   count(*) FILTER (WHERE NOT is_unique_trait AND tier_current > 0) AS trait_active_n,
                   count(*) FILTER (WHERE is_unique_trait)                        AS trait_unique_n,
                   max(CASE WHEN NOT is_unique_trait THEN tier_current END)      AS trait_max_tier,
                   max(CASE WHEN NOT is_unique_trait THEN style END)             AS trait_max_style
            FROM t_trait GROUP BY 1, 2, 3
        )
        SELECT 'tft'::VARCHAR AS game,
               p.platform,
               p.match_id,
               p.puuid,
               CASE __PATCH_CASE__ ELSE 'tft:before' END AS patch_id,
               p.placement,
               (p.placement <= 4) AS top4,
               p.level,
               p.gold_left,
               p.units_n,
               (p.units_n > 0) AS has_board,
               coalesce(ua.unit_distinct_n, 0)::SMALLINT  AS unit_distinct_n,
               coalesce(ua.unit_unresolved_n, 0)::SMALLINT AS unit_unresolved_n,
               coalesce(ua.star_sum, 0)::SMALLINT         AS star_sum,
               coalesce(ua.star3_n, 0)::SMALLINT          AS star3_n,
               coalesce(ua.full_item_n, 0)::SMALLINT      AS full_item_n,
               coalesce(ia.item_slot_n, 0)::SMALLINT      AS item_slot_n,
               coalesce(ia.item_unit_n, 0)::SMALLINT      AS item_unit_n,
               (coalesce(ia.item_slot_n, 0) - coalesce(ia.item_unit_n, 0))::SMALLINT
                                                          AS item_extra_slot_n,
               coalesce(ia.item_dupe_unit_n, 0)::SMALLINT AS item_dupe_unit_n,
               coalesce(ia.item_placeholder_n, 0)::SMALLINT AS item_placeholder_n,
               coalesce(ua.cost_sum, 0)::SMALLINT         AS cost_sum,
               ua.cost_max::SMALLINT                      AS cost_max,
               coalesce(ua.cost_unresolved_n, 0)::SMALLINT AS cost_unresolved_n,
               coalesce(ua.special_cost7_n, 0)::SMALLINT  AS special_cost7_n,
               coalesce(ua.non_shop_unit_n, 0)::SMALLINT  AS non_shop_unit_n,
               coalesce(ta.trait_rows, 0)::SMALLINT       AS trait_rows,
               coalesce(ta.trait_active_n, 0)::SMALLINT   AS trait_active_n,
               coalesce(ta.trait_unique_n, 0)::SMALLINT   AS trait_unique_n,
               coalesce(ta.trait_max_tier, 0)::SMALLINT   AS trait_max_tier,
               coalesce(ta.trait_max_style, 0)::SMALLINT  AS trait_max_style,
               0::SMALLINT                                AS augments_n,
               nullif(concat_ws(',',
                   CASE WHEN coalesce(ua.unit_unresolved_n, 0) > 0 THEN 'unit_unresolved' END,
                   CASE WHEN coalesce(ua.cost_unresolved_n, 0) > 0 THEN 'cost_unresolved' END,
                   CASE WHEN coalesce(ia.item_placeholder_n, 0) > 0 THEN 'item_placeholder' END,
                   CASE WHEN coalesce(ua.non_shop_unit_n, 0) > 0 THEN 'non_shop_unit' END,
                   CASE WHEN p.units_n = 0 THEN 'no_board' END
               ), '')                                     AS quality_flags,
               __SCHEMA_VERSION__::SMALLINT               AS schema_version
        FROM t_part p
        LEFT JOIN ua ON ua.match_id = p.match_id AND ua.platform = p.platform AND ua.puuid = p.puuid
        LEFT JOIN ia ON ia.match_id = p.match_id AND ia.platform = p.platform AND ia.puuid = p.puuid
        LEFT JOIN ta ON ta.match_id = p.match_id AND ta.platform = p.platform AND ta.puuid = p.puuid
    """
    con.execute(sql.replace('__PATCH_CASE__', patch_case)
                   .replace('__SCHEMA_VERSION__', str(SCHEMA_VERSION)))


def q(con, sql, params=None):
    return con.execute(sql, params or []).fetchall()


def checks(con, ids, calendar, snapshot_dir=None):
    """构建期校验；返回 (checks dict, facts dict)。任一 ok=false 由调用方失败退出。"""
    out, facts = {}, {}
    rows, matches = q(con, 'SELECT count(*), count(DISTINCT match_id) FROM t_board')[0]
    pk_dup = q(con, """
        SELECT count(*) FROM (
          SELECT 1 FROM t_board GROUP BY game, platform, match_id, puuid HAVING count(*) > 1)""")[0][0]
    facts.update({'rows_n': int(rows), 'matches': int(matches), 'pk_dup': int(pk_dup)})
    out['denominator_rows'] = {'ok': rows == len(ids) * 8,
                               'detail': 'rows=%d expect=%d (%d matches × 8)' % (rows, len(ids) * 8, len(ids))}
    out['pk_unique'] = {'ok': pk_dup == 0, 'detail': '(%s) dup=%d' % (PK_COLUMNS, pk_dup)}

    shape = q(con, """
        SELECT count(*) FROM (
          SELECT match_id FROM t_board GROUP BY match_id
          HAVING count(*) <> 8 OR count(DISTINCT placement) <> 8)""")[0][0]
    out['match_shape'] = {'ok': shape == 0, 'detail': '每局 8 人且名次 1..8 各一次；异常局=%d' % shape}

    missing = q(con, 'SELECT count(*) FROM t_slice WHERE match_id NOT IN (SELECT match_id FROM t_board)')[0][0]
    out['slice_coverage'] = {'ok': missing == 0, 'detail': '切片局缺失=%d' % missing}

    top4_bad = q(con, 'SELECT count(*) FROM t_part WHERE win_raw <> (placement <= 4)')[0][0]
    out['top4_semantics'] = {'ok': top4_bad == 0,
                             'detail': 'raw win 必须等于 placement<=4；违例=%d' % top4_bad}

    cost_bad = q(con, """SELECT count(*) FROM t_unit_cost
                         WHERE (cost IS NULL) <> (cost_source = 'none')""")[0][0]
    out['cost_source_invariant'] = {'ok': cost_bad == 0,
                                    'detail': 'D47：cost IS NULL <=> cost_source=none；违例=%d' % cost_bad}
    unit_seq_dup = q(con, """SELECT count(*) FROM (
        SELECT match_id, puuid, unit_seq FROM t_unit_seq GROUP BY 1,2,3 HAVING count(*) > 1)""")[0][0]
    out['unit_seq_unique'] = {'ok': unit_seq_dup == 0, 'detail': 'unit_seq 撞键=%d' % unit_seq_dup}

    totals = q(con, """SELECT sum(units_n), sum(item_slot_n), sum(trait_rows + trait_unique_n),
                              sum(cost_unresolved_n), sum(unit_unresolved_n), sum(item_placeholder_n),
                              sum(special_cost7_n), sum(non_shop_unit_n),
                              count(*) FILTER (WHERE units_n = 0)
                       FROM t_board""")[0]
    facts.update({'units_n_sum': int(totals[0]), 'item_slot_n_sum': int(totals[1]),
                  'trait_total_sum': int(totals[2]), 'cost_unresolved_n': int(totals[3]),
                  'unit_unresolved_n': int(totals[4]), 'item_placeholder_n': int(totals[5]),
                  'special_cost7_n': int(totals[6]), 'non_shop_unit_n': int(totals[7]),
                  'no_board_n': int(totals[8])})
    raw_units = q(con, 'SELECT count(*) FROM t_unit')[0][0]
    raw_items = q(con, 'SELECT count(*) FROM t_item')[0][0]
    raw_traits = q(con, 'SELECT count(*) FROM t_trait')[0][0]
    raw_units_n = q(con, 'SELECT sum(units_n) FROM t_part')[0][0]
    out['internal_reconcile'] = {
        'ok': (facts['units_n_sum'] == raw_units == raw_units_n
               and facts['item_slot_n_sum'] == raw_items
               and facts['trait_total_sum'] == raw_traits),
        'detail': 'units %d/%d/%d items %d/%d traits %d/%d' % (
            facts['units_n_sum'], raw_units, raw_units_n,
            facts['item_slot_n_sum'], raw_items, facts['trait_total_sum'], raw_traits)}

    # 与快照对账（快照存在才做；公开副本没有 store/snapshots，自动跳过）
    rec = {'snapshot': None, 'status': 'skipped'}
    if snapshot_dir and os.path.isdir(snapshot_dir):
        snap = os.path.basename(snapshot_dir)
        con.execute('CREATE OR REPLACE TEMP TABLE t_slice2(match_id VARCHAR)')
        con.executemany('INSERT INTO t_slice2 VALUES (?)', [(x,) for x in ids])
        p_csv = os.path.join(snapshot_dir, 'participants.csv')
        u_csv = os.path.join(snapshot_dir, 'units.csv')
        i_csv = os.path.join(snapshot_dir, 'items.csv')
        t_csv = os.path.join(snapshot_dir, 'traits.csv')
        if all(os.path.exists(p) for p in (p_csv, u_csv, i_csv, t_csv)):
            n_p = q(con, "SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) "
                         "JOIN t_slice2 USING(match_id)", [p_csv])[0][0]
            n_u = q(con, "SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) "
                         "JOIN t_slice2 USING(match_id)", [u_csv])[0][0]
            n_i = q(con, "SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) "
                         "JOIN t_slice2 USING(match_id)", [i_csv])[0][0]
            n_t = q(con, "SELECT count(*) FROM read_csv_auto(?, hive_partitioning=false) "
                         "JOIN t_slice2 USING(match_id)", [t_csv])[0][0]
            key_missing = q(con, """
                SELECT count(*) FROM (
                  SELECT match_id, puuid FROM read_csv_auto(?, hive_partitioning=false)
                  JOIN t_slice2 USING(match_id)
                  EXCEPT SELECT match_id, puuid FROM t_board)""", [p_csv])[0][0]
            key_extra = q(con, """
                SELECT count(*) FROM (
                  SELECT match_id, puuid FROM t_board
                  EXCEPT SELECT match_id, puuid FROM read_csv_auto(?, hive_partitioning=false)
                  JOIN t_slice2 USING(match_id))""", [p_csv])[0][0]
            rec = {'snapshot': snap, 'participants': int(n_p), 'units': int(n_u),
                   'items': int(n_i), 'traits': int(n_t),
                   'board_keys_missing': int(key_missing), 'board_keys_extra': int(key_extra),
                   'status': 'pass' if (n_p == facts['rows_n'] and n_u == facts['units_n_sum']
                                        and n_i == facts['item_slot_n_sum']
                                        and n_t == facts['trait_total_sum']
                                        and key_missing == 0 and key_extra == 0) else 'fail'}
        out['snapshot_reconcile'] = {'ok': rec['status'] in ('pass', 'skipped'),
                                     'detail': json.dumps(rec, ensure_ascii=False)}
    return out, facts, rec


def leak_columns(columns):
    """列名过 LK-01 守卫（与 release_check 同一份规范化集合）。"""
    import leak_guard
    hits = [c for c in columns if leak_guard._norm_key(c) in leak_guard.LEAK_NORMALIZED]
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--slice', default='eval/slice.json')
    ap.add_argument('--hypotheses', default='eval/hypotheses.json')
    ap.add_argument('--raw', default='raw/matches.json')
    ap.add_argument('--out-root', default='.', help='输出根目录（影子构建用，默认仓根）')
    ap.add_argument('--store-dir', default='store/v2')
    ap.add_argument('--state-dir', default='state/v2_board')
    ap.add_argument('--db', default=None, help='DuckDB 文件路径（默认 <state-dir>/tft_v2.duckdb）')
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    out_root = os.path.abspath(args.out_root)
    t0 = time.time()

    raw_path = os.path.join(root, args.raw)
    if not os.path.exists(raw_path):
        raise SystemExit('BOARD_FAIL missing raw: %s（不允许合成数据冒充实测）' % args.raw)

    patch_label, ids, slice_sha = load_slice(root, args.slice, args.hypotheses)
    calendar = patch_calendar(root)
    ddl_path = os.path.join(root, 'store', 'dim_v2', 'ddl_v2_board.sql')
    snapshots = sorted(glob.glob(os.path.join(root, 'store', 'snapshots', 'dt=*')))
    snapshot_dir = snapshots[-1] if snapshots else None

    con = duckdb.connect()
    dims_n = load_dims(con, root)
    build_tables(con, root, raw_path, ids, calendar)
    chk, facts, rec = checks(con, ids, calendar, snapshot_dir)

    cols = [r[0] for r in q(con, 'DESCRIBE SELECT * FROM t_board')]
    leaks = leak_columns(cols)
    chk['leak_fields_excluded'] = {'ok': not leaks, 'detail': '列数=%d 命中=%s' % (len(cols), leaks or '0')}

    pats = sorted(p for (p,) in q(con, 'SELECT DISTINCT patch_id FROM t_board'))
    expect_patch = 'tft:%s' % patch_label
    chk['single_patch'] = {'ok': pats == [expect_patch],
                           'detail': 'patch_id=%s expect=%s' % (pats, expect_patch)}
    bad = [k for k, v in chk.items() if not v['ok']]
    if bad:
        for k in bad:
            print('BOARD_CHECK_FAIL %s %s' % (k, chk[k]['detail']))
        raise SystemExit('BOARD_FAIL checks=%s' % ','.join(bad))

    # 输出 parquet（按主键排序，重建字节稳定）
    parquet_dir = os.path.join(out_root, args.store_dir, 'fact_board',
                               'patch_id=%s' % expect_patch.replace(':', '_'))
    os.makedirs(parquet_dir, exist_ok=True)
    parquet_path = os.path.join(parquet_dir, 'part-0.parquet')
    tmp_parquet = parquet_path + '.tmp'
    if os.path.exists(tmp_parquet):
        os.remove(tmp_parquet)
    con.execute("COPY (SELECT * FROM t_board ORDER BY game, platform, match_id, puuid) "
                "TO '%s' (FORMAT PARQUET, COMPRESSION ZSTD)" % tmp_parquet)
    os.replace(tmp_parquet, parquet_path)

    # 内容哈希：按主键排序的行内容（重建幂等判据，与文件字节无关）
    tmp_csv = os.path.join(out_root, '.board_content.csv')
    con.execute("COPY (SELECT * FROM t_board ORDER BY game, platform, match_id, puuid) "
                "TO '%s' (FORMAT CSV, HEADER)" % tmp_csv)
    content_sha = sha256_file(tmp_csv)
    os.remove(tmp_csv)
    con.close()

    # 落 DuckDB：DDL + 从 parquet 装载 + 单行构建溯源
    state_dir = os.path.join(out_root, args.state_dir)
    os.makedirs(state_dir, exist_ok=True)
    db_path = os.path.abspath(args.db) if args.db else os.path.join(state_dir, 'tft_v2.duckdb')
    if os.path.exists(db_path):
        os.remove(db_path)
    con2 = duckdb.connect(db_path)
    con2.execute(open(ddl_path, encoding='utf-8').read())
    # hive_partitioning=false：目录名 patch_id=tft_19.2 会被 DuckDB 生成同名虚拟列覆盖真值（M9）
    con2.execute("INSERT INTO v2_tft.fact_board "
                 "SELECT * FROM read_parquet('%s', hive_partitioning=false)" % parquet_path)
    con2.execute("""INSERT INTO v2_tft.board_build
                    (build_key, game, main_patch, slice_sha256, slice_matches, rows_n,
                     pk_columns, content_sha256, source_id, source_sha256, schema_version)
                    VALUES (?, 'tft', ?, ?, ?, ?, ?, ?, 'riot_match_v1', ?, ?)""",
                 [BUILD_KEY, expect_patch, slice_sha, len(ids), facts['rows_n'], PK_COLUMNS,
                  content_sha, sha256_file(raw_path), SCHEMA_VERSION])
    den = q(con2, 'SELECT * FROM v2_tft.v_board_denominator')
    den_cols = [d[0] for d in con2.execute('SELECT * FROM v2_tft.v_board_denominator').description]
    den_row = dict(zip(den_cols, den[0])) if den else {}
    if not den_row.get('ok'):
        con2.close()
        raise SystemExit('BOARD_FAIL denominator_view %s' % json.dumps(den_row, default=str))
    board_rows_db = q(con2, 'SELECT count(*) FROM v2_tft.fact_board')[0][0]
    con2.close()
    if board_rows_db != facts['rows_n']:
        raise SystemExit('BOARD_FAIL db rows %d != built rows %d' % (board_rows_db, facts['rows_n']))

    build = {
        'generated_at': datetime.datetime.now(CST).isoformat(timespec='seconds'),
        'build_key': BUILD_KEY,
        'game': 'tft',
        'main_patch': expect_patch,
        'slice': {'path': args.slice, 'sha256': slice_sha, 'matches': len(ids),
                  'same_source': True},
        'pk_columns': PK_COLUMNS,
        'schema_version': SCHEMA_VERSION,
        'rows_n': facts['rows_n'],
        'content_sha256': content_sha,
        'source': {'path': args.raw, 'sha256': sha256_file(raw_path),
                   'bytes': os.path.getsize(raw_path), 'source_id': 'riot_match_v1'},
        'dims': dims_n,
        'facts': facts,
        'snapshot_reconcile': rec,
        'checks': chk,
        'outputs': {'parquet': os.path.relpath(parquet_path, out_root),
                    'db': os.path.relpath(db_path, out_root)},
        'denominator_note': ('board 分母 = 主口径切片局数 × 8；19.2 冻结口径 9,286 局 → 74,288 行。'
                             '切片哈希与 eval/hypotheses.json 的 meta.slice_sha256 同源。'),
        'leak_note': 'LK-01/D52：终局泄漏字段不进本表、不进构建链路，列名过 leak_guard 规范化集合。',
        'elapsed_sec': round(time.time() - t0, 1),
    }
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, 'build.json'), 'w', encoding='utf-8') as f:
        json.dump(build, f, ensure_ascii=False, indent=1)

    print('BOARD_OK rows %d matches %d pk_dup %d units %d item_slots %d traits %d '
          'no_board %d slice %s parquet %s' % (
              facts['rows_n'], facts['matches'], facts['pk_dup'], facts['units_n_sum'],
              facts['item_slot_n_sum'], facts['trait_total_sum'], facts['no_board_n'],
              slice_sha[:16], os.path.relpath(parquet_path, out_root)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
