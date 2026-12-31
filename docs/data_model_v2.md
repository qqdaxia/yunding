# 数据模型 v2 规范（TFT 事件级事实层）

- 版本：v2.0-draft｜日期：2026-12-20｜范围：TFT 19.2（Set 19），JJC 用同构 DDL 单独建库
- 性质：**只出文档与可选 DDL**。未执行建库、未改 `store/` 任何现有表、未重跑评估
- 配套 DDL：[ddl_v2.sql](../store/dim_v2/ddl_v2.sql)（未执行；仅在本机内存库做过语法与端到端装载校验）
- 输入核对（必须先说清楚，避免把不存在的东西当依据）：
  - `state/match_semantics_audit.md` ✅ 已用（2026-12-20）
  - `DATA_DICT.md` ✅ 已用
  - `store/snapshots/dt=2026-12-17` 表结构 ✅ 已用（实测表头与行数，见 §1.1）
  - `docs/math_model_enhancement_plan.md` ❌ **项目内不存在**。同名近似件为 [data_model_enhancement_plan.md](data_model_enhancement_plan.md)，本文按其 §2/§3 与 [item_model.md](item_model.md)、[PREREG.md](../experiments/PREREG.md) 推接口
  - `docs/papers_data_survey.md` ❌ **项目内不存在**（全目录检索无匹配）。本文未引用其任何内容；外部源边界改用 `data_model_enhancement_plan.md` §1.6 + `DATA_DICT.md` §7
  - 本沙盒无法与数据工程师/量化研究员直接对话，凡涉及口径冲突处均列在 §11 待裁决，不代替他们决定

---

## 0. 结论先行

### 0.1 一句话

**现有 4 张 CSV 不是"字段不够"，而是"粒度不够 + 语义错标"：`units`/`items` 没有槽位键，`win` 被当成分局结果，`time_eliminated`/`rarity`/`tier_current` 这些源里已有、快照里丢掉的字段让模型只能做半张表；v2 的核心动作是把快照重建成 6 张事件表，并给每行补上"抓取时间"这条知识时间轴。**

### 0.2 必须修的字段（不修就会算错，不是"更准一点"）

| # | 字段/问题 | 现状（实测） | v2 修法 | 不修的后果 |
|---|---|---|---|---|
| M1 | `win` 语义 | 快照中不存在；raw 中 41,772 个 true **恰好等于名次 1–4**，每局 4 个 | 落 `win_top4`，加约束 `= (placement<=4)`；吃鸡另派生 `is_first` | 任何"胜率"按第一名读会 **+31,329 行（+300%）**，50.00% vs 12.50% |
| M2 | `time_eliminated` | raw **83,544/83,544 有值**，快照**无此列**（表层面 100% 缺失） | 落 `time_eliminated` + `elim_ratio` | 无法做"快慢局/淘汰时点"；用 `IS NULL` 判存活会 0 命中 |
| M3 | 单位唯一键 | `(match,puuid,character_id,tier,items)` 仍撞 **1,722 行 / 861 组 / 824 人**，全部是无装备同名单位 | 加 `unit_seq`（0–13），PK 变 `(…,unit_seq)`；实测撞键 **0** | 同名无装备单位不可区分，按人聚合会双重计数 |
| M4 | 装备槽键 | 无 `item_slot`；同名装备 **31,347 个单位** 无法指位 | 加 `item_slot`（1–3），PK `(…,unit_seq,item_slot)`；实测撞键 **0** | 三件套组合键只能"可读不可回溯"，n 是槽位不是单位 |
| M5 | `items` 空值表示 | 写入 `''`，DuckDB 读成 NULL（**302,812 行**）；`items=''` 过滤 0 命中 | 用"有无行"表达：无装备 = 0 行 + `item_n=0`，**禁止空串哨兵** | 任何 join/过滤静默漏 43.2% 单位行 |
| M6 | `rarity` / `tier_current` / `tier_total` | raw 有，快照**全部丢弃** | 落 `rarity_raw`、`tier_current`、`tier_total` | 费用/档位不可用；`style`（0–5）与 `tier_current`（0–7）是**两种刻度**，二者以 0 违例满足 `style=0 ⟺ tier_current=0`，但非零段数值不同，不能互相替代 |
| M7 | 抓取时间（知识时间） | 任何表、`manifest.json`（223 条，仅 path/bytes/sha256）都**没有 captured_at** | 新增 `dim_capture_batch` + 事实表 `captured_at`/`capture_batch_id` | 无法做 as-of 查询；改数后无法证明"当时看到的是哪一版" |
| M8 | 未解析实体 | 94 个 `character_id` 中 **2 个**（`DA_19_Ahri` 11,508 行、`DA_Seraphine19_Indie` 9,885 行）在 `dim_tft_unit.name_en` 无精确键；1 个装备占位 `TFT_Emblem_CHANGEME`（2,484 槽） | `unit_key` 按 `dim_tft_lineup_unit_alias` 补、`cost` 按 D47 带 `cost_source`；仍进 `key_quarantine`，`reason=key_unresolved` | 是**键解析**问题，不是费用值问题：两个 id 的 `rarity` 分别为 3/1（4 费/2 费），alias 指向的实体 cost 也是 4/2，**三源一致**（D47） |
| M9 | 读取参数造成的假列 | `match_semantics_audit.md` §2 的 `DESCRIBE` 输出含 `dt` 列，**实际文件没有 `dt` 列** | v2 用 `captured_at`/分区目录表达批次；读旧 CSV 一律 `hive_partitioning=false` | `read_csv_auto` 默认开启 hive 分区，会从目录名 `dt=…` 生成虚拟 `dt`，被误读成 schema 漂移 |
| M10 | 快照 schema 漂移 | `dt=2026-12-16/matches.csv` 无 `source` 列，`dt=2026-12-17` 有 | 契约固定列集 + `schema_version`；旧快照只读归档 | 跨快照 union 会静默错位/缺列 |
| M11 | 费用补全无溯源标记 | 现行 `src/model_v2.py` 已按 `name_en` → `dim_tft_lineup_unit_alias` 补全，unresolved=0（21,393 行走 alias，值 4/2 与 rarity、ddragon 一致）；**但不记录 cost 来源** | D47：加 `cost_source`/`cost_ref`；未解析保持 NULL 并计 `cost_unresolved_n` | 无法区分"dim 实测"与"别名/推断"；别名表一改就查不出哪些行被动过 |

### 0.3 仍然缺的字段（源里就没有，v2 不编造）

| 缺口 | 证据 | 影响 | v2 处理 |
|---|---|---|---|
| 逐局强化 | 83,544 人 `augments` 全空；raw participant **无 augments 数组**（C1：20 抽样 + 全语料 13,667 个 raw 文件 `grep -i augment` 命中 0，`docs/c1_augment_raw_probe.md`） | 强化使用率/胜率/携带率不可算（D33：**无合规数据源**） | 建 `fact_augment` **0 行留位**，`quality_flags='source_empty'` |
| 单位血量/伤害/击杀 | raw unit 只有 `character_id,itemNames,name,rarity,tier` | 无法算单位承伤/输出 | 不建列 |
| 站位坐标 | 同上；`unit_seq` 只是数组序号 | 前中后排不可测 | 不建列；站位只能引用官方处方 `fact_tft_lineup_board` |
| 装备合成顺序 | `itemNames` 只有顺序，无来源 | 只能给"栏位"不能给"先合哪件" | `item_slot` 明确标"非合成顺序" |
| 逐回合等级/金币/血量/商店 | match-v1 无 | 经济曲线、D 牌节奏不可测 | 不建列；仅录屏小样本 |
| 真实对位/战斗配对 | match-v1 无 | 克制只能机制推演 | 不建列 |
| 玩家段位/服务器 | `config` 只采 KR 大师+；fact 无段位 | 不能做段位分层 | 不建列；分层只能用 `level` |
| 国服逐局、JJC 逐局 | 无接口 | 国服结论不可下 | `game` 列区分，`tft` 库不含国服行 |
| `missions.PlayerScore2` 语义 | raw 有（样本=228），无公开定义 | 不可解释 | 不入模（记录在 §7.3） |
| `companion` / `riotId*` | raw 有 | 装饰/隐私 | 不入模 |

### 0.4 交付边界

- 新增文件仅 2 个：`docs/data_model_v2.md`（本文）、`store/dim_v2/ddl_v2.sql`（可选 DDL，未执行）。
- **未修改**：`store/snapshots/*`、`store/dim_v2/*.csv`、`store/official/*`、`src/*`、`eval/*`。
- DDL 只在 `:memory:` 库做过两轮校验：①语法（13 个对象创建成功）；②**端到端装载**（把 `dt=2026-12-17` 的 10,443 局按 §7 映射全量灌入内存库，行数、键、约束、宽表聚合逐项对齐，见 §1.3）。**未落盘、未连接任何现有库、未生成任何 Parquet。**

---

## 1. 现状核实（本文所有数字的来源）

### 1.1 快照实测（`dt=2026-12-17`，DuckDB 2.0.1）

| 表 | 行数 | 列（实测表头） |
|---|---|---|
| matches.csv | 10,443 | `match_id, game_datetime, game_version, tft_set, queue_id, game_length, source` |
| participants.csv | 83,544 | `match_id, puuid, placement, level, gold_left, last_round, total_damage, augments, units_n, traits` |
| units.csv | 700,945 | `match_id, puuid, placement, character_id, tier, items` |
| traits.csv | 849,716 | `match_id, puuid, placement, trait, num_units, style` |

派生规模（本次实测，非引用）：装备槽 **1,013,715**；有装备单位 **398,133**；三件套单位 **282,674**；同名装备重复单位 **31,347**；同名棋子 **2,813 人**；`units_n=0` 且无羁绊行 **69 人**（同时无 unit 行）。

**`dt` 是虚拟列（M9 更正）**：`read_csv_auto('…/dt=2026-12-17/participants.csv')` 默认 `hive_partitioning=true`，会从目录名生成 `dt` 列——实测默认 **11 列**、加 `hive_partitioning=false` 后 **10 列**，与文件表头一致。文件本身（含 `dt=2026-12-20`）都没有 `dt` 列，因此这是**读取参数问题，不是 schema 漂移**；读旧 CSV 一律显式 `hive_partitioning=false`。

**12-20 快照已变化（不在本文基线内，仅登记）**：`participants` 去掉 `total_damage`、加 `time_eliminated`；`units` 加 `unit_seq`/`item_n`；新增 `items.csv`（`match_id,puuid,unit_seq,item_slot,item`）；`traits`/`matches` 未变。因此"只能从 raw 拿"的范围缩小为 `win`、`rarity`、`tier_current`、`tier_total`、`gameCreation`、`platform` 六项（与 `model_v2_fieldmap.md` C2 一致）。

### 1.2 raw 字段可用性（`raw/matches.json`，当前 11,464 局；§中标注"快照子集"的按 10,443 局复算）

- `info` 额外可用：`gameCreation`（样本比 `game_datetime` 早 2,320,107 ms）、`tft_set_core_name='TFTSet19'`、`endOfGameResult='GameComplete'`、`mapId=22`、`product_id='teamfighttactics'`。
- participant 额外可用：`time_eliminated`（0 缺失）、`win`（=前四）、`players_eliminated`（恒 0）、`total_damage_to_players`（恒 0）、`companion`、`riotIdGameName/Tagline`、`missions`。
- unit 额外可用：`rarity`（实测 0–4；`rarity 4` 同时覆盖 5 费与 4 个 7 费特殊单位）、`name`（实测为空串）。
- trait 额外可用：`tier_current`（0–7）、`tier_total`（1–7）。
- `game_version` 全部为 `TFT Unreal Version ?.?.?.?` → **不能用它判 patch**。

### 1.3 用 raw 复算 v2 装载结果（10,443 局子集，验证映射可落地）

| 检查 | 结果 |
|---|---|
| 局 / 人 / 单位行 | 10,443 / 83,544 / 700,945（与快照逐项相等） |
| 装备槽 | 1,013,715（与 `sum(item_n)` 相等） |
| 新 PK `(match,puuid,unit_seq)` 撞键 | **0** |
| 新 PK `(match,puuid,unit_seq,item_slot)` 撞键 | **0** |
| `win_top4 = (placement<=4)` 违例 | **0** |
| `time_eliminated` 空值 | **0** |
| 羁绊行 / 其中 `is_active` / 其中 `_UniqueTrait` | 849,716 / 611,518 / 98,905 |
| 非 unique 羁绊中未达档（`style=0`） | 238,198（占非 unique 的 31.7%） |
| `style=0` 与 `tier_current=0` 不等价的行 | **0** |
| 未解析单位行 | 21,393（3.05%） |
| `v1_compat.units` 展开回串 vs 旧 `units.csv` 多重集差异 | **0 行**（含 302,812 个空串） |
| 宽表聚合 `sum(item_slot_n)/sum(item_unit_n)/sum(item_dupe_unit_n)` | 1,013,715 / 398,133 / 31,347 |
| 外键行为（实测发现） | DuckDB 2.0.1 **强制 FK**，且**不支持 UPDATE 被引用的父行** → 派生计数须在插入时算好，修正走分区重建（见 §7.5） |

---

## 2. 范围、粒度与键

### 2.1 三条线不混

| 线 | game | patch | 物理位置 | 说明 |
|---|---|---|---|---|
| TFT 逐局 | `tft` | `tft:19.2` | `v2_tft` schema | 本文主体 |
| JJC 聚合 | `jjc` | `jjc:19.19.3` | `v2_jjc` schema（同构 DDL） | 无逐局，只有 dim/聚合；`fact_*` 表可建但为空 |
| 官方聚合榜 | `tft` | `tft:19.2` | 保持 `store/official/` 不动 | 分母独立，**不 join 逐局** |

### 2.2 粒度（一个研究问题对应一张表，禁止用宽表硬塞）

| 表 | 粒度 | 行数基线（12-17） | 回答什么问题 |
|---|---|---|---|
| `fact_match` | 1 局 | 10,443 | 批次、patch、时长 |
| `fact_participant` | 1 人 1 局（= board） | 83,544 | 名次、等级、淘汰时点 |
| `fact_unit_slot` | 1 个棋盘单位 | 700,945 | 棋子份数、星级、费用 |
| `fact_item_slot` | 1 个装备位 | 1,013,715 | 单件/组合的槽位级事实 |
| `fact_trait_active` | 1 人 1 局 1 羁绊 | 849,716 | 羁绊档位与激活 |
| `fact_augment` | 1 人 1 局 1 强化槽 | **0**（源空） | 强化（当前不可用） |

### 2.3 键规则

- 实体键沿用 `game:etype:sid`（`tft:u:100572` / `tft:i:93682` / `tft:t:10513` / `tft:a:173734`）；**名称与别名不进键**。
- 事实表主键由"局键 + 人键 + 槽位"组成，实体键只作外键属性：`(game, platform, match_id, puuid, unit_seq[, item_slot])`。
- `match_id` 为去 `KR_` 前缀的 Riot matchId；**`platform` 必须入键**，否则跨区同名 id 会合并（现状 `store.py:17` 直接剥前缀、不记平台）。
- `unit_seq` / `item_slot` 是**槽位序号，不是站位、不是上场顺序、不是合成顺序**（Riot 不保证数组顺序在重抓时稳定）。

---

## 3. 物理形态与分区

- 列式 Parquet + DuckDB 查询；每表一份 `_schema_version`，`patch_id` 作 Hive 分区。
- 目录：`store/v2/<table>/patch_id=tft_19.2/part-*.parquet`（分区目录名把 `:` 换成 `_`，列值仍为 `tft:19.2`；Windows 兼容）。
- 分区键：`patch_id`；二级可选 `dt=YYYY-MM-DD`（按 `game_datetime` CST 日期），只在单 patch 超过 5,000 万行时启用。
- 命名空间：`v2_tft` / `v2_jjc` / `v1_compat` 三个 schema。**不用 `fact_tft_*` 前缀堆文件名**——现有 `store/dim_v2/` 是 TFT/JJC 混放的 CSV 目录，v2 用 schema 隔离，避免名字越拉越长。
- 与现有 `store/dim_v2/*.csv` 的关系：**只读复用**（`dim_tft_unit/item/trait/augment`、`patch_calendar`），不复制、不改写。

---

## 4. 表定义

完整类型与约束见 [ddl_v2.sql](../store/dim_v2/ddl_v2.sql)；本节给语义、键与"为什么"。

### 4.1 `fact_match`（局）

| 字段 | 类型 | 来源/派生 | 约束 |
|---|---|---|---|
| `game` | VARCHAR(8) | 常量 `tft` | PK；`IN ('tft','jjc')` |
| `platform` | VARCHAR(8) | raw `metadata.match_id` 前缀 `KR_` → `kr` | PK |
| `match_id` | VARCHAR(32) | 去前缀 matchId | PK |
| `game_datetime` | TIMESTAMPTZ | raw `info.game_datetime`（ms） | 事件时间，NOT NULL |
| `game_creation` | TIMESTAMPTZ | raw `info.gameCreation` | 可空；仅审计 |
| `game_length_sec` | DECIMAL(8,2) | raw `info.game_length` | >0；实测 1,813.2–2,721.0 |
| `queue_id` | SMALLINT | raw | `tft` 必须 1100 |
| `tft_set` | SMALLINT | raw | 19 |
| `tft_set_core_name` | VARCHAR(24) | raw `TFTSet19` | 可空 |
| `game_version_raw` | VARCHAR(64) | raw 原文 | **明确不可用于判 patch** |
| `patch_id` | VARCHAR(16) | 派生 `patch_of(game_datetime)` | FK → `dim_patch` |
| `patch_effective_at` | TIMESTAMPTZ | 派生，取 `dim_patch.effective_at` | `game_datetime >= patch_effective_at` |
| `patch_inference` | VARCHAR(24) | `inferred_by_game_datetime` | 枚举 |
| `source_id` | VARCHAR(24) | `riot_match_v1` / `dakgg_external` | UNIQUE(game,source_id,source_match_id) |
| `source_match_id` | VARCHAR(40) | `KR_8501489460` 原样 | 可追溯 |
| `capture_batch_id` | VARCHAR(40) | FK → `dim_capture_batch` | 知识时间锚点 |
| `captured_at` | TIMESTAMPTZ | 批次抓取时刻（冗余） | 知识时间 |
| `src_sha256` | VARCHAR(64) | 单局 raw JSON 哈希 | 不可变证据 |
| `ingested_at` | TIMESTAMPTZ | 写入时刻 | 与 `captured_at` 区分 |
| `schema_version` | SMALLINT | 2 | 契约版本 |
| `quality_flags` | VARCHAR(200) | 逗号串 | 如 `captured_at_backfilled` |

PK `(game, platform, match_id)`；分区 `patch_id`。

### 4.2 `fact_participant`（玩家-局 = board）

| 字段 | 类型 | 来源/派生 | 约束 |
|---|---|---|---|
| `placement` | SMALLINT | raw | 1–8；`UNIQUE(game,platform,match_id,placement)` |
| `level` | SMALLINT | raw | 1–11（11 级 16 人不得丢） |
| `gold_left` | SMALLINT | raw | ≥0；`gold_outlier = gold_left>200`（实测 max 1,350，>100 有 108 人，>200 有 1 人） |
| `last_round` | SMALLINT | raw | 实测 10–44 |
| `time_eliminated` | DECIMAL(8,2) | raw（**必须补**） | ≥0；0 缺失 |
| `elim_ratio` | DECIMAL(6,4) | `time_eliminated/game_length_sec` | 派生 |
| `win_top4` | BOOLEAN | raw `win`（**改名**） | `= (placement<=4)` 硬约束 |
| `total_damage_to_players` | INTEGER | raw | 恒 0，留档 |
| `damage_unpopulated` | BOOLEAN | 常量 true | 进入任何均值/模型即违约 |
| `players_eliminated` | SMALLINT | raw | 恒 0，留档 |
| `elim_unpopulated` | BOOLEAN | 常量 true | 同上 |
| `units_n` | SMALLINT | raw 数组长度 | 0–20；实测 0–14 |
| `traits_n` | SMALLINT | 派生：该人 `fact_trait_active` 行数 | 与子表一致 |
| `augments_n` | SMALLINT | 派生：0 | 与 `fact_augment` 一致 |
| `has_board` | BOOLEAN | `units_n>0` | 69 人 false |
| `quality_flags` | VARCHAR(200) | 逗号串 | |

PK `(game,platform,match_id,puuid)`；FK → `fact_match`。

**注意 `is_first` 不落列**：吃鸡由 `placement=1` 派生，避免再造一个语义易错的结果字段。

**`traits_n`/`augments_n` 必须在插入 participant 时算好**：DuckDB 2.0.1 强制外键，且不支持 UPDATE 已被子表引用的父行（实测报 `still referenced by a foreign key`）。装载顺序固定为 暂存表 → 预聚合 → 一次插入。

### 4.3 `fact_unit_slot`（单位槽）

| 字段 | 类型 | 来源/派生 | 约束 |
|---|---|---|---|
| `unit_seq` | SMALLINT | **确定性序号**：在同一 `(match,puuid)` 内按 `(character_id, star, items_raw, raw_seq)` 排序后取 0..n−1 | PK；0–19；实测 max 13 |
| `raw_seq` | SMALLINT | raw `units` 数组原始下标 | UNIQUE(…,raw_seq)；审计/重放用 |
| `character_id_raw` | VARCHAR(80) | raw `DA_Karthus19` | NOT NULL |
| `unit_key` | VARCHAR(64) | `dim_tft_unit.name_en → unit_key` | 可空；未解析进 quarantine |
| `star` | SMALLINT | raw `tier` | 1–4（4 星 139 行不得丢） |
| `rarity_raw` | SMALLINT | raw `rarity` | 0–4（实测）；**≠ cost** |
| `cost` | SMALLINT | `dim_tft_unit.cost` → alias → rarity（D47） | 1/2/3/4/5/7；仍无证据为 NULL |
| `cost_source` | VARCHAR(12) | D47 溯源标记 | NOT NULL；∈ `dim_exact/alias/rarity/none`，与 `cost` 空值一一对应 |
| `cost_ref` | VARCHAR(120) | 溯源明细 | 如 `dim_tft_lineup_unit_alias:DA_19_Ahri`、`rarity:3` |
| `is_shop` | BOOLEAN | dim | 可空 |
| `item_n` | SMALLINT | `len(itemNames)` | 0–3 |
| `quality_flags` | VARCHAR(200) | | 如 `unit_unresolved` |

PK `(game,platform,match_id,puuid,unit_seq)`；FK → `fact_participant`。

**为什么 `unit_seq` 要"确定性排序"而不是直接用数组下标**：数组下标在重抓时可能变，会让同一局在两次装载中产生不同的序号，破坏幂等（§7.5）。按内容排序后，只要内容相同，序号就相同；内容完全相同的同名同星无装备单位互换序号也无影响（行内容一致）。`raw_seq` 保留原顺序，供审计回答"原文第几个"。

### 4.4 `fact_item_slot`（装备槽）

| 字段 | 类型 | 来源/派生 | 约束 |
|---|---|---|---|
| `unit_seq` | SMALLINT | FK | PK |
| `item_slot` | SMALLINT | `itemNames` 顺序 1..n | PK；1–3 |
| `item_id_raw` | VARCHAR(80) | `DA_GiantSlayer` | NOT NULL |
| `item_key` | VARCHAR(64) | `dim_tft_item.api_name → item_key` | 可空 |
| `is_component` | BOOLEAN | dim | 可空 |
| `quality_flags` | VARCHAR(200) | | 占位符标 `item_placeholder` |

PK `(game,platform,match_id,puuid,unit_seq,item_slot)`；FK → `fact_unit_slot`。

### 4.5 `fact_trait_active`（棋盘羁绊）

| 字段 | 类型 | 来源/派生 | 约束 |
|---|---|---|---|
| `trait_id_raw` | VARCHAR(80) | raw `name` | PK 组成 |
| `trait_key` | VARCHAR(64) | `dim_tft_trait.api_name → trait_key` | 可空；实测 31/31 + 18/18 全解析 |
| `num_units` | SMALLINT | raw | ≥1（实测无 0） |
| `tier_current` | SMALLINT | raw（**必须补**） | 0–7 |
| `style` | SMALLINT | raw | 0–5；**与 `tier_current` 不同刻度，二者都留** |
| `tier_total` | SMALLINT | raw（**必须补**） | 1–7 |
| `is_active` | BOOLEAN | `tier_current>0` | 硬约束 `= (tier_current>0)` |
| `is_unique_trait` | BOOLEAN | `trait_id_raw LIKE '%_UniqueTrait'` | 硬约束 |

PK `(game,platform,match_id,puuid,trait_id_raw)`；FK → `fact_participant`。

**命名澄清**：表名里的 "active" 指"出现在棋盘上的羁绊记录"，**不等于** `is_active=true`。为什么不只存激活的：①会丢 238,198 行（非 unique 的 31.7%），不可逆；②现有 `metrics.json` 的 traits 口径**没有**过滤未激活行，v2 若偷偷过滤会让历史对比失真。用标志位把选择权交给下游。

### 4.6 `fact_augment`（强化，留位）

| 字段 | 类型 | 说明 |
|---|---|---|
| `augment_slot` | SMALLINT | PK；**1–6 为预留，未实测**（源为空，无数组可量） |
| `augment_id_raw` | VARCHAR(80) | 未来若填充，形如 `DA_AdvancedLoan` |
| `augment_key` | VARCHAR(64) | `dim_tft_augment.api_name → augment_key`（355 条已就绪） |
| `quality_flags` | VARCHAR(200) | 当前恒 `source_empty` |

PK `(game,platform,match_id,puuid,augment_slot)`；FK → `fact_participant`；**当前 0 行**。

### 4.7 支撑表

- `dim_patch`：`(game,patch_id)` PK，`effective_at` 为**事件时间上的 patch 生效时刻**（19.1 = `2026-12-02T00:00:00+08:00`，19.2 = `2026-12-16T05:00:00+08:00`，取自 `config.json#patch_calendar_ts`），`end_at` 由下一 patch 生效时刻回填。现有 `patch_calendar.csv` 只有 `DATE` 精度，缺时刻，**这是必须补的一列**。
- `dim_capture_batch`：知识时间锚点。现有管线只在 `state/ledger.jsonl` 里有跑批时间（最近两条 `2026-12-19T21:51:18`、`2026-12-20T00:08:20`），`manifest.json` 只有哈希，**没有逐表抓取时间**。历史回填只能取 ledger 时间或文件 mtime，须标 `captured_at_backfilled`。
- `key_quarantine`：未解析/占位/疑似别名。冲突只进 quarantine，**禁止自动合并**（与命名规范一致）。

---

### 4.8 `fact_board`（board 层，**已落生产 2027-01-01**）

§4.2 的 `fact_participant` 与 §8.2 的 `feat_board_v2` 在实现上合成一张物理表：`v2_tft.fact_board`，粒度 1 行 = 1 玩家 1 局。

- DDL：[ddl_v2_board.sql](../store/dim_v2/ddl_v2_board.sql)（**每日构建执行**；与"只定义不执行"的 [ddl_v2.sql](../store/dim_v2/ddl_v2.sql) 分开）
- 构建：[src/build_v2_board.py](../src/build_v2_board.py)，`run_all.sh` 中位于 `eval.py`→`hypotheses.py` 之后
- 物理：`store/v2/fact_board/patch_id=tft_19.2/part-0.parquet`（发布物）；本地查询库 `state/v2_board/tft_v2.duckdb`（`state/` 不入公开仓）
- 视图：`v_board_main`（主口径切片）、`v_board_denominator`（分母自检，`ok` 必须 true）、`v_board_placement`（名次分布描述层）
- PK `(game, platform, match_id, puuid)`；`board_build` 单行存 `slice_sha256` / `slice_matches` / `rows_n` / `content_sha256` / `source_sha256`，并在库内 `CHECK (rows_n = slice_matches * 8)`

**分母（写死）**：board 行数 = 主口径切片局数 × 8。19.2 冻结口径 **9,286 局 → 74,288 行**；切片哈希 `528c5ab61f07899c…` 与 `eval/hypotheses.json` 的 `meta.slice_sha256` 同源。当前实测：74,288 行 / 9,286 局 / PK 撞键 0 / 每局 8 人且名次 1..8 各一次 / `units_n=0` 的 74 人保留。

**与 §8.2 `feat_board_v2` 的差异（以本节为准）**：

| # | 差异 | 原因 |
|---|---|---|
| B1 | **不含** `last_round` / `time_eliminated` / `elim_ratio` | LK-01 / D52：终局泄漏字段禁入生产表，`src/leak_guard.py` 在构建与测试两侧 fail-closed（列名过 `LEAK_NORMALIZED`）；原始值只在快照与 post-hoc 诊断里 |
| B2 | 增 `trait_max_style`，与 `trait_max_tier` 并列 | `tier_current`(0–7) 与 `style`(0–5) 两种刻度，不可互换 |
| B3 | 增 `trait_unique_n` / `trait_total_n` 口径的 `trait_rows+trait_unique_n` | `trait_rows` 排除 `_UniqueTrait`，对账需要能还原快照 traits 全量 |
| B4 | 增 `item_placeholder_n` | 占位符/未解析装备槽（当前 2,177，`TFT_Emblem_CHANGEME`），不能静默算作正常装备 |
| B5 | 增 `non_shop_unit_n` | dim 里 8 个 0 费单位是召唤物/克隆体（`is_shop=0`），费用 0 是实测值不是未知值；19.2 切片实测 0 行 |
| B6 | `augments_n` 恒 0、不建列 | D33：match-v1 无逐局强化，不造 usage/胜率 |

**对账（`dt=2026-12-24` 快照 / 19.2 切片）**：participants 74,288、units 624,515、items 904,729、traits 759,810，键集双向差 0；`sum(units_n)=624,515`、`sum(item_slot_n)=904,729`、`sum(trait_rows+trait_unique_n)=759,810`、`cost_unresolved_n=0`、`unit_unresolved_n=0`（2 个 id 走 alias）、`special_cost7_n=13,122`。

**不可用边界（同 §8.5，不因生产化放宽）**：全部字段仍是终局态，`predictive_use=prohibited`；强化类指标返回"不可算"；站位/伤害/逐回合/对位/段位无；逐局 `src_sha256` 不可得（只有批次级 `board_build.source_sha256`）；知识时间到批次不到单局。

**易错点（M9 复现）**：读 `store/v2/fact_board` 的 parquet 必须 `hive_partitioning=false`，否则目录名 `patch_id=tft_19.2` 会生成同名虚拟列，把列值读成 `tft_19.2`（构建首轮即在此处被 `v_board_denominator` 拦下）。

## 5. 时间轴与 PIT

### 5.1 两条轴

| 轴 | 字段 | 语义 | 现状 |
|---|---|---|---|
| 事件时间 | `game_datetime`、`game_creation`、`game_length_sec` | 对局何时发生 | 已有 |
| 事件时间（制度） | `patch_effective_at`、`dim_patch.end_at` | patch 何时生效 | `config` 有 TS，`patch_calendar.csv` 只有 DATE |
| 知识时间 | `captured_at`、`ingested_at`、`src_sha256`、`capture_batch_id` | 我们何时、抓到哪一版 | **现状缺失（M7）** |

### 5.2 patch 归属

- `game_version` 不可用（全为 `TFT Unreal Version ?.?.?.?`），只能按 `game_datetime` 对 `patch_calendar_ts` 取上界，标 `inferred_by_game_datetime`，**不得写成接口实测**。
- 19.2 首场可识别对局 `2026-12-16 05:00:37 CST`；因 04 时段无对局、05 时段为维护空窗，把分界定在 `05:00:00`。
- `R4 处方版本规则` 沿用增强方案：处方的 `simulator_edition=16.24` 且 `rel_time>=2026-12-16 05:00 CST` 才可标 `tft:19.2`。逐局事实表不涉及该规则。

### 5.3 as-of 查询模板

```sql
-- 截至某知识时刻 T，某 patch 的可用局（禁止用抓取晚于 T 的行回测 T 之前的结论）
SELECT count(*) AS n
FROM v2_tft.fact_match
WHERE patch_id = 'tft:19.2'
  AND captured_at <= TIMESTAMPTZ '2026-12-20 00:00:00+08:00';
```

三条硬规则：R1 只用 `captured_at <= T` 的行；R2 patch 按事件时间归属，不按抓取时间；R3 左删失——19.1 在语料起点前已生效的对局不可当"完整 19.1 赛季"。

历史行的 `captured_at` 是回填值（`quality_flags='captured_at_backfilled'`，只能取 ledger 跑批时间或文件 mtime），因此 as-of 精度到"批次"而不是"单局"；v2 上线后的新批次才是真实抓取时刻。

---

## 6. 缺失值、哨兵值与不可得

### 6.1 三类"恒值"字段

| 字段 | 处理 | 强制条款 |
|---|---|---|
| `total_damage_to_players` | 写入原值（0），`damage_unpopulated=true` | 任何 `avg()/sum()` 前必须过滤 `NOT damage_unpopulated` |
| `players_eliminated` | 写入原值（0），`elim_unpopulated=true` | 同上 |
| `augments` | 不写列；`augments_n=0`；`fact_augment` 0 行 | 强化类指标一律返回"不可算"，不得返回 0 或 NULL 均值 |

### 6.2 空串与 NULL

- **禁止把"没有"写成空串**。装备"没有" = `fact_item_slot` 无行 + `item_n=0`；羁绊"没有" = `fact_trait_active` 无行；强化"没有" = `fact_augment` 无行。
- `unit_key/item_key/trait_key/augment_key` 的 NULL 只表示"未解析"，必须同时有 `quality_flags` 与 `key_quarantine` 记录；**不得用 0、''、'unknown' 兜底**。
- `cost` 为 NULL 只表示"未解析单位"，聚合时必须显式给 `cost_unresolved_n`，不能让 NULL 静默当 0。

### 6.3 无单位参与者（69 人）

- 保留 `fact_participant` 行（名次有效），`units_n=0`、`has_board=false`、`traits_n=0`。
- 任何 `fact_participant ⋈ fact_unit_slot` **必须 LEFT JOIN**；`feat_board_v2` 的计数列用 `coalesce(...,0)`。
- 内连接会静默丢 69 人（0.083%），在名次闭合校验里表现为"每局不足 8 人"，必须报警而不是丢弃。

### 6.4 未解析实体（实测）

| 实体 | raw id | 行数 | 判定 | 处置 |
|---|---|---|---|---|
| unit | `DA_19_Ahri` | 11,508 | 实测 `rarity=3`（4 费档）；`dim_tft_unit` 无精确键，alias 指向 `tft:u:100572`（阿狸，cost 4） | 按 D47 补 `cost=4, cost_source='alias'`；quarantine 保留，`reason=key_unresolved` |
| unit | `DA_Seraphine19_Indie` | 9,885 | 实测 `rarity=1`（2 费档）；alias 指向 `tft:u:100636`（萨勒芬妮，cost 2） | 按 D47 补 `cost=2, cost_source='alias'`；同上 |
| item | `TFT_Emblem_CHANGEME` | 2,484 槽 | Riot 占位符，非真实装备 | `reason=placeholder`，`item_key=NULL`（无费用可补） |

> **更正（2026-12-20，依据 `docs/model_v2_fieldmap.md` §5.4/§7 与本次复核）**：本表早先版本把两个 id 的 `rarity` 写反了（误作 1/3），据此得出"按名称合并会污染费用"的结论**不成立**。实测 `DA_19_Ahri` rarity=3→4 费、`DA_Seraphine19_Indie` rarity=1→2 费，与 alias 目标实体的 cost（4/2）以及 ddragon 完全一致。因此这两条是**键解析缺口**（dim 无 `api_name` 精确行），不是费用档冲突；quarantine 仍需保留以守住"dim 无精确键"这条契约，但不再以"费用会被污染"为理由。见 D47。

---

## 7. CSV → v2 映射与迁移

### 7.1 字段级映射

> 用途说明：本节是"每一列从哪来"的对照表，**不是装载方案**。实际装载按 §7.4 S2 从 `raw/matches.json` 重解析；下表标"从 raw 补"的列**无法从 CSV 恢复**，标"删除"的列不进入 v2。

#### `matches.csv` → `fact_match`

| 旧列 | 新字段 | 处理 |
|---|---|---|
| `match_id` | `match_id` | 直传；`platform` 需从 raw 前缀补 |
| `game_datetime` | `game_datetime` | ms → TIMESTAMPTZ（CST 展示） |
| `game_version` | `game_version_raw` | 直传，标"不可判 patch" |
| `tft_set` / `queue_id` / `game_length` | `tft_set` / `queue_id` / `game_length_sec` | 直传 |
| `source` | `source_id` | 直传（12-16 快照无此列 → 置 `riot_match_v1` 并标 `schema_drift`） |
| — | `patch_id` / `patch_effective_at` | 派生（`patch_of`） |
| — | `game_creation` / `tft_set_core_name` / `source_match_id` | 从 raw 补 |
| — | `captured_at` / `src_sha256` / `capture_batch_id` | 从批次补（历史回填标 `captured_at_backfilled`） |

#### `participants.csv` → `fact_participant`

| 旧列 | 新字段 | 处理 |
|---|---|---|
| `match_id,puuid,placement,level,gold_left,last_round,units_n` | 同名 | 直传 |
| `total_damage` | `total_damage_to_players` | **改回原义名**，标 `damage_unpopulated` |
| `augments`（恒空串） | 删除；`augments_n=0` | 空串不得作为"无强化"的表示 |
| `traits`（`trait:num` 以竖线拼接的串） | 删除；`traits_n` 由子表计数 | 串是冗余，不落 |
| — | `time_eliminated` / `elim_ratio` | 从 raw 补 |
| — | `win_top4` | 从 raw `win` 改名 |
| — | `players_eliminated` / `elim_unpopulated` | 从 raw 补 |
| — | `gold_outlier` / `has_board` | 派生 |

#### `units.csv` → `fact_unit_slot` + `fact_item_slot`

| 旧列 | 新字段 | 处理 |
|---|---|---|
| `match_id,puuid` | 同名 | 直传 |
| `placement` | **删除** | 冗余，经 participant 取 |
| `character_id` | `character_id_raw` | 直传；`unit_key` 由 dim 解析 |
| `tier` | `star` | 改名（避免与"羁绊档位"混淆） |
| `items`（竖线分隔串，空串 302,812 行） | 展开为 `fact_item_slot` 行 | **必须拆表**；`item_n` 计数 |
| — | `unit_seq` / `raw_seq` | **只能从 raw 生成**（CSV 已丢数组顺序） |
| — | `rarity_raw` / `cost` / `is_shop` | 从 raw/dim 补 |

#### `traits.csv` → `fact_trait_active`

| 旧列 | 新字段 | 处理 |
|---|---|---|
| `match_id,puuid` | 同名 | 直传 |
| `placement` | **删除** | 冗余 |
| `trait` | `trait_id_raw` | 直传；`trait_key` 由 dim 解析 |
| `num_units` / `style` | 同名 | 直传 |
| — | `tier_current` / `tier_total` | **从 raw 补**（CSV 丢失） |
| — | `is_active` / `is_unique_trait` | 派生 |

### 7.2 派生字段公式

| 字段 | 公式 |
|---|---|
| `patch_id` | `list_max({p : effective_at(p) <= game_datetime})` |
| `elim_ratio` | `time_eliminated / game_length_sec` |
| `has_board` | `units_n > 0` |
| `gold_outlier` | `gold_left > 200` |
| `is_active` | `tier_current > 0` |
| `is_unique_trait` | `trait_id_raw LIKE '%_UniqueTrait'` |
| `item_n` | 该单位 `fact_item_slot` 行数 |
| `traits_n` / `augments_n` | 子表行数 |
| `unit_key` / `item_key` / `trait_key` | dim 表 `api_name/name_en` 精确匹配，**不做模糊/别名猜测** |

### 7.3 现在拿不到 / 只能从 raw 拿

- **在 12-17 基线上只能从 raw 拿**：`unit_seq`、`raw_seq`、`rarity`、`tier_current`、`tier_total`、`time_eliminated`、`win`、`players_eliminated`、`gameCreation`、`platform`。12-20 快照已补 `unit_seq`/`time_eliminated`/`item_n`/`item_slot`，但仍缺 **`win`、`rarity`、`tier_current`、`tier_total`、`gameCreation`、`platform`、`raw_seq`** 七项，v2 装载仍以 raw 为准。
- **raw 也没有**：强化、单位血量/伤害/击杀、站位、合成顺序、逐回合经济、对位、段位。
- **raw 有但明确不入模**：`companion`（装饰）、`riotIdGameName/Tagline`（隐私）、`missions.PlayerScore2`（语义未公开）、`unit.name`（实测空串）、`endOfGameResult`（全部 GameComplete，无信息量）。

### 7.4 迁移步骤（不执行，只列）

| 步 | 动作 | 产物 | 退出条件 |
|---|---|---|---|
| S0 | 冻结基线：记录当前 `result_hash=f31a57ac…`、`dataset_hash=d44377fb71bb2a61`、30 文件清单 | 只读快照 | 有哈希台账 |
| S1 | 建 `dim_patch`（补 `effective_at`）、`dim_capture_batch` | 2 张支撑表 | 19.1/19.2 各 1 行；批次覆盖全部 raw |
| S2 | **从 `raw/matches.json` 重解析**（不从 CSV 转） | 6 张事实表 | §10 全部校验通过 |
| S3 | 建 `key_quarantine`，灌入 2 个单位 + 1 个装备占位 | quarantine | 行数 3 类、状态 open |
| S4 | 建 `v1_compat` 视图 | 4 个只读视图 | 旧代码零改动可跑通 |
| S5 | 双跑：旧 CSV 与 v2 视图各出一次 `metrics.json` | 两份哈希 | 逐键比对，差异 0 或差异全部可解释（items 口径见 §8.3） |
| S6 | 观测一个采集周期 | — | 无新增未解析实体、无 PK 冲突 |
| S7 | 切换主口径；旧快照只读归档 | — | 文档同步 M1–M10 已关闭 |

**为什么 S2 必须从 raw 而不是 CSV**：CSV 缺 10 个字段（§7.3），且 `items` 串已丢槽位与原始顺序；从 CSV 转 v2 只能得到"半个 v2"，还要再造一次错误映射。

### 7.5 增量与幂等

- **装载单元**：一次采集批次（`capture_batch_id`）；同批次重跑必须产生**完全相同**的行集合。
- **幂等键**：各事实表主键；写入用"分区重建 + 比对"而不是 `UPDATE`：DuckDB 2.0.1 强制外键且不允许更新被引用的父行，因此单局修正的顺序固定为 `delete fact_item_slot → fact_unit_slot/fact_trait_active/fact_augment → fact_participant → fact_match`，再整局重插。
- **内容不变**：`src_sha256` 相同 → 不写、不更新 `ingested_at`。
- **内容变化**：Riot match-v1 赛后不可变；若哈希变化，视为源修订 → 覆盖 + 在 `dim_capture_batch.note` 记录旧哈希，**不静默改**。
- **重复来源**：同 `match_id` 同时有 `riot_match_v1` 与 `dakgg_external` 时，保留官方行，外部行只登记（与 `store.py` 的去重一致）。
- **迟到数据**：按 `game_datetime` 回填历史分区；分区按 `patch_id`，不按抓取时间，所以回填不会新建分区。
- **删除**：源撤回（Riot 返回 404）不物理删行，标 `quality_flags='source_withdrawn'`。

### 7.6 回滚

v2 全程新增、不改旧表，回滚 = 停用 `v2_tft` schema + 恢复读旧快照；`v1_compat` 视图随之失效，不影响 `store/snapshots/`。

---

## 8. 与数学模型 v2 的接口

### 8.1 层级

```
fact_match ─1:N─> fact_participant ─1:N─> fact_unit_slot ─1:N─> fact_item_slot
                        └─1:N─> fact_trait_active
                        └─1:N─> fact_augment（空）
                                   │
                   聚合（每 player-match 1 行）
                                   ▼
                          feat_board_v2（宽表，仅供模型）
```

- **主口径单位 = `player-match`（board 级）**，与 `PREREG.md` 的 H2b/H3b 一致：点估计、区间、样本门三者同单位，行级只作描述统计。
- 宽表只是**特征视图**，不作为统计口径表；统计口径必须回到事实表可复算。

### 8.2 `feat_board_v2` 字段

| 组 | 字段 | 定义 | 来源 |
|---|---|---|---|
| 键 | `game,platform,match_id,puuid` | 1 行 = 1 board | participant |
| 结果 | `placement` | 1–8 | participant |
| 结果 | `top4` | `placement<=4` | 派生（**不叫 win**） |
| 终局态 | `level,gold_left,last_round,time_eliminated,elim_ratio` | 终局快照 | participant |
| 板面 | `units_n,unit_distinct_n` | 份数 / 去重棋子数（实测 2,813 人两者不同） | unit |
| 板面 | `star_sum,star3_n` | 星级和 / 三星个数 | unit |
| 板面 | `cost_sum,cost_max,cost_unresolved_n` | 费用和 / 最高费 / 未解析单位数 | unit+dim |
| 板面 | `special_cost7_n` | 7 费特殊单位数（4 个） | unit+dim |
| 装备 | `item_slot_n` | **槽位计数** = `count(fact_item_slot)` | item |
| 装备 | `item_unit_n` | **单位计数** = `count(distinct unit_seq)` | item |
| 装备 | `item_extra_slot_n` | `item_slot_n - item_unit_n`（第 2/3 件） | 派生 |
| 装备 | `item_dupe_unit_n` | 同名装备重复的单位数（全语料 31,347） | item |
| 装备 | `full_item_n` | 三件套单位数（全语料 282,674） | unit |
| 羁绊 | `trait_rows,trait_active_n,trait_max_tier` | 全部 / 激活 / 最高档 | trait |
| 质量 | `has_board,quality_flags` | 69 人 false | participant |

> 上表是**核心视图**。`model_v2` 另外要的 7 个派生列（`star2_n`、`n_cost3/4/5`、`cost_star_sum`、`trait_max_style`、`trait_unique_n`）在消费端用同一条事实表 join 出来即可，不塞进核心视图，避免视图随模型膨胀；对照见 §8.7。

### 8.3 items 必须同时有两个计数（本规范硬条款）

| 计数 | 定义 | 12-17 全量 | 用途 |
|---|---|---|---|
| `item_slot_n`（槽位） | `count(*)` over `fact_item_slot` | **1,013,715** | 现有 `metrics.json` 的 n；"带了几件" |
| `item_unit_n`（单位） | `count(distinct (match,puuid,unit_seq))` | **398,133** | 板面上"带装备的单位数"；描述与分层用 |

- 两者差值 `615,582` 全部是"同一单位的第 2/3 件"，**不是异常**。
- 同名装备重复发生在 **31,347 个单位**上，所以 `item_slot_n` 与 `item_unit_n` 都不能替代"去重装备件数"；需要去重时必须用 `count(distinct item_key)`。
- 任何 item 指标必须声明 `denominator ∈ {slot, unit}`，写入结果表的 `metric_unit` 字段。审计口径：按槽位计会把 19.2 切片虚增 **20,396 槽（3.25%）**，单件最高 +18.97%（`DA_ProtectorsVow` −2,449），见 `match_semantics_audit.md` §5.1。
- `src/audit.py` 已经同时算了 `islot` 与 `iunit` 两套，v2 只是把它们变成稳定字段，不改算法。
- **D48（口径敏感性，必读）**：同一假设 H2 在两种装备口径下结论强度差 5.6 倍——槽位口径 Δ=**−0.1009** [−0.1188,−0.0823]，去重装备名口径仅 **−0.0180** [−0.0310,−0.0049]；**82% 的效应来自同名装备重复计槽**。因此 item 类指标必须同时报 slot 与 dedup 两套，且不得仅凭槽位版 Δ 宣称"三件套更强"。详见 §12.2。

### 8.4 聚合 SQL（已在本机对 10,443 局跑通）

```sql
CREATE OR REPLACE VIEW v2_tft.feat_board_v2 AS
WITH uagg AS (
  SELECT game, platform, match_id, puuid,
         count(*)                                   AS unit_rows,
         count(DISTINCT character_id_raw)            AS unit_distinct_n,
         sum(star)                                   AS star_sum,
         count(*) FILTER (WHERE star = 3)            AS star3_n,
         count(*) FILTER (WHERE item_n = 3)          AS full_item_n,
         sum(item_n)                                 AS item_slot_n,
         count(*) FILTER (WHERE unit_key IS NULL)    AS unit_unresolved_n,
         sum(cost)                                   AS cost_sum,
         max(cost)                                   AS cost_max,
         count(*) FILTER (WHERE cost IS NULL)        AS cost_unresolved_n,
         count(*) FILTER (WHERE cost = 7)            AS special_cost7_n
  FROM v2_tft.fact_unit_slot
  GROUP BY 1,2,3,4
),
iagg AS (
  SELECT game, platform, match_id, puuid,
         count(DISTINCT unit_seq)                    AS item_unit_n
  FROM v2_tft.fact_item_slot
  GROUP BY 1,2,3,4
),
iagg_dupe AS (
  SELECT u.game, u.platform, u.match_id, u.puuid,
         count(*) FILTER (
           WHERE u.item_n <> (SELECT count(DISTINCT i.item_id_raw)
                              FROM v2_tft.fact_item_slot i
                              WHERE i.game=u.game AND i.platform=u.platform
                                AND i.match_id=u.match_id AND i.puuid=u.puuid
                                AND i.unit_seq=u.unit_seq)) AS item_dupe_unit_n
  FROM v2_tft.fact_unit_slot u
  GROUP BY 1,2,3,4
),
tagg AS (
  SELECT game, platform, match_id, puuid,
         count(*) FILTER (WHERE NOT is_unique_trait)                     AS trait_rows,
         count(*) FILTER (WHERE is_active AND NOT is_unique_trait)      AS trait_active_n,
         max(CASE WHEN NOT is_unique_trait THEN tier_current END)       AS trait_max_tier
  FROM v2_tft.fact_trait_active
  GROUP BY 1,2,3,4
)
SELECT p.game, p.platform, p.match_id, p.puuid,
       p.placement,
       (p.placement <= 4)                    AS top4,
       p.level, p.gold_left, p.last_round,
       p.time_eliminated, p.elim_ratio,
       p.units_n,
       coalesce(u.unit_distinct_n, 0)        AS unit_distinct_n,
       coalesce(u.star_sum, 0)               AS star_sum,
       coalesce(u.star3_n, 0)                AS star3_n,
       coalesce(u.full_item_n, 0)            AS full_item_n,
       coalesce(u.item_slot_n, 0)            AS item_slot_n,
       coalesce(i.item_unit_n, 0)            AS item_unit_n,
       coalesce(u.item_slot_n, 0) - coalesce(i.item_unit_n, 0) AS item_extra_slot_n,
       coalesce(d.item_dupe_unit_n, 0)       AS item_dupe_unit_n,
       coalesce(u.unit_unresolved_n, 0)      AS unit_unresolved_n,
       coalesce(u.cost_sum, 0)               AS cost_sum,
       coalesce(u.cost_max, 0)               AS cost_max,
       coalesce(u.cost_unresolved_n, 0)      AS cost_unresolved_n,
       coalesce(u.special_cost7_n, 0)        AS special_cost7_n,
       coalesce(t.trait_rows, 0)             AS trait_rows,
       coalesce(t.trait_active_n, 0)         AS trait_active_n,
       coalesce(t.trait_max_tier, 0)         AS trait_max_tier,
       p.has_board, p.quality_flags
FROM v2_tft.fact_participant p
LEFT JOIN uagg      u ON u.game=p.game AND u.platform=p.platform AND u.match_id=p.match_id AND u.puuid=p.puuid
LEFT JOIN iagg      i ON i.game=p.game AND i.platform=p.platform AND i.match_id=p.match_id AND i.puuid=p.puuid
LEFT JOIN iagg_dupe d ON d.game=p.game AND d.platform=p.platform AND d.match_id=p.match_id AND d.puuid=p.puuid
LEFT JOIN tagg      t ON t.game=p.game AND t.platform=p.platform AND t.match_id=p.match_id AND t.puuid=p.puuid;
```

实测输出（10,443 局子集，D47 落地后）：83,544 行；`sum(item_slot_n)=1,013,715`；`sum(item_unit_n)=398,133`；`sum(item_dupe_unit_n)=31,347`；`sum(full_item_n)=282,674`；`sum(units_n)=700,945`；`sum(trait_rows)=750,811`；`sum(trait_active_n)=512,613`；`sum(cost_sum)=2,309,135`；`sum(cost_unresolved_n)=0`；`sum(special_cost7_n)=14,607`；`max(cost_max)=7`；`units_n=0` 的 69 行全部保留；`cost_source` 分布 = `dim_exact 679,552 + alias 21,393 + rarity 0 + none 0`。

对照：D47 之前（cost 不补）`sum(cost_sum)=2,243,333`、`cost_unresolved_n=21,393`，即 21,393 行 alias 单位贡献 **65,802** 费用。两版行数完全相同，差异只在 `cost` 与来源标记。

注：`cost_sum`/`cost_max` 只在有费用来源时非空，因此**必须同时给 `cost_unresolved_n`**；`special_cost7_n` 对应 4 个 7 费特殊单位（`smeech/rakan/sona/baronnashor`），PREREG 要求它们在语义核实前按特殊档单列。

### 8.5 泄漏与可用性边界（写死）

1. `feat_board_v2` 的**全部字段都是终局态**（终局等级、金币、棋盘、羁绊、淘汰时点）。它是**横截面关联**特征，不是赛前预测特征；任何"预测名次"的表述都是错的。
2. `time_eliminated`、`last_round` 与 `placement` 近同义（前者均值 2,217.7→1,533.4s 严格单调；后者在现有模型里一进特征就把 MAE 从 0.9855 压到 0.6433），**不得作解释变量或模型特征**，只作描述与分层。
3. `total_damage_to_players` / `players_eliminated` 恒 0，**不得入模**。
4. `win_top4` 是 `placement` 的确定性函数，**不得与 `placement` 同时作为因变量**；top4 只作同号佐证（与团队主指标规范一致）。
5. 统计门：单 patch n≥5,600 且 ≥2 个完整 patch；19.2 只有 1 个完整 patch → 证据等级上限 `exploratory_only`；发布级上限观察。
6. H2/H3 的 `verdict` 已置 `unit_invalid`（D41/D42）。v2 不复活旧的行级口径；复测只能走 H2b/H3b（`player-match`，每臂每玩家-局最多计 1 次）。
7. **D52 / LK-01 关闭（2027-01-01）**：`last_round` / `time_eliminated` / `elim_ratio` 及同义字段只允许出现在描述层与 post-hoc 诊断（`state/model_v2*/leak_probe_posthoc.json`，显式标 `posthoc_diagnostic_only` / `predictive_use=prohibited`）；`src/leak_guard.py` 在 predictive/exposure 产物上 fail-closed（错误码 `LK01_LEAK_FIELD_FORBIDDEN`），接入 `run_all.sh` 与 `release_check.py`。

### 8.6 一致性对拍

- `feat_board_v2` 的 `units_n` 必须等于 `fact_unit_slot` 行数（分组），`item_slot_n` 必须等于 `fact_item_slot` 行数；不等即装载错误。
- `v1_compat.units` 展开回串后与旧 `units.csv` 逐行相等（含 302,812 个空串），这是 S5 双跑的硬门。
- `metrics.json` 复算：用 `v1_compat` 跑 `eval.py` 应得同一 `result_hash`；改用 slot/unit 新口径时必须**换新哈希**并重设 G7 基线。

### 8.7 与现有 `src/model_v2.py` 的字段对照（截至 2026-12-20 16:49）

该实现直接读 `dt=2026-12-17` 的 4 张 CSV，特征名与本规范不同。切换时按下表一一对应，**不需要改模型结构，只需换数据源并补两列**。该文件与本稿同日并行生成，字段名可能再变，切换前需复核一遍。

| model_v2 现用 | 现定义 | v2 对应 | 必须注意 |
|---|---|---|---|
| `units_n` | 人口 | `feat_board_v2.units_n` | 同名同义 |
| `level` / `gold_left` | 终局等级 / 剩余金币 | 同名 | 同名同义 |
| `total_cost` / `max_cost` / `mean_cost` | `name_en` 精确命中，未命中走 alias 补全 | `cost_sum` / `cost_max` / `cost_sum/units_n` | alias 覆盖 21,393 行、unresolved=0（值 4/2 与 rarity 一致）；但现行**无 `cost_source`**，v2 按 D47 逐行标来源 |
| `n5` / `n4` / `n3` | 按 cost 计数 | `n_cost5` / `n_cost4` / `n_cost3`（建议新增） | cost=7 的 4 个特殊单位不属 5 费，需单列 `special_cost7_n` |
| `n_3star` / `n_2star` / `star_sum` | `tier>=3` / `tier==2` / Σtier | `star3_n` / `star2_n` / `star_sum` | 4 星 139 行需保留，`tier>=3` 把 4 星并入三星 |
| `cost_star` | Σ cost×tier | `cost_star_sum`（建议新增） | 未解析单位的 cost 为 NULL，会静默变 0 |
| `item_slots` | 竖线分隔的槽位计数 | `item_slot_n` | **口径一致**（同名装备重复计槽） |
| `items_per_unit` | 槽位 / 单位数 | `item_slot_n / units_n` | 69 人 `units_n=0` → 除零，必须置 NULL 并标 |
| `n_units_3items` / `n_units_0items` | 满装 / 裸装单位数 | `full_item_n` / `units_n - item_unit_n` | 后者是"无装单位"，不是"零槽位的人" |
| `n_active_traits` | `style>=1`，**含唯一羁绊** | `trait_active_n`（**排除** unique） | 口径不同：v2 默认排除 `_UniqueTrait`（每人约 1.9 条），切源会整体下降 |
| `max_trait_style` | max style（5 并入 4） | 需新增 `trait_max_style` | v2 的 `trait_max_tier` 是 `tier_current`（0–7），**两者不可互换** |
| `n_traits_ge3` / `n_traits_style4` | style≥3 / style==4 | 需新增同名列 | 依赖 `style`，与 `tier_current` 无关 |
| `trait_units_sum` | Σ`num_units` where active（含 unique） | `trait_units_sum`（建议排除 unique） | 含 unique 时每人固定 +≈1.9，等于常数偏移 |
| `max_trait_units` | max `num_units` where active | 同名 | 同上 |
| `n_unique_traits` | 含 UniqueTrait 且 active | `trait_unique_n`（建议新增） | 与 `trait_active_n` 互补 |

两条由此暴露的口径风险（本次实测，非推测）：

- **费用来源不可审计**（不是数值算错）：alias 补全的 21,393 行值正确（4/2 与 raw `rarity`、ddragon 三源一致），但现行实现不记录 `cost_source`；alias 表一改、或出现新 id，就无法判断某行费用是 dim 实测还是补的。D47 要求逐行标记，`cost_unresolved_n` 只在 `cost_source='none'` 时计数（本次装载为 0）。
- **`rarity` 只能推 0–3 档**：实测 `rarity 4` 同时覆盖 5 费与 4 个 7 费特殊单位，所以 D47 的 `rarity` 推断只允许 rarity 0–3（→1/2/3/4 费），rarity=4 必须走 `dim_exact`/`alias`，否则落 `none`。
- **`last_round` 是泄漏变量**：现有实现的对照 `D1_leak_lastround` MAE **0.6433**，明显优于不含它的 `M1_gbdt` **0.9855**，这正说明 `last_round` 与名次近乎同义。v2 把它留在 `fact_participant` 只作描述，**不得进模型特征**（与 `time_eliminated` 同一条规则）。

---

## 9. 数据契约与版本管理

### 9.1 `schema_version` 语义

| 变更 | 是否升版本 | 规则 |
|---|---|---|
| 加可空列 / 加新表 | 否（小版本，+0.1） | 旧查询不受影响 |
| 改列名 / 改语义 / 改主键 | **是**（+1.0） | 必须并存新表或新视图，旧表冻结 |
| 删列 | **是** | 先标 deprecated 一版，再删 |
| 改 `unit_seq`/`item_slot` 生成规则 | **是** | 会改 `result_hash`，需重设基线 |

### 9.2 契约条款

- **C1** 事实表只增不改；`store/snapshots/` 永久只读。
- **C2** 名称/别名不进主键；实体一律 `game:etype:sid`。
- **C3** `win` 只以 `win_top4` 出现；`is_first` 由 `placement` 派生。
- **C4** `items` 不得以空串表示"无装备"。
- **C5** 恒 0 字段必须带 `*_unpopulated`，且默认被聚合排除。
- **C6** 未解析实体进 quarantine，禁止自动合并。
- **C7** 每行必须可追到 `capture_batch_id` + `src_sha256`。
- **C8** patch 一律标推断来源，不得写成实测。
- **C9** 国服聚合榜、JJC 数据不得与 TFT 逐局 union。
- **C10** 统计口径必须能回到事实表用 SQL 复算，宽表不算口径。

### 9.3 别名与未解析

- 别名表 `dim_alias` 只增不改，`status=active` 才参与解析；`candidate` 永不参与。
- 新增别名必须附证据（官方 api name 或 xwalk），并过 `alias_check.py`。
- `DA_19_Ahri` / `DA_Seraphine19_Indie` 在拿到费用档证据前，保持 `open`。

---

## 10. 验收清单（可直接跑）

```sql
-- 1) 行数与粒度
SELECT (SELECT count(*) FROM v2_tft.fact_match)               AS matches,      -- 10,443
       (SELECT count(*) FROM v2_tft.fact_participant)         AS participants, -- 83,544
       (SELECT count(*) FROM v2_tft.fact_unit_slot)           AS units,        -- 700,945
       (SELECT count(*) FROM v2_tft.fact_item_slot)           AS item_slots,   -- 1,013,715
       (SELECT count(*) FROM v2_tft.fact_trait_active)        AS traits,       -- 849,716
       (SELECT count(*) FROM v2_tft.fact_augment)             AS augments;     -- 0
```

```sql
-- 2) 名次闭合 + 每局 8 人 + 唯一名次
SELECT count(*) FROM (
  SELECT match_id FROM v2_tft.fact_participant
  GROUP BY match_id HAVING count(*) <> 8 OR count(DISTINCT placement) <> 8
);                                                              -- 0
```

```sql
-- 3) 三处语义硬约束
SELECT count(*) FROM v2_tft.fact_participant p
JOIN v2_tft.fact_match m USING (game, platform, match_id)
WHERE p.win_top4 <> (p.placement <= 4)                    -- 0
   OR p.time_eliminated > m.game_length_sec + 0.5;        -- 0（容差 0.5s 防浮点）
```

```sql
-- 4) 槽位完整性：item_n 与实际装备行数一致
SELECT count(*) FROM v2_tft.fact_unit_slot u
WHERE u.item_n <> (SELECT count(*) FROM v2_tft.fact_item_slot i
                   WHERE i.game=u.game AND i.platform=u.platform
                     AND i.match_id=u.match_id AND i.puuid=u.puuid
                     AND i.unit_seq=u.unit_seq);                 -- 0
```

```sql
-- 5) 无单位参与者必须保留
SELECT count(*) FROM v2_tft.fact_participant p
ANTI JOIN v2_tft.fact_unit_slot u USING (game, platform, match_id, puuid);
                                                                 -- 69（全部 units_n=0）
```

```sql
-- 6) 溯源完整（D47）：alias 行必须指回别名表；none 行必须有 quarantine
SELECT count(*) FROM v2_tft.fact_unit_slot u
WHERE (u.cost_source = 'alias'
       AND (u.cost_ref IS NULL OR u.cost_ref NOT LIKE 'dim_tft_lineup_unit_alias:%'))
   OR (u.cost_source = 'none' AND NOT EXISTS (
        SELECT 1 FROM v2_tft.key_quarantine q
        WHERE q.game=u.game AND q.etype='unit' AND q.raw_id=u.character_id_raw));  -- 0
```

```sql
-- 7) 唯一化效果（旧键 vs 新键）
-- 旧键必须用"展开后的装备串"对比 v1 视图；用 item_n 代替串会高估撞键（实测 1,152 组，假阳性）
SELECT (SELECT count(*) FROM (SELECT match_id,puuid,character_id,tier,items
        FROM v1_compat.units GROUP BY ALL HAVING count(*)>1))   AS old_key_dup_groups,
       (SELECT count(*) FROM (SELECT match_id,puuid,unit_seq
        FROM v2_tft.fact_unit_slot GROUP BY ALL HAVING count(*)>1)) AS new_key_dup;  -- 861 | 0
```

验收通过线（8 项，2026-12-20 D47 落地后在内存库全量重跑）：1) 行数 = `10443 / 83544 / 700945 / 1013715 / 849716 / 0`；2) 名次闭合 = 0；3) 语义约束 = 0；4) 槽位完整 = 0；5) 无单位参与者 = 69（全部 `units_n=0`）；6) 溯源 = 0；7) 唯一化 = `861 | 0`；8) `v1_compat.units` 与旧 `units.csv` 多重集差异 = 0。**本次 8/8 全过**；`eval.py` 双跑哈希一致另由 S5 负责。

---

## 11. 未决项（需团队裁决，本文不代替决定）

| # | 议题 | 选项 | 建议 |
|---|---|---|---|
| Q1 | 事实表物理命名 | A. `v2_tft.fact_match`（本文）／B. 文件名 `fact_tft_match` | A：用 schema 隔离，避免与 `dim_v2` 里 JJC 文件混名 |
| Q2 | 是否保留 `fact_trait_active` 的未激活行 | A. 全留 + 标志位（本文）／B. 只留 `is_active` | A：不丢数据，口径由视图选择 |
| Q3 | 旧 CSV 是否继续每日生成 | A. 冻结为只读归档／B. v2 之后仍写 | B 短期（双跑期），S7 后冻结 |
| Q4 | `item` 主口径 | slot / unit | unit（H2b 已按 player-match 预注册），slot 仅作描述 |
| Q5 | `DA_19_Ahri` 等 2 个 id | 别名词条 / 新实体 / 保持 quarantine | 先保持 quarantine，拿到费用档证据再定 |
| Q6 | `fact_augment` 槽位上限 | 1–6 预留 | 等源填充后按实测改约束，现在不猜 |
| Q7 | 19.1 是否补 `captured_at` | 回填（ledger/mtime）／留空 | 回填并标 `captured_at_backfilled`，不做静默默认 |
| Q8 | 缺的两份输入文档 | `math_model_enhancement_plan.md`、`papers_data_survey.md` | 请确认是否另有存放位置；本文未引用其内容 |
| Q9 | 与 `src/model_v2.py` 的字段对齐 | A. 消费端加 7 个派生列（本文）／B. 全部塞进核心视图 | A；并请模型侧确认 `n_active_traits` 是否改为排除 unique（现含 unique，与 `eval.py` 口径不一致） |

---

## 12. 决策记录

### 12.1 D47（2026-12-20）费用缺失可按 alias 补，但必须带溯源

| 项 | 内容 |
|---|---|
| 背景 | `dim_tft_unit` 无精确键的 2 个 unit id 共 21,393 行（12-17 口径 3.05%；12-20 口径 23,365 行 ≈ 3.035%，见 `model_v2_fieldmap.md` §3） |
| 决策 | **允许**按 `dim_tft_lineup_unit_alias` 补 `cost`；alias 也无记录时**允许**按 raw `rarity` 推断 |
| 强制 | 每行必须写 `cost_source` 与 `cost_ref`；`cost_source='none'` 时 `cost` 必须为 NULL（DDL CHECK 强制） |
| 值域 | `dim_exact`（`dim_tft_unit.name_en` 精确命中）/ `alias`（别名表）/ `rarity`（`rarity→cost` 实测映射）/ `none` |
| 禁止 | 无标记填满（`fillna(0)`、`sum()` 静默跳过）、按名称模糊匹配、把未解析写成 0 或 -1 |
| 计数 | `cost_unresolved_n = count(cost_source='none')`；任何费用聚合必须同列报出 |
| 现状 | 两个 id 的 alias 费用（4/2）、raw `rarity`（3/1）、ddragon 三源一致 → D47 落地后 unresolved 应为 0，但 `cost_source` 全为 `alias`，可逐行审计 |
| 与 M8 的关系 | `key_quarantine` 记录**保留**（dim 无精确键是契约缺口），`reason` 改为 `key_unresolved`，不再以"费用会被污染"为由 |

### 12.2 D48（2026-12-20）H2 槽位口径敏感性，不改变判定

| 项 | 内容 |
|---|---|
| 事实 | 槽位口径 Δ=**−0.1009** [−0.1188,−0.0823]（n_a/n_b=59,555/29,889）；去重装备名口径 Δ=**−0.0180** [−0.0310,−0.0049]（59,236/39,188） |
| 机制 | 202,865 个单位有 ≥3 槽，其中 **21,489 个去重后不足 3 件**；`slot=2` 的 36,173 个单位里 914 个去重后只有 1 件；B 臂 +31% |
| 结论 | **82% 的效应量来自同名装备重复计槽**，不是"三件套更强" |
| 判定 | H2 维持 `unit_invalid`（D41）；该发现**加强**而非推翻原判定 |
| 对 v2 的要求 | `fact_item_slot` 必须能同时产出两套计数：`item_slot_n`（槽位）与 `count(distinct item_key)`（去重名）；报告强制披露两套 |
| 来源 | `docs/model_v2_fieldmap.md` §4、C3、V3 |

---

## 附录 A：与现有规范/文档的关系

| 文档 | 关系 |
|---|---|
| `DATA_DICT.md` | 本文是其 §2 的替代草案；建议同步补 `win` 语义、`unit_seq`/`item_slot`、缺失列说明 |
| `state/match_semantics_audit.md` | 语义结论全部沿用；仅其 §2 `DESCRIBE` 中的 `dt` 列与实际文件不符（M9） |
| `docs/data_model_enhancement_plan.md` | 表 9–13 已被本文吸收并改名（`fact_tft_*` → `v2_tft.fact_*`）；本文补充时间轴、缺失值、契约、模型接口 |
| `docs/naming_standard.md` | 主键/别名规则完全沿用 |
| `experiments/PREREG.md` | 模型接口以 `player-match` 为单位对齐 H2b/H3b |
| `docs/item_model.md` | items 双计数供其"单件分/组合分"使用；不改其公式 |
| `src/model_v2.py` + `state/model_v2/tables.md` | 现有数学模型 v2 实现（直读 4 张 CSV）；§8.7 给字段对照与 6 处口径差异，切换只换数据源 |

## 附录 B：复现命令（只读）

```bash
cd /path/to/tft_harness

# 表头与行数（4 张 CSV，三份快照）
python3 - <<'PY'
import csv,glob,os
for s in sorted(glob.glob('store/snapshots/dt=*')):
    for f in ('matches','participants','units','traits'):
        p=os.path.join(s,f+'.csv'); r=csv.reader(open(p)); h=next(r)
        print(s,f,sum(1 for _ in r),h)
PY

# 旧键/新键撞键、槽位数、win 语义（DuckDB 2.0.1）
python3 - <<'PY'
import duckdb; c=duckdb.connect(); S='store/snapshots/dt=2026-12-17'
q=lambda s:c.execute(s).fetchall()
print('old-key dup', q(f"""select count(*) from (select match_id,puuid,character_id,tier,items,count(*) n
  from read_csv_auto('{S}/units.csv') group by all having n>1)"""))
print('slots', q(f"select sum(len(string_split(items,'|'))) from read_csv_auto('{S}/units.csv') where items is not null and items<>''"))
PY
```

DDL 语法校验（不建库、不落盘）：

```bash
python3 - <<'PY'
import duckdb
c=duckdb.connect(':memory:')
c.execute(open('store/dim_v2/ddl_v2.sql').read())
print(c.execute("select table_name from information_schema.tables where table_schema='v2_tft'").fetchall())
PY
```

## 修订记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-12-20 | v2.0-draft | 首版：6 张事实表 + 2 张支撑表 + quarantine + 兼容视图；M1–M10 必须修清单；items 双计数接口；CSV→v2 映射与 S0–S7 迁移；未执行任何建库 |
| 2026-12-20 | v2.0-draft.2 | 按 `model_v2_fieldmap.md` 复核：①更正 §6.4 两个 id 的 rarity（Ahri=3/4 费、Seraphine=1/2 费）并把 M8 理由改为"键解析"；②M9 降级为 DuckDB hive 虚拟列（`hive_partitioning=false`）；③新增 D47（`cost_source`/`cost_ref`，alias 可补费用但必须溯源）与 D48（H2 槽位 −0.1009 vs 去重名 −0.0180，82% 效应来自重复计槽）；④M11 改写为"补全无溯源"；⑤DDL 加 2 列，内存库全量重跑 **8/8 验收通过** |
| 2027-01-01 | v2.1-board | **board 表落生产**：新增 §4.8 `fact_board`（DDL `ddl_v2_board.sql`、构建 `src/build_v2_board.py`、视图 3 个、parquet `store/v2/fact_board`），分母锁 9,286×8=74,288 与切片 `528c5ab6…` 同源；泄漏字段（`last_round`/`time_eliminated`/`elim_ratio`）禁入生产表并受 leak_guard 约束；新增测试 `tests/test_v2_board.py`（14 项）；audit 增 board 分母/主键/对账校验；`DATA_DICT.md` §2.2 同步。**未改**判据阈值、未改已发布指标 |
