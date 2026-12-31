-- =====================================================================
-- ddl_v2_board.sql — board 表（对局 × 玩家）生产 DDL（**每日构建执行**）
-- 生成：2027-01-01 | 配套文档：docs/data_model_v2.md §4.8 / DATA_DICT.md §2.2
-- 引擎：DuckDB 2.0.1；物理载体 store/v2/fact_board/patch_id=tft_19.2/*.parquet
--
-- 与 store/dim_v2/ddl_v2.sql 的关系：
--   ddl_v2.sql 是"只定义、不执行"的完整 v2 草案（6 张事实表）；
--   本文件只落 board 一层（对局 × 玩家），由 src/build_v2_board.py 在每日管线中执行。
--
-- 口径写死：
--   1. 粒度 = 对局 × 玩家（= docs/data_model_v2.md §4.2 fact_participant / §8.2 feat_board_v2）。
--   2. 主键 (game, platform, match_id, puuid)，一行一个 board。
--   3. 分母 = 主口径切片局数 × 8；当前 19.2 主口径 9,286 局 → 74,288 行（board_build 内 CHECK 强制）。
--   4. 泄漏字段禁入：last_round / time_eliminated / elim_ratio 及同义字段**不得**出现在本表，
--      由 src/leak_guard.py（LK-01 / D52，错误码 LK01_LEAK_FIELD_FORBIDDEN）在构建与测试两侧拦截。
--   5. 恒 0 字段（强化）不落列，只落 augments_n=0；强化类指标一律返回"不可算"。
--   6. 名称/别名不进主键；未解析实体 unit_key/item_key 为 NULL，另计 *_unresolved_n。
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS v2_tft;

-- ---------------------------------------------------------------------
-- 1. fact_board —— board 事实表（1 行 = 1 玩家 1 局）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_board (
    game                VARCHAR(8)   NOT NULL,   -- 'tft'
    platform            VARCHAR(8)   NOT NULL,   -- 'kr'（raw metadata.match_id 前缀）
    match_id            VARCHAR(32)  NOT NULL,   -- 去 KR_ 前缀的 matchId
    puuid               VARCHAR(80)  NOT NULL,
    patch_id            VARCHAR(16)  NOT NULL,   -- 'tft:19.2'（按 game_datetime 推断）
    placement           SMALLINT     NOT NULL,   -- 1–8，结果标签
    top4                BOOLEAN      NOT NULL,   -- = placement<=4（不叫 win，见 C3）
    level               SMALLINT     NOT NULL,   -- 终局等级
    gold_left           SMALLINT     NOT NULL,   -- 终局剩余金币（不是总收入）
    units_n             SMALLINT     NOT NULL,   -- 终局场上单位数（人口），含 0
    has_board           BOOLEAN      NOT NULL,   -- units_n > 0
    unit_distinct_n     SMALLINT     NOT NULL,   -- 去重棋子数
    unit_unresolved_n   SMALLINT     NOT NULL,   -- unit_key 未解析单位数
    star_sum            SMALLINT     NOT NULL,   -- Σ 星级
    star3_n             SMALLINT     NOT NULL,   -- 三星单位数（4 星单列，不并入）
    full_item_n         SMALLINT     NOT NULL,   -- 三件套单位数
    item_slot_n         SMALLINT     NOT NULL,   -- 装备槽位计数（同名装备重复计槽）
    item_unit_n         SMALLINT     NOT NULL,   -- 带装备单位数（count distinct unit）
    item_extra_slot_n   SMALLINT     NOT NULL,   -- item_slot_n - item_unit_n（第 2/3 件）
    item_dupe_unit_n    SMALLINT     NOT NULL,   -- 同名装备重复的单位数
    item_placeholder_n  SMALLINT     NOT NULL,   -- 占位符/未解析装备槽数
    cost_sum            SMALLINT     NOT NULL,   -- Σ cost（未解析不计，另见 cost_unresolved_n）
    cost_max            SMALLINT,                -- 最高费用；全部未解析为 NULL
    cost_unresolved_n   SMALLINT     NOT NULL,   -- cost 未解析单位数（D47）
    special_cost7_n     SMALLINT     NOT NULL,   -- 7 费特殊单位数
    non_shop_unit_n     SMALLINT     NOT NULL,   -- 0 费非在售单位数（召唤物/克隆体）
    trait_rows          SMALLINT     NOT NULL,   -- 非唯一羁绊行数（含未达档）
    trait_active_n      SMALLINT     NOT NULL,   -- 非唯一羁绊中 tier_current>0 的行数
    trait_unique_n      SMALLINT     NOT NULL,   -- 唯一羁绊行数
    trait_max_tier      SMALLINT     NOT NULL,   -- 非唯一羁绊最高 tier_current（0–7）
    trait_max_style     SMALLINT     NOT NULL,   -- 非唯一羁绊最高 style（0–5，与 tier 不同刻度）
    augments_n          SMALLINT     NOT NULL,   -- 恒 0（源无逐局强化，D33）
    quality_flags       VARCHAR(200),            -- 逗号串；空表示无标记
    schema_version      SMALLINT     NOT NULL,   -- 2
    PRIMARY KEY (game, platform, match_id, puuid),
    CHECK (placement BETWEEN 1 AND 8),
    CHECK (top4 = (placement <= 4)),
    CHECK (level BETWEEN 1 AND 11),
    CHECK (gold_left >= 0),
    CHECK (units_n BETWEEN 0 AND 20),
    CHECK (has_board = (units_n > 0)),
    CHECK (unit_distinct_n <= units_n),
    CHECK (star_sum BETWEEN units_n AND 4 * units_n),
    CHECK (item_unit_n <= item_slot_n),
    CHECK (item_extra_slot_n = item_slot_n - item_unit_n),
    CHECK (item_dupe_unit_n <= item_unit_n),
    CHECK (item_placeholder_n <= item_slot_n),
    CHECK (cost_unresolved_n <= units_n),
    CHECK (special_cost7_n + non_shop_unit_n <= units_n),
    CHECK (cost_sum >= 0),
    CHECK (cost_max IS NULL OR cost_max BETWEEN 0 AND 7),
    CHECK (trait_active_n <= trait_rows),
    CHECK (trait_max_tier BETWEEN 0 AND 7),
    CHECK (trait_max_style BETWEEN 0 AND 5),
    CHECK (augments_n = 0)
);

-- ---------------------------------------------------------------------
-- 2. board_build —— 构建溯源（单行；分母与同源约束在库内强制）
--    时间戳不入库（重建幂等），只保留可复现证据：切片哈希、源文件哈希、内容哈希。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.board_build (
    build_key       VARCHAR(24)  NOT NULL,   -- 'board_main'
    game            VARCHAR(8)   NOT NULL,
    main_patch      VARCHAR(16)  NOT NULL,   -- 'tft:19.2'
    slice_sha256    VARCHAR(64)  NOT NULL,   -- eval/slice.json 的 sha256（与 hypotheses 同源）
    slice_matches   INTEGER      NOT NULL,   -- 主口径局数（当前 9,286）
    rows_n          BIGINT       NOT NULL,   -- board 行数
    pk_columns      VARCHAR(120) NOT NULL,   -- 'game,platform,match_id,puuid'
    content_sha256  VARCHAR(64)  NOT NULL,   -- 按主键排序后的行内容哈希（重建幂等判据）
    source_id       VARCHAR(24)  NOT NULL,   -- 'riot_match_v1'
    source_sha256   VARCHAR(64)  NOT NULL,   -- raw/matches.json 文件哈希
    schema_version  SMALLINT     NOT NULL,
    PRIMARY KEY (build_key),
    CHECK (rows_n = slice_matches * 8)
);

-- ---------------------------------------------------------------------
-- 3. 视图
-- ---------------------------------------------------------------------
-- 3.1 主口径 board：只出当前切片 patch，字段与 fact_board 一致
CREATE OR REPLACE VIEW v2_tft.v_board_main AS
SELECT b.*, m.slice_sha256, m.slice_matches
FROM v2_tft.fact_board b
JOIN v2_tft.board_build m
  ON m.build_key = 'board_main' AND b.game = m.game AND b.patch_id = m.main_patch;

-- 3.2 分母自检：一行结果；ok=true 才可发布
CREATE OR REPLACE VIEW v2_tft.v_board_denominator AS
SELECT m.main_patch,
       m.slice_matches,
       m.slice_sha256,
       m.slice_matches * 8 AS expected_rows,
       (SELECT count(*) FROM v2_tft.fact_board b WHERE b.patch_id = m.main_patch) AS board_rows,
       (SELECT count(DISTINCT b.match_id) FROM v2_tft.fact_board b WHERE b.patch_id = m.main_patch) AS board_matches,
       (SELECT count(*) FROM (
            SELECT 1 FROM v2_tft.fact_board b
            GROUP BY b.game, b.platform, b.match_id, b.puuid HAVING count(*) > 1)) AS pk_dup,
       (SELECT count(*) FROM (
            SELECT 1 FROM v2_tft.fact_board b
            WHERE b.patch_id = m.main_patch
            GROUP BY b.game, b.platform, b.match_id HAVING count(*) <> 8
                OR count(DISTINCT b.placement) <> 8)) AS match_shape_bad,
       (SELECT count(*) FROM v2_tft.fact_board b WHERE NOT b.top4 = (b.placement <= 4)) AS top4_bad,
       (SELECT sum(b.units_n) FROM v2_tft.fact_board b) AS units_n_sum,
       (SELECT sum(b.item_slot_n) FROM v2_tft.fact_board b) AS item_slot_n_sum,
       (SELECT sum(b.trait_rows + b.trait_unique_n) FROM v2_tft.fact_board b) AS trait_total_sum,
       (SELECT count(*) FROM v2_tft.fact_board b WHERE b.units_n = 0) AS no_board_n,
       (SELECT count(*) FROM v2_tft.fact_board b WHERE b.augments_n <> 0) AS augments_bad,
       (m.slice_matches * 8 =
            (SELECT count(*) FROM v2_tft.fact_board b WHERE b.patch_id = m.main_patch)) AS ok
FROM v2_tft.board_build m
WHERE m.build_key = 'board_main';

-- 3.3 名次分布（描述层；top4 只作同号佐证，不替代平均名次）
CREATE OR REPLACE VIEW v2_tft.v_board_placement AS
SELECT placement,
       count(*)                                          AS n,
       round(avg(units_n), 3)                            AS avg_units,
       round(avg(level), 3)                              AS avg_level,
       round(avg(gold_left), 3)                          AS avg_gold_left,
       round(avg(item_slot_n), 3)                        AS avg_item_slots,
       round(avg(cost_sum), 3)                           AS avg_cost_sum,
       round(avg(trait_active_n), 3)                     AS avg_active_traits
FROM v2_tft.fact_board
GROUP BY placement
ORDER BY placement;
