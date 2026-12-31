# 数据模型 v2 字段对照与 board 级复算（只读复核）

- 日期：2026-12-20｜范围：TFT 19.2（`tft:19.2`）｜性质：**只读复核**
- 输入：`store/snapshots/dt=2026-12-20/{matches,participants,units,items,traits}.csv`、`store/dim_v2/ddl_v2.sql`、`docs/data_model_v2.md`、`raw/matches.json`（补 `win`/`rarity`/`tier_current`/`tier_total`）、`store/dim_v2/dim_tft_{unit,item,trait}.csv`、`eval/slice.json`（7,489 局主口径切片，只读）
- 边界：**未改** `store/`、`eval/`、`reports/`、`src/`、`ddl_v2.sql`；未跑 `manifest`/`audit`/`release_check`/`run_all.sh`；**不改任何判级**。本次唯一新增文件即本文件
- 引擎：DuckDB 2.0.1、Python 3.13；内存库 `:memory:`（未落盘、未生成 Parquet）
- 复现脚本：按本文 §7 的 SQL 片段可逐项重跑；脚本本身为临时文件，未进仓库

---

## 0. 结论先行

| # | 结论 | 关键数字（本次实测） |
|---|---|---|
| C1 | **ddl_v2 在 `:memory:` 全量装载成功**：13 个对象（9 表 + 4 视图），6 张事实表行数与 5 张 CSV 逐项相等，8 项验收全部通过 | 局 11,464 / 人 91,712 / 单位 769,765 / 槽 1,113,995 / 羁绊 933,783 / 强化 0 |
| C2 | **v2 仍必须从 raw 重解析**：CSV 已补 `unit_seq`/`item_n`/`items.csv`/`time_eliminated`，但 `win`、`rarity`、`tier_current`、`tier_total`、`gameCreation`、`platform` 六项仍只在 raw 里 | `win_top4` 与 `placement<=4` 违例 0；`tier_current` 无 raw 则整列不可得 |
| C3 | **H2 在 v2 槽位口径下逐位复现 −0.1009**，但**换成"去重装备名"口径立刻跌到 −0.0180**（效应 82% 来自同名装备的重复计槽）；`unit_invalid` 结论**仍成立且理由加强** | −0.1009 [−0.1188,−0.0823] → −0.0180 [−0.0310,−0.0049] |
| C4 | **H3 三路费用源（ddragon/alias/rarity）完全一致 −0.9243**；改用 v2 严格 dim（3.05% 为 NULL）后 −0.9229，仅 47 个 board 换臂；`unit_invalid` **仍成立**（死因是暴露定义与等级构成，不是单位口径） | −0.9243 → −0.9229；H3b 定义下 −1.3419，但等级 8 层内 **+0.8554 反转** |
| C5 | **未达档羁绊占非 unique 羁绊行的 31.72%（全量）/ 32.08%（19.2 切片）**（占全部羁绊行 28.03% / 28.29%）；把它计入 traits 榜单分母，加权平均名次从 4.3740 抬到 4.4509，**Δavg 差 +0.0769** | H1（KDA 6 vs 4）两口径差 **0.0000**，因两臂都恒达档 |
| C6 | **3.05% 未解析单位的费用缺失是"系统性低估"而非随机缺失**：25.09% 的 board 受影响，费用质量缺 2.845%，`total_cost` −2.84%、`cost_star` −3.41%、`n4` −0.139；但 M1 的 MAE 只从 0.9846 变 0.9858（+0.0012） | 23,365 行 / 22,991 board；MAE +0.12% |
| C7 | **现有实现已经用 alias 补全这 3.05%，且补的值与 rarity 推断一致**；"未解析"是**键解析问题**，不是费用值问题。`docs/data_model_v2.md` §6.4 把两个 id 的 `rarity` 写反了 | 实测 `DA_19_Ahri` rarity=3→4 费，`DA_Seraphine19_Indie` rarity=1→2 费 |
| C8 | **M9"快照有 dt 列"是读库假象**：`read_csv_auto` 默认 `hive_partitioning` 会从 `dt=2026-12-20` 目录名生成虚拟 `dt` 列，文件本身没有 | 加 `hive_partitioning=false` 后 8 列，与表头一致 |

---

## 1. 装载结果（ddl_v2 全量，`:memory:`）

### 1.1 对象与行数

DDL 原样执行，创建 **13 个对象**：`v2_tft` 下 9 张表（`dim_patch`、`dim_capture_batch`、`fact_match`、`fact_participant`、`fact_unit_slot`、`fact_item_slot`、`fact_trait_active`、`fact_augment`、`key_quarantine`）+ `v1_compat` 下 4 个视图。

| 表 | 行数 | 与 v1 CSV 的关系 |
|---|---:|---|
| `dim_patch` | 2 | 无 v1 对应（来自 `config.json#patch_calendar_ts`） |
| `dim_capture_batch` | 1 | 无 v1 对应（批次哈希 + 目录 mtime） |
| `fact_match` | 11,464 | = `matches.csv` 行数 |
| `fact_participant` | 91,712 | = `participants.csv` 行数（= 8×11,464） |
| `fact_unit_slot` | 769,765 | = `units.csv` 行数 = `sum(units_n)` |
| `fact_item_slot` | 1,113,995 | = `items.csv` 行数 = `sum(item_n)` |
| `fact_trait_active` | 933,783 | = `traits.csv` 行数 = `sum(traits_n)` |
| `fact_augment` | 0 | 源无该数组（D33，**无合规数据源**：match-v1 不返回、`tft_augment_rank` 101 受限、Wiki 无 Set19 清单），建表留位 |
| `key_quarantine` | 3 | 2 个单位 + 1 个装备占位 |

装载耗时 38 s（DDL 0.1 s / match 6.3 s / participant 11.6 s / unit 20.8 s / item 24.7 s / trait 35.2 s / quarantine 37.7 s），全程未触发 6 GB 内存上限（未单独测峰值）。**DuckDB 2.0.1 强制外键**：按 `dim → match → participant → unit → item/trait` 顺序插入，1.1 M 子行外键校验均在秒级完成，无需 `PRAGMA disable`；`traits_n`/`augments_n` 在插入时算好（未用事后 UPDATE），与 DDL 注释一致。

### 1.2 验收（按 `data_model_v2.md` §10 清单，改 12-20 全量基线）

| 项 | 结果 |
|---|---|
| ① 行数与粒度 | 11,464 / 91,712 / 769,765 / 1,113,995 / 933,783 / 0，逐项等于 CSV |
| ② 名次闭合（每局 8 人、8 个不同名次） | 违例 **0** |
| ③ 语义硬约束（`win_top4=(placement<=4)`；`time_eliminated ≤ game_length+0.5`） | 违例 **0**；`time_eliminated` 空值 0、范围 600.97–2,720.69 s |
| ④ `item_n` = 实际装备行数 | 违例 **0**（1,113,995 双向相等） |
| ⑤ 无单位参与者保留 | **79** 行，全部 `units_n=0`、`has_board=false`（与 `validation.json` C11 一致） |
| ⑥ 未解析实体必须在 quarantine | 单位 0 漏、装备 0 漏 |
| ⑦ 旧键 vs 新键 | 旧键 `(match,puuid,character_id,tier,items)` 撞 **939 组 / 1,878 行 / 900 人**；新键 `(…,unit_seq)` 撞 **0** |
| ⑧ `v1_compat.units` 回串对拍 | 直接对拍差 **332,292 行**；`coalesce(items,'')` 后差 **0**（差异全是 M5 空串↔NULL，见 §2.3） |
| ⑨ 强化 | `fact_augment` 0 行，`sum(augments_n)=0` |

> ⑦ 的"旧键撞 939 组"**不是 v2 的功劳**——12-20 快照已带 `unit_seq`（P0-3 热修），旧键只是用 `character_id+tier+items` 模拟；真正由 12-17 升到 12-20 的变化见 §2.4。

### 1.3 DDL 实测注意（可写进契约）

1. **`VARCHAR(n)` 不强制**（与文档一致）：`platform` 写 `'kr'`、`patch_id` 写 `'tft:19.2'` 均照收，长度只作文档契约。
2. **`CHECK (game_datetime >= patch_effective_at)` 可用**：最早一局 2026-12-07 04:39 CST ≥ 19.1 生效时刻；12-20 全量 patch 分布 19.1 **3,975** / 19.2 **7,489**。
3. **`TIMESTAMPTZ` 落盘为 UTC、按会话时区显示**；跨库比对 `game_datetime` 必须显式 `AT TIME ZONE 'Asia/Shanghai'`。
4. **`src_sha256` 在"从 raw 重放"时才有原始字节**；本次只读装载用 `sha256(CAST(info AS VARCHAR))`（DuckDB 规范序列化）作单局占位，批次哈希用 5 张 CSV 的 `(文件,字节,sha256)` 串联。**结论：幂等键可用，但不能声称等于 Riot 原始字节**——真实回填需批次重放（§7.5 原文已要求）。
5. **`fact_augment` 的 `quality_flags NOT NULL` 恒 `'source_empty'`** 与"0 行"并存，读方需同时判"表空"和"标志位"，不能只看列。

---

## 2. 字段对照：v1 快照（`dt=2026-12-20`）↔ v2

### 2.1 逐表映射

#### `matches.csv`（7 列）→ `fact_match`（21 列）

| v1 列 | v2 字段 | 处理 / 实测 |
|---|---|---|
| `match_id` | `match_id` | 直传（去 `KR_` 前缀）；`platform` 需从 raw 补，本次 `'kr'` |
| `game_datetime`（epoch ms 字符串） | `game_datetime TIMESTAMPTZ` | ms→timestamptz；**展示时区 CST** |
| `game_version` | `game_version_raw` | 全部 `TFT Unreal Version ?.?.?.?`，**不可判 patch** |
| `tft_set` / `queue_id` / `game_length` | `tft_set` / `queue_id` / `game_length_sec` | 直传；`game_length`→`DECIMAL(8,2)` |
| `source` | `source_id` | 直传（12-16 快照无此列，见 §2.4） |
| — | `patch_id` / `patch_effective_at` / `patch_inference` | 派生：`game_datetime ≥ 2026-12-16 05:00 CST` → `tft:19.2` |
| — | `game_creation` / `tft_set_core_name` / `source_match_id` | **只能从 raw 补**（`gameCreation`、`TFTSet19`、`KR_<id>`） |
| — | `capture_batch_id` / `captured_at` | 批次级（本快照 1 个批次）；目录 mtime `2026-12-20 16:36 +08` |
| — | `src_sha256` / `ingested_at` / `schema_version` / `quality_flags` | 见 §1.3-4 |

#### `participants.csv`（10 列）→ `fact_participant`（21 列）

| v1 列 | v2 字段 | 处理 / 实测 |
|---|---|---|
| `match_id,puuid,placement,level,gold_left,last_round,units_n` | 同名 | 直传；`level` 4–11、`last_round` 10–44、`gold_left` 0–1,350 |
| `time_eliminated` | `time_eliminated` + `elim_ratio` | **12-20 快照已有此列**（12-17 没有）；空值 0 |
| `augments`（恒 NULL） | **删除**；`augments_n=0` | 91,712 行全 NULL；空串/空列不得作为"无强化"表示 |
| `traits`（`trait:num` 竖线串） | **删除**；`traits_n` 由子表计数 | 串内 token 总数 933,783 = `traits.csv` 行数（冗余且一致） |
| — | `win_top4` | **只能从 raw 补**（Riot 字段名 `win`，语义=前四）；违例 0 |
| — | `total_damage_to_players` / `players_eliminated` + 两个 `*_unpopulated` | raw 恒 0；v1 的 `total_damage` 列已在 12-20 移除 |
| — | `gold_outlier` / `has_board` / `quality_flags` | 派生；`gold_outlier` 仅 **1** 行（max 1,350）；`has_board=false` 79 行 |

#### `units.csv`（8 列）→ `fact_unit_slot`（14 列）+ `fact_item_slot`

| v1 列 | v2 字段 | 处理 / 实测 |
|---|---|---|
| `unit_seq`（12-20 新增） | `unit_seq` + `raw_seq` | 直传；**实测 `raw_seq ≡ unit_seq`**：与 raw 数组下标逐行对拍 769,765/769,765，0 不符 |
| `character_id` | `character_id_raw` + `unit_key` | 键由 dim `name_en` 精确匹配；**2 个 id 未解析**（§5） |
| `tier` | `star` | 改名（1–4；4 星 148 行） |
| `item_n`（12-20 新增） | `item_n` | 直传；0/1/2/3 = 332,292 / 71,706 / 55,012 / 310,755 |
| `items`（竖线串，空=332,292 行） | 展开为 `fact_item_slot` 行 | **必须拆表**；禁止空串哨兵（读入即 NULL） |
| `placement` | **删除** | 冗余；与 `participants.placement` 比对 **0 不符** |
| — | `rarity_raw` / `cost` / `is_shop` | **只能从 raw/dim 补**；cost 有 23,365 行 NULL（3.035%） |

#### `items.csv`（5 列，12-20 新增）→ `fact_item_slot`（10 列）

`item` → `item_id_raw`；`item_key` 由 dim `api_name` 精确匹配（`TFT_Emblem_CHANGEME` 2,688 槽未解析）；`is_component` = dim `type=1`（组件 31,172 槽）。`item_slot` 1–3 保 `itemNames` 顺序（**非合成顺序**），分布 437,473 / 365,767 / 310,755。

#### `traits.csv`（6 列）→ `fact_trait_active`（13 列）

| v1 列 | v2 字段 | 处理 / 实测 |
|---|---|---|
| `trait` | `trait_id_raw` + `trait_key` | dim 49 条全覆盖，**0 未解析** |
| `num_units` / `style` | 同名 | 直传；`style` 0–5（5 档 23 行） |
| `placement` | **删除** | 与 participants 比对 0 不符 |
| — | `tier_current` / `tier_total` | **只能从 raw 补**（0–7 / 1–7）；`style` 与 `tier_current` **非零段不等**：切片 611,578 行中 **113,158 行（18.50%）数值不同**，但 `style=0 ⟺ tier_current=0` 违例 **0** |
| — | `is_active` / `is_unique_trait` | 派生；未激活 **261,767** 行，unique **108,656** 行 |

### 2.2 已登记的 6 处口径差异（`docs/data_model_v2.md` §8.7，逐项实测）

> §8.7 表共 18 行；按"**会改数值**"筛出 6 处（其余为改名/新增列，不改数值）。以下均为 12-20 全量或 19.2 切片实测。

| # | 口径差异 | 现状（`model_v2.py`） | v2 口径 | 实测影响 |
|---|---|---|---|---|
| D1 | **费用覆盖** | `name_en ⋈ dim.cost` 后 alias 兜底 | 严格 dim → 未解析置 NULL | 严格覆盖 **746,400/769,765 = 96.965%**；缺的 23,365 行落在 **22,991 个 board（25.09%）**上，费用质量缺 **2.845%** |
| D2 | **5/4/3 费计数** | `n5/n4/n3` 按 cost | 同，但 7 费特殊档单列 | cost=7 共 **16,372 单位 / 14,096 board（15.38%）**，既不进 `n5` 也不进 `n4`；`max_cost=7` |
| D3 | **三星计数** | `tier>=3` | `star3_n` 是 `star=3`，4 星另计 | 4 星 **148 行 / 135 board** 被 `tier>=3` 并入三星，占 `tier>=3` 的 **0.14%**（148/103,585） |
| D4 | **装备计数** | `item_slots` = 槽位 | 同时给 `item_slot_n` 与 `item_unit_n` | 槽 **1,113,995** vs 带装单位 **437,473**；同名重复单位 **34,318**（多占 **36,146** 槽） |
| D5 | **激活羁绊计数** | `n_active_traits` 含 unique | `trait_active_n` **排除** unique | 每 board 平均：含 unique **7.3272** 条，排除后 **6.1189**（差 **1.2083**，+19.8%） |
| D6 | **最高羁绊档** | `max_trait_style`（0–5，5 并入 4） | `trait_max_tier` 是 `tier_current`（0–7） | 59,855 board 中 **27,995（46.77%）** 两值不等；均值 **2.8582 vs 2.4687** |

不改数值、仅需对齐的项：`units_n`/`level`/`gold_left` 同名同义；`item_slots` 与 `item_slot_n` **口径一致**；`n_units_0items` = `units_n − item_unit_n`（是"无装单位"不是"零槽的人"）；`items_per_unit` 在 79 个 `units_n=0` 的 board 上除零（须置 NULL）；`trait_units_sum` 含 unique 时每人固定 **+1.21** 的常数偏移。

### 2.3 空串与 NULL（M5 的量化复核）

- `units.items` 空串 **332,292 行（43.17%）**，DuckDB 读成 NULL；`items=''` 过滤命中 0。
- 因此 §10-⑧ 的"回串对拍差 0"**只在 `coalesce(items,'')` 后成立**：直对拍差 **332,292 行**，全部是空串↔NULL，不是数据错误。建议把该验收项写成"coalesce 后差 0"，否则复跑者会误判装载失败。
- 同理 `participants.augments` 91,712 行全 NULL；`participants.traits` 无空串（0 行）。

### 2.4 快照漂移（v1 自身三版对比）

| 快照 | `matches` | `participants` | `units` | `items.csv` | 说明 |
|---|---|---|---|---|---|
| 12-16 | 6 列（**无 `source`**） | 10 列（`total_damage`） | 6 列（无 `unit_seq`/`item_n`） | 无 | M10 |
| 12-17 | 7 列 | 10 列（`total_damage`） | 6 列 | 无 | `data_model_v2.md` 基线 |
| **12-20** | 7 列 | 10 列（`time_eliminated` 取代 `total_damage`） | **8 列**（+`unit_seq`/`item_n`） | **有**（5 列） | P0-3 热修后的现行 v1 |

> 结论：12-20 的 v1 已经是"半个 v2"（自带槽位键、`time_eliminated`、独立 items 表），但**仍缺 raw 侧 6 项**（§0-C2），所以 §7.4 S2"必须从 raw 重解析"的结论不变。

### 2.5 源里没有、v2 也不编造（沿用文档 §0.3，本次复核未发现新可得项）

逐局强化（`fact_augment` 0 行）、单位血量/伤害/击杀、站位坐标、装备合成顺序、逐回合经济/商店、真实对位、段位。`dt=2026-12-20` 的 `validation.json` 仍为 `C5_augments_present: warn(0)`、`status: warn`。

---

## 3. H2 / H3 的 board 级复算（只复算，不改判级）

### 3.1 方法与口径

- 数据：`eval/slice.json` 19.2 主口径 **7,489 局 / 59,858 board**（8×7,489=59,912，减 54 个无单位 board）。
- 单位：`player-match`（board），一人一局最多计 1 次/臂；点估计、区间、样本门同单位。
- 区间：按 `match_id` 簇自助 **B=2000、seed=20261216**（与 `hypotheses.py` 同法）。
- 只用 `units.csv` 的 `item_n`/`items.csv` 与 `dim/raw`，**没有用 `eval/metrics.json` 的结果值反推**，仅用于对拍。

### 3.2 H2（三件套 ≥3 件 vs 恰好 2 件）

| 口径 | nA / nB | avgA / avgB | Δavg | 95% CI |
|---|---|---|---|---|
| **v2 槽位口径**（`item_n`，= `count(fact_item_slot)`） | 59,555 / 29,889 | 4.4858 / 4.5866 | **−0.1009** | [−0.1188, −0.0823] |
| 去重装备名口径（`count(distinct item)`） | 59,236 / 39,188 | 4.4753 / 4.4933 | **−0.0180** | [−0.0310, −0.0049] |
| 同局配对（MH 权重，槽位口径） | 7,456 个双覆盖局 | — | −0.1056 | [−0.1246, −0.0865] |

- 槽位口径 **逐位复现** 发布值 −0.1009（`eval/hypotheses.json`）；配对值 −0.1056 与 `state/h2_audit.md` 的 6,468 局口径 −0.1034 同号同量级（切片由 6,468 增至 7,489）。
- **定义敏感性**：切片 202,865 个单位有 ≥3 槽，其中 **21,489 个去重后不足 3 件**；`slot=2` 的 36,173 个单位里 914 个去重后只有 1 件。换成"去重装备名"后，B 臂从 29,889 涨到 39,188（+31%），Δ 缩到 **−0.0180**——**82% 的效应量来自同名装备的重复计槽**。
- **positivity 未改善**：A 臂覆盖 **59,555/59,858 = 99.49%** 的 board，"只做两件"几乎是 A 臂的子集，行/板级 Δ 仍是权重对比而非两个总体之差。

**结论**：v2 的单位/槽位口径**不会**推翻 H2 的 `unit_invalid`；它把原结论从"单元不可识别"扩成"单元 + 暴露定义双不可识别"。**不改判级。**

### 3.3 H3（最高费=5 vs 最高费=4）

| 口径 | nA / nB | avgA / avgB | Δavg | 95% CI |
|---|---|---|---|---|
| 发布口径（ddragon `norm(name)⋈cost`） | 34,153 / 14,630 | 4.3974 / 5.3217 | **−0.9243** | [−0.9621, −0.8864] |
| v2 alias 填充（`dim_tft_lineup_unit_alias`） | 同上 | 同上 | **−0.9243** | 同上 |
| v2 rarity 填充（rarity→cost） | 同上 | 同上 | **−0.9243** | 同上 |
| **v2 严格 dim（未解析=NULL）** | 34,153 / 14,583 | 4.3974 / 5.3203 | **−0.9229** | [−0.9606, −0.8854] |
| 同局配对（MH，发布口径） | 6,744 个双覆盖局 | — | −1.0388 | [−1.0844, −0.9935] |

- 三路费用源**完全一致**：ddragon 覆盖 94/94 个 id 且与 dim 的 cost 无一处不同；alias 与 rarity 给出的值也相同（4 与 2）。说明"未解析"只影响**键**，不影响**费用值**（§5 详述）。
- 严格 dim 下 **47 个 board 换臂**：45 个 `best 4→3/2`（其 4 费最高位其实是 `DA_19_Ahri`），另 **2 个 board 的 7 个单位全部未解析** → `best=NULL` 直接退出两臂。Δ 仅动 **0.0014**。
- **H3b 暴露定义**（五费≥2 且最高费=5；只报数，不判级）：**−1.3419** [−1.3844, −1.2965]（17,623/14,630）。等级分层：**等级 8 层内 +0.8554** [0.7757, 0.9322]（nA 3,113 / nB 8,256）**符号反转**；等级 9 −0.2215、10+ −0.7475、4–7 +0.1738（nA 仅 66）。

**结论**：H3 的 `unit_invalid` **仍成立**，且死因未变——不是单位口径、也不是费用缺失，而是**等级构成混杂**（等级 8 层反转）与**暴露定义**。任何"换成 board 级就能救 H3"的说法都不成立。**不改判级。**

---

## 4. 未达档羁绊进 traits 分母（dt=2026-12-20 重测）

### 4.1 占比

| 范围 | 全部羁绊行 | `style=0`（未达档） | 占全部 | 占非 unique |
|---|---:|---:|---:|---:|
| 全量（11,464 局） | 933,783 | 261,767 | **28.03%** | **31.72%**（825,127 行） |
| 19.2 切片（7,489 局） | 611,578 | 172,988 | **28.29%** | **32.08%**（539,254 行） |

- `style=0` 全部是非 unique 羁绊，且 **92.0% 是 `num_units=1`**（159,136 行），其余 `num_units=2`（13,852 行）——即"只挂了 1–2 个同羁绊单位、未达首档"。
- 切片中 **55,678/59,858（93.02%）** 的 board 至少带 1 条未达档羁绊，平均 **2.89 条/board**（最多 13 条）。
- unique 羁绊 **0 行** `style=0`（108,656 行全部有档），所以"未达档"问题只在普通羁绊。

### 4.2 「计入 / 不计入」两种分母

| 口径 | 行数（分母） | 加权 avg placement | 与另一口径的差 |
|---|---:|---:|---:|
| 计入（`traits` 全行，含 `style=0`） | 539,254 | **4.4509** | **+0.0769** |
| 不计入（仅 `style≥1`） | 366,266 | **4.3740** | — |

- **Δavg 差 = +0.0769**（计入使榜单平均名次变差 0.077 位），分母缩小 **32.08%**。
- 键级：`trait:num_units` 共 **207** 个键，其中 **174** 个有激活行、**33** 个键**只存在于未达档**（如 `DA_Arcanist19:1` n=7,695、`DA_KDA19:1` n=3,132），不计入口径下这 33 个键整体消失（不是变 0）。
- 单羁绊差异（n≥40）：最大 **EDM +0.7986**、TrueDamage **+0.3044**、**KDA +0.2925**、Collab +0.2845、Hitmaker +0.2745；反向的有 IonicSpark **−0.1837**、OceanSong −0.1677、Virtuosos −0.1194。即"计入"既不统一抬高也不统一压低，**按羁绊方向不同，不能用一个常数修正**。

### 4.3 对 H1 的影响（唯一用 traits 的假设）

| 口径 | n（6 档 / 4 档） | avg（6 / 4） | Δavg | 95% CI |
|---|---|---|---|---|
| 计入 | 2,270 / 7,449 | 3.2414 / 4.0891 | −0.8477 | [−0.9423, −0.7512] |
| 不计入 | 2,270 / 7,449 | 3.2414 / 4.0891 | −0.8477 | 同上 |

**Δavg 差 = 0.0000**：KDA 的首档是 3，`num_units=4` 与 `=6` 两臂**恒达档**（各 7,449 / 2,270 行全部 `style≥1`），未达档只出现在 KDA 1–2 的桶里。**H1 对分母口径不敏感**，不需要重算。

### 4.4 建议（不改代码）

- 任何 traits 榜单/占比指标必须写死 `denominator ∈ {all_rows, active_rows}` 并随结果落 `metric_unit`（与 §8.3 items 双计数同一条纪律）。
- `fact_trait_active` 全留 + `is_active` 的设计是对的（文档 Q2 选 A）；**读方不得默认"表里的行=已激活"**，本次实测 28% 的行不是。
- 若沿用 `metrics['traits']` 的 `trait:num_units` 键，须同时披露被整体删除的 33 个低人数键，否则会读成"这些羁绊不存在"。

---

## 5. 3.05% 未解析单位的费用缺失对特征的影响

### 5.1 暴露面

| 指标 | 全量（11,464 局） | 19.2 切片（7,489 局） |
|---|---:|---:|
| 未解析单位行 | **23,365（3.035%）** | 14,898 |
| 受影响 board | **22,991（25.09% / 91,633）** | 14,699 |
| 未解析装备槽（对照） | 2,688（0.241%） | — |

未解析只有 2 个 id：`DA_19_Ahri` 12,739 行（**rarity=3 → 4 费**）、`DA_Seraphine19_Indie` 10,626 行（**rarity=1 → 2 费**）。另有 2 个 board 的全部 7 个单位都未解析。

### 5.2 对 board 特征的影响（`cost=NULL→0` vs rarity 填充）

| 特征 | 填充后均值 | 缺失（当 0） | 差 | 变化 board 数 |
|---|---:|---:|---:|---:|
| `total_cost` | 27.701 | 26.913 | **−0.788（−2.84%）** | 22,991（25.09%） |
| `mean_cost` | 3.2569 | 3.1621 | −0.0949 | 22,991 |
| `cost_star` | 49.255 | 47.5737 | **−1.6813（−3.41%）** | 22,991 |
| `max_cost` | 4.9831 | 4.9821 | −0.0010 | **80（0.09%）** |
| `n4` | 2.7383 | 2.5993 | **−0.1390** | 12,680（13.84%） |
| `n5` / `n3` | 1.1985 / 1.9729 | 同 | **0** | 0 |

- 费用质量缺失 **72,208 / 2,538,324 = 2.845%**，方向恒为**低估**（不是随机噪声）。
- `n5`/`n3` 恰好为 0 变化是**运气**：两个未解析 id 一个是 2 费、一个是 4 费。若换成 5 费变体，`n5` 与 H3 的 A 臂会直接受污染。
- `max_cost` 只在 **80** 个 board 上变化（未解析单位的费用高于该 board 已解析最高费时才会变），其中 **47 个正好触发 H3 换臂**（§3.3）；其余是"未解析 2 费 > 已解析 1 费"这类不进两臂的板。
- `cost_star` 的相对偏差（−3.41%）大于 `total_cost`（−2.84%），因为 4 费变体 `DA_19_Ahri` 的 `cost×star` 权重更高。

### 5.3 对模型的影响（M1 GBDT，19.1 训练 → 19.2 测试，59,858 行）

| 特征集 | MAE | RMSE | Spearman | top4 AUC | 相对 MAE 差 |
|---|---:|---:|---:|---:|---:|
| 费用**已填**（alias/rarity，= 现行 `model_v2.py`） | **0.9846** | 1.2455 | 0.8387 | 0.9305 | — |
| 费用**缺失当 0**（v2 严格 NULL 的等价物） | 0.9858 | 1.2474 | 0.8380 | 0.9305 | **+0.0012（+0.12%）** |

- 特征重要性（填充版）：`cost_star` **0.1930**（费用类最高）、`max_cost` 0.0048、`mean_cost` 0.0034、`n4` 0.0011、`total_cost` 0.0004——缺失主要打在 `cost_star` 上，但 `star_sum`（0.4851）与 `cost_star` 高度共线，所以**模型指标几乎不动**。
- 含义：**3.05% 的缺失不会让模型"失效"，但会让费用类特征系统性偏低**。任何"费用/星等质量"的解释性结论（而不只是预测）都必须带 `cost_unresolved_n`，否则 25% 的 board 被静默低估。

### 5.4 契约冲突与文档纠错（重要）

1. **现行实现其实没有缺失**：`src/model_v2.py` 先 `name_en` 精确匹配、未命中再走 `dim_tft_lineup_unit_alias.csv`，audit 记为 `unit_cost_alias_hit_rows=21,393 / unresolved=0`。alias 给 `DA_19_Ahri→4 费`、`DA_Seraphine19_Indie→2 费`，与 raw `rarity` 推断**完全一致**。
2. **冲突点**：v2 的硬契约是"未解析 → `cost=NULL` + quarantine，**禁止按名称猜合并**"（§6.2/§6.4），而模型侧用 alias 猜合并后**把 `cost` 填满了**。两者不能同时成立：要么 v2 承认 alias（把它升为 `dim_alias` 维表并落 `cost_source`），要么模型侧改吃 NULL 并显式给 `cost_unresolved_n`。**这是数据契约问题，需要团队裁决（文档 Q5），不是本次能改的。**
3. **文档 §6.4 的 rarity 写反了**：文档写"`DA_19_Ahri` rarity=1→2 费、`DA_Seraphine19_Indie` rarity=3→4 费"；**实测恰好相反**（3→4、1→2）。因此 M8 用"按名称合并会把不同费用档并成一个"作为拒绝 alias 的理由，在**这两个 id 上不成立**（alias 的费用与 rarity 一致）。quarantine 仍应保留（键解析/契约问题），但理由要改成"dim 无精确键，费用值经 raw rarity 互证一致，待官方实体确认"。
4. 行数口径：文档的 21,393（3.05%）是 12-17 的 10,443 局语料；12-20 为 **23,365（3.035%）**，比例几乎不变，**说明缺失不是随时间恶化的**。

---

## 6. 与现有文档/实现的偏差登记（本次新发现）

| # | 位置 | 文档/实现现状 | 本次实测 | 处置建议 |
|---|---|---|---|---|
| R1 | `docs/data_model_v2.md` §6.4 | 两个 id 的 rarity 值与费用档写反 | Ahri rarity=3→4 费；Seraphine19_Indie rarity=1→2 费 | 更正 §6.4；保留 quarantine，改理由 |
| R2 | 同上 §10-⑧ | "`v1_compat.units` 与旧 CSV 多重集差异 = 0" | 直对拍差 332,292 行，**coalesce 后为 0** | 验收项补 `coalesce(items,'')` |
| R3 | `state/match_semantics_audit.md` §2（M9） | "`DESCRIBE` 输出含 `dt` 列，实际 CSV 没有" | `dt` 是 DuckDB `read_csv_auto` 的 **hive 分区虚拟列**（目录名 `dt=…`）；文件 8 列 | 把 M9 降级为"读取参数问题"，非 schema 漂移 |
| R4 | `docs/data_model_v2.md` §1.1/§8.4 | 基线为 12-17：10,443/700,945/1,013,715/849,716 | 12-20：11,464/769,765/1,113,995/933,783 | 基线换版，旧数字保留为历史 |
| R5 | §8.7 附录 A | "6 处口径差异" | 表内 18 行；按"会改数值"筛出 6 处（本文 §2.2） | 建议在 §8.7 显式标 6 处，避免读者按 18 行逐条对 |
| R6 | `ddl_v2.sql` 注释 | `src_sha256` = 单局 raw JSON 哈希 | 从 CSV 装载时只能给规范序列化哈希，不等于原始字节 | 契约里写明"仅重放批次可得原始字节" |

---

## 7. 复现与边界

### 7.1 复现要点（全部只读）

```python
# 1) 装载（:memory:）
con = duckdb.connect(':memory:')
con.execute(open('store/dim_v2/ddl_v2.sql').read())          # 13 个对象
# 2) CSV 一律 all_varchar=true + hive_partitioning=false（否则多出虚拟 dt 列）
# 3) 顺序：dim_patch → dim_capture_batch → fact_match → fact_participant
#          → fact_unit_slot → fact_item_slot/fact_trait_active → key_quarantine
# 4) 派生量在 INSERT 时算好（traits_n 子查询计数），不用 UPDATE
```

```sql
-- H2 槽位口径（board 级；item_n 读入为 VARCHAR，需 CAST）
WITH b AS (SELECT match_id, puuid, max(CAST(placement AS DOUBLE)) pl,
                  max(CAST(item_n AS INT)) FILTER (WHERE CAST(item_n AS INT)>=3) has3,  -- 存在性
                  max(CAST(item_n AS INT)) FILTER (WHERE CAST(item_n AS INT)=2)  has2
           FROM read_csv_auto('…/units.csv', all_varchar=true, hive_partitioning=false)
           GROUP BY 1,2)
SELECT avg(pl) FILTER (WHERE has3 IS NOT NULL) - avg(pl) FILTER (WHERE has2 IS NOT NULL) FROM b;
```

```sql
-- H3 严格 dim 费用：未解析为 NULL，max() 自动跳过
SELECT u.match_id, u.puuid, max(d.cost) best
FROM read_csv_auto('…/units.csv', all_varchar=true, hive_partitioning=false) u
LEFT JOIN read_csv_auto('store/dim_v2/dim_tft_unit.csv', all_varchar=true, hive_partitioning=false) d
  ON d.name_en = u.character_id
GROUP BY 1,2;
```

- 自助法：`B=2000`、`seed=20261216`、簇=`match_id`；与 `src/hypotheses.py` 的 `boot_delta` 同法。
- 未运行：`manifest`、`audit`、`release_check`、`run_all.sh`；未生成 Parquet；未写 `eval/`、`reports/`、`store/`。

### 7.2 未决（需团队裁决，本文不代替决定）

| # | 议题 | 现状 | 建议 |
|---|---|---|---|
| V1 | v2 是否承认 alias（费用填充） | 模型侧已用，v2 契约禁止 | 二选一：升 `dim_alias` + `cost_source`，或模型侧吃 NULL + `cost_unresolved_n` |
| V2 | traits 榜单分母 | 两口径差 **+0.0769** | 写死 `denominator` 字段，默认 `active_rows` |
| V3 | H2 的"三件"定义 | 槽位 −0.1009 vs 去重名 −0.0180 | 主口径用槽位（游戏语义），但报告必须披露去重口径 |
| V4 | `n_active_traits` 是否排除 unique | 含 unique +1.2083 | 与 `eval.py` 对齐，排除 unique |
| V5 | 4 星是否并入三星 | `tier>=3` 并入 148 行 | 单列 `star4_n` |

---

## 8. 附：v2 的键、分区与约束（复核确认，未改动 DDL）

| 表 | 主键 | 分区 | 关键约束（实测全部可执行） |
|---|---|---|---|
| `fact_match` | `(game, platform, match_id)` | `patch_id` | `UNIQUE(game,source_id,source_match_id)`；FK→`dim_patch`、`dim_capture_batch`；`game_datetime ≥ patch_effective_at` |
| `fact_participant` | `(game, platform, match_id, puuid)` | 随 match | `UNIQUE(+placement)`；`win_top4=(placement<=4)`；`has_board=(units_n>0)`；`units_n 0–20` |
| `fact_unit_slot` | `(…, unit_seq)` | 随 match | `UNIQUE(…, raw_seq)`；`star 1–4`；`item_n 0–3`；`cost IS NULL OR 1–7` |
| `fact_item_slot` | `(…, unit_seq, item_slot)` | 随 match | `item_slot 1–3`；FK→`fact_unit_slot` |
| `fact_trait_active` | `(…, trait_id_raw)` | 随 match | `num_units≥1`；`is_active=(tier_current>0)`；`style 0–5` |
| `fact_augment` | `(…, augment_slot)` | 随 match | `augment_slot 1–6`（未实测，预留）；当前 0 行 |
| `key_quarantine` | `(game, etype, raw_id, reason)` | 无 | `etype/status` 枚举；禁止自动合并 |

只读建议（不执行、不改 `ddl_v2.sql`）：①`fact_unit_slot` 增 `cost_source VARCHAR(12)`（`dim/alias/rarity/null`）+ CHECK，把 3.05% 的填法写成字段；②`fact_item_slot` 增 `is_dupe_name BOOLEAN`（同单位同装备名第 2 次出现），让 §2.2-D4 的槽位/单位差在表内自解释；③把 §10-⑧ 的验收 SQL 改成 `coalesce(items,'')` 版本；④`fact_trait_active` 无需加列，改为提供 `feat_trait_active_only` 视图并在契约里写死"默认分母=active"。
