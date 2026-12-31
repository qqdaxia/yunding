-- =====================================================================
-- ddl_v2.sql  —  TFT 事件级事实层 v2（只定义，不执行）
-- 生成：2026-12-20  |  配套文档：docs/data_model_v2.md
-- 引擎：DuckDB 2.0.1（Parquet 落盘 / DuckDB 查询）
--
-- 使用约束（写死）：
--   1. 本文件只创建独立命名空间 v2_tft 与 v1_compat，**不触碰** store/ 下
--      任何现有表（snapshots/、dim_v2/*.csv、official/）。
--   2. 团队成员不得在 run_all.sh / src/*.py 中自动执行本文件；
--      建库属数据工程师的独立动作，且需先过 docs/data_model_v2.md §10 验收。
--   3. DuckDB 2.0.1 实测**会强制** FK（插入时校验父行存在），并且
--      **不支持 UPDATE 仍被引用的父行**（报 "still referenced by a foreign key"）。
--      因此：①先父后子的插入顺序不可颠倒；②participant 的派生计数
--      （traits_n/augments_n）必须在插入时算好，不能用事后 UPDATE；
--      ③修正/重跑走"分区重建"：先删子表行，再删父行，再整批插入。
--      约束仍以"声明 + 装载期校验 SQL"双轨存在，校验清单见文档 §10。
--   4. 类型长度（VARCHAR(n)）在 DuckDB 内不强制，仅作文档契约；
--      若要迁到 PostgreSQL/ClickHouse，按长度重新评估。
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS v2_tft;

-- ---------------------------------------------------------------------
-- 0. 支撑维表：patch 日历（事件时间轴上界）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.dim_patch (
    game              VARCHAR(8)   NOT NULL,
    patch_id          VARCHAR(16)  NOT NULL,   -- 'tft:19.2'
    official_version  VARCHAR(16),             -- '16.24'；JJC 为 '19.19.3'
    effective_at      TIMESTAMPTZ  NOT NULL,   -- patch 生效时刻（CST）
    end_at            TIMESTAMPTZ,             -- 下一 patch 生效时刻；NULL=仍生效
    date_basis        VARCHAR(200),            -- 依据原文，不得空口写日期
    evidence_level    VARCHAR(20)  NOT NULL,   -- measured/official_editorial/inferred
    calendar_source   VARCHAR(120),            -- config.json#patch_calendar_ts 等
    PRIMARY KEY (game, patch_id),
    CHECK (evidence_level IN ('measured','official_editorial','inferred')),
    CHECK (end_at IS NULL OR end_at > effective_at)
);

-- ---------------------------------------------------------------------
-- 1. 支撑维表：抓取批次（知识时间锚点）
--    现有管线没有逐行抓取时间，本表是补齐知识时间的唯一入口。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.dim_capture_batch (
    capture_batch_id  VARCHAR(40)  NOT NULL,
    game              VARCHAR(8)   NOT NULL,
    source_id         VARCHAR(24)  NOT NULL,   -- riot_match_v1 / dakgg_external / gtimg_*
    captured_at       TIMESTAMPTZ  NOT NULL,   -- 我们抓到该批的时刻
    raw_uri           VARCHAR(300),            -- raw/matches.json 等
    src_sha256        VARCHAR(64)  NOT NULL,   -- 批次整体哈希
    row_count         BIGINT       NOT NULL,
    pipeline_version  VARCHAR(16)  NOT NULL,
    status            VARCHAR(12)  NOT NULL,   -- ok/partial/failed
    note              VARCHAR(200),
    PRIMARY KEY (capture_batch_id),
    CHECK (status IN ('ok','partial','failed'))
);

-- ---------------------------------------------------------------------
-- 2. fact_match —— 局（1 行 = 1 局）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_match (
    game              VARCHAR(8)   NOT NULL,   -- 'tft'
    platform          VARCHAR(8)   NOT NULL,   -- 'kr'；raw metadata 的 KR_ 前缀
    match_id          VARCHAR(32)  NOT NULL,   -- 去前缀的 Riot matchId
    game_datetime     TIMESTAMPTZ  NOT NULL,   -- 事件时间（对局时刻）
    game_creation     TIMESTAMPTZ,             -- raw info.gameCreation
    game_length_sec   DECIMAL(8,2) NOT NULL,
    queue_id          SMALLINT     NOT NULL,
    tft_set           SMALLINT     NOT NULL,
    tft_set_core_name VARCHAR(24),             -- raw 'TFTSet19'
    game_version_raw  VARCHAR(64)  NOT NULL,   -- 'TFT Unreal Version ?.?.?.?'（不可判 patch）
    patch_id          VARCHAR(16)  NOT NULL,   -- 'tft:19.2'，派生
    patch_effective_at TIMESTAMPTZ NOT NULL,   -- 来自 dim_patch，派生
    patch_inference   VARCHAR(24)  NOT NULL,   -- inferred_by_game_datetime
    source_id         VARCHAR(24)  NOT NULL,
    source_match_id   VARCHAR(40)  NOT NULL,   -- 'KR_8501489460' 原样
    capture_batch_id  VARCHAR(40)  NOT NULL,   -- FK → dim_capture_batch
    captured_at       TIMESTAMPTZ  NOT NULL,   -- 知识时间（冗余，便于裁剪）
    src_sha256        VARCHAR(64)  NOT NULL,   -- 单局 raw JSON 哈希
    ingested_at       TIMESTAMPTZ  NOT NULL,
    schema_version    SMALLINT     NOT NULL,
    quality_flags     VARCHAR(200),
    PRIMARY KEY (game, platform, match_id),
    UNIQUE (game, source_id, source_match_id),
    FOREIGN KEY (game, patch_id) REFERENCES v2_tft.dim_patch (game, patch_id),
    FOREIGN KEY (capture_batch_id) REFERENCES v2_tft.dim_capture_batch (capture_batch_id),
    CHECK (game IN ('tft','jjc')),
    CHECK (game <> 'tft' OR queue_id = 1100),
    CHECK (game_length_sec > 0),
    CHECK (game_datetime >= patch_effective_at),
    CHECK (patch_inference IN ('inferred_by_game_datetime','official_measured'))
);

-- ---------------------------------------------------------------------
-- 3. fact_participant —— 玩家-局（1 行 = 1 人 1 局；= 模型层的 board）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_participant (
    game              VARCHAR(8)   NOT NULL,
    platform          VARCHAR(8)   NOT NULL,
    match_id          VARCHAR(32)  NOT NULL,
    puuid             VARCHAR(80)  NOT NULL,
    placement         SMALLINT     NOT NULL,
    level             SMALLINT     NOT NULL,
    gold_left         SMALLINT     NOT NULL,
    gold_outlier      BOOLEAN      NOT NULL,   -- gold_left > 200
    last_round        SMALLINT     NOT NULL,   -- 终局回合（post-hoc；仅描述，禁止入模/预测）
    time_eliminated   DECIMAL(8,2) NOT NULL,   -- 秒；raw 100% 覆盖，禁止置 NULL；post-hoc 仅描述
    elim_ratio        DECIMAL(6,4) NOT NULL,   -- time_eliminated / game_length_sec；post-hoc 仅描述
    win_top4          BOOLEAN      NOT NULL,   -- Riot 字段名 win，语义=前四
    total_damage_to_players INTEGER NOT NULL,  -- 恒 0，仅留档
    damage_unpopulated BOOLEAN     NOT NULL,   -- 恒 true
    players_eliminated SMALLINT    NOT NULL,   -- 恒 0，仅留档
    elim_unpopulated  BOOLEAN      NOT NULL,   -- 恒 true
    units_n           SMALLINT     NOT NULL,   -- raw 数组长度，含 0
    traits_n          SMALLINT     NOT NULL,   -- 派生：该人在 fact_trait_active 的行数
    augments_n        SMALLINT     NOT NULL,   -- 派生：0（源未填充）
    has_board         BOOLEAN      NOT NULL,   -- units_n > 0
    quality_flags     VARCHAR(200),
    PRIMARY KEY (game, platform, match_id, puuid),
    UNIQUE (game, platform, match_id, placement),
    FOREIGN KEY (game, platform, match_id)
        REFERENCES v2_tft.fact_match (game, platform, match_id),
    CHECK (placement BETWEEN 1 AND 8),
    CHECK (level BETWEEN 1 AND 11),
    CHECK (gold_left >= 0),
    CHECK (time_eliminated >= 0),
    CHECK (win_top4 = (placement <= 4)),
    CHECK (has_board = (units_n > 0)),
    CHECK (units_n BETWEEN 0 AND 20)
);

-- ---------------------------------------------------------------------
-- 4. fact_unit_slot —— 单位槽（1 行 = 1 个棋盘单位）
--    unit_seq 仅用于唯一化，不是站位、不是上场顺序。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_unit_slot (
    game              VARCHAR(8)   NOT NULL,
    platform          VARCHAR(8)   NOT NULL,
    match_id          VARCHAR(32)  NOT NULL,
    puuid             VARCHAR(80)  NOT NULL,
    unit_seq          SMALLINT     NOT NULL,   -- 确定性序号（见文档 §4.3）
    raw_seq           SMALLINT     NOT NULL,   -- raw units 数组原始下标（审计用）
    character_id_raw  VARCHAR(80)  NOT NULL,   -- 'DA_Karthus19'
    unit_key          VARCHAR(64),             -- 'tft:u:100xxx'；未解析为 NULL
    star              SMALLINT     NOT NULL,   -- raw tier 1–4
    rarity_raw        SMALLINT     NOT NULL,   -- raw rarity 0–4（≠ cost）
    cost              SMALLINT,                -- 费用 1/2/3/4/5/7；未解析为 NULL（D47）
    cost_source       VARCHAR(12)  NOT NULL,   -- dim_exact/alias/rarity/none（D47：禁止无标记填满）
    cost_ref          VARCHAR(120),            -- 溯源：'dim_tft_lineup_unit_alias:DA_19_Ahri' 或 'rarity:3'
    is_shop           BOOLEAN,
    item_n            SMALLINT     NOT NULL,   -- 0–3
    quality_flags     VARCHAR(200),
    PRIMARY KEY (game, platform, match_id, puuid, unit_seq),
    UNIQUE (game, platform, match_id, puuid, raw_seq),
    FOREIGN KEY (game, platform, match_id, puuid)
        REFERENCES v2_tft.fact_participant (game, platform, match_id, puuid),
    CHECK (unit_seq BETWEEN 0 AND 19),
    CHECK (raw_seq BETWEEN 0 AND 19),
    CHECK (star BETWEEN 1 AND 4),
    CHECK (rarity_raw BETWEEN 0 AND 9),
    CHECK (item_n BETWEEN 0 AND 3),
    CHECK (cost IS NULL OR cost IN (1,2,3,4,5,6,7)),
    CHECK (cost_source IN ('dim_exact','alias','rarity','none')),
    CHECK ((cost IS NULL AND cost_source = 'none')
        OR (cost IS NOT NULL AND cost_source IN ('dim_exact','alias','rarity')))
);

-- ---------------------------------------------------------------------
-- 5. fact_item_slot —— 装备槽（1 行 = 1 个装备位；同名装备可占 2–3 槽）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_item_slot (
    game              VARCHAR(8)   NOT NULL,
    platform          VARCHAR(8)   NOT NULL,
    match_id          VARCHAR(32)  NOT NULL,
    puuid             VARCHAR(80)  NOT NULL,
    unit_seq          SMALLINT     NOT NULL,
    item_slot         SMALLINT     NOT NULL,   -- 1–3，保持 itemNames 顺序；非合成顺序
    item_id_raw       VARCHAR(80)  NOT NULL,   -- 'DA_GiantSlayer'
    item_key          VARCHAR(64),             -- 'tft:i:9xxxx'；未解析为 NULL
    is_component      BOOLEAN,                 -- 来自 dim_tft_item
    quality_flags     VARCHAR(200),
    PRIMARY KEY (game, platform, match_id, puuid, unit_seq, item_slot),
    FOREIGN KEY (game, platform, match_id, puuid, unit_seq)
        REFERENCES v2_tft.fact_unit_slot (game, platform, match_id, puuid, unit_seq),
    CHECK (item_slot BETWEEN 1 AND 3)
);

-- ---------------------------------------------------------------------
-- 6. fact_trait_active —— 棋盘出现的羁绊（含未达档；用 is_active 区分）
--    "active" 指"棋盘上出现"，不等于 tier_current>0。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_trait_active (
    game              VARCHAR(8)   NOT NULL,
    platform          VARCHAR(8)   NOT NULL,
    match_id          VARCHAR(32)  NOT NULL,
    puuid             VARCHAR(80)  NOT NULL,
    trait_id_raw      VARCHAR(80)  NOT NULL,   -- 'DA_Arcanist19'
    trait_key         VARCHAR(64),             -- 'tft:t:xxxxx'；未解析为 NULL
    num_units         SMALLINT     NOT NULL,   -- 实测恒 >=1
    tier_current      SMALLINT     NOT NULL,   -- breakpoint 档位 0–7
    style             SMALLINT     NOT NULL,   -- 显示档位 0–5（与 tier_current 不同刻度）
    tier_total        SMALLINT     NOT NULL,   -- 该羁绊总档数 1–7
    is_active         BOOLEAN      NOT NULL,   -- = (tier_current > 0)
    is_unique_trait   BOOLEAN      NOT NULL,   -- 名字以 _UniqueTrait 结尾
    quality_flags     VARCHAR(200),
    PRIMARY KEY (game, platform, match_id, puuid, trait_id_raw),
    FOREIGN KEY (game, platform, match_id, puuid)
        REFERENCES v2_tft.fact_participant (game, platform, match_id, puuid),
    CHECK (num_units >= 1),
    CHECK (tier_current BETWEEN 0 AND 7),
    CHECK (style BETWEEN 0 AND 5),
    CHECK (tier_total BETWEEN 1 AND 7),
    CHECK (is_active = (tier_current > 0))
);

-- ---------------------------------------------------------------------
-- 7. fact_augment —— 强化（当前源为空：建表留位，0 行）
--    槽位上限未实测（raw 无 augments 数组），1–6 为预留，实测后须复核。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.fact_augment (
    game              VARCHAR(8)   NOT NULL,
    platform          VARCHAR(8)   NOT NULL,
    match_id          VARCHAR(32)  NOT NULL,
    puuid             VARCHAR(80)  NOT NULL,
    augment_slot      SMALLINT     NOT NULL,
    augment_id_raw    VARCHAR(80)  NOT NULL,   -- 'DA_AdvancedLoan'
    augment_key       VARCHAR(64),             -- 'tft:a:173734'
    quality_flags     VARCHAR(200) NOT NULL,   -- 恒 'source_empty'（当前）
    PRIMARY KEY (game, platform, match_id, puuid, augment_slot),
    FOREIGN KEY (game, platform, match_id, puuid)
        REFERENCES v2_tft.fact_participant (game, platform, match_id, puuid),
    CHECK (augment_slot BETWEEN 1 AND 6)
);

-- ---------------------------------------------------------------------
-- 8. key_quarantine —— 未解析/冲突实体（禁止自动合并）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS v2_tft.key_quarantine (
    game              VARCHAR(8)   NOT NULL,
    etype             VARCHAR(8)   NOT NULL,   -- unit/item/trait/augment/lineup
    raw_id            VARCHAR(80)  NOT NULL,
    reason            VARCHAR(40)  NOT NULL,   -- not_in_dim/placeholder/ambiguous/alias_candidate
    rows_n            BIGINT       NOT NULL,
    first_seen_at     TIMESTAMPTZ  NOT NULL,
    last_seen_at      TIMESTAMPTZ  NOT NULL,
    status            VARCHAR(12)  NOT NULL,   -- open/resolved/rejected
    note              VARCHAR(200),
    PRIMARY KEY (game, etype, raw_id, reason),
    CHECK (etype IN ('unit','item','trait','augment','lineup')),
    CHECK (status IN ('open','resolved','rejected'))
);

-- ---------------------------------------------------------------------
-- 9. v1_compat —— 只读兼容视图（旧列名 → v2 事实表）
--    目的：eval/report 现有代码零改动读 v2；不写回、不物化。
-- ---------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS v1_compat;

CREATE OR REPLACE VIEW v1_compat.matches AS
SELECT m.match_id,
       epoch_ms(m.game_datetime)::BIGINT AS game_datetime,
       m.game_version_raw               AS game_version,
       m.tft_set,
       m.queue_id,
       m.game_length_sec                AS game_length,
       m.source_id                      AS source
FROM v2_tft.fact_match m;

CREATE OR REPLACE VIEW v1_compat.participants AS
SELECT p.match_id, p.puuid, p.placement, p.level, p.gold_left, p.last_round,
       p.total_damage_to_players AS total_damage,
       '' AS augments,
       p.units_n,
       '' AS traits
FROM v2_tft.fact_participant p;

CREATE OR REPLACE VIEW v1_compat.units AS
SELECT u.match_id,
       u.puuid,
       p.placement,
       u.character_id_raw AS character_id,
       u.star             AS tier,
       coalesce((SELECT string_agg(i.item_id_raw, '|' ORDER BY i.item_slot)
                 FROM v2_tft.fact_item_slot i
                 WHERE i.game = u.game AND i.platform = u.platform
                   AND i.match_id = u.match_id AND i.puuid = u.puuid
                   AND i.unit_seq = u.unit_seq), '') AS items
FROM v2_tft.fact_unit_slot u
JOIN v2_tft.fact_participant p
  ON p.game = u.game AND p.platform = u.platform
 AND p.match_id = u.match_id AND p.puuid = u.puuid;

CREATE OR REPLACE VIEW v1_compat.traits AS
SELECT t.match_id, t.puuid, p.placement,
       t.trait_id_raw AS trait,
       t.num_units,
       t.style
FROM v2_tft.fact_trait_active t
JOIN v2_tft.fact_participant p
  ON p.game = t.game AND p.platform = t.platform
 AND p.match_id = t.match_id AND p.puuid = t.puuid;
