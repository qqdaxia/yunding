# 数据字典（tft_harness）

所有表按「原始 -> 快照 -> 评估 -> 报告」单向流动，raw 只写不改。

## 1. raw/（不可变）
- `matches/{match_id}.json`：Riot tft-match-v1 原始响应，逐局一个文件，断点续跑用。
- `matches.json`：合并后的全量对局数组，`store.py` 的唯一输入。
- `wiki/set19_base_stats.html`、`raw/wiki/tft_unitdata.lua`：wiki 原始页面与 Lua 模块。
- 归属规则：`game=tft`，来源 Riot，patch 靠 `game_datetime` 换算洛杉矶时间推断，标 `inferred_by_game_datetime`。

## 2. store/snapshots/dt=YYYY-MM-DD/（日快照）
| 表 | 字段 | 说明 |
|---|---|---|
| matches.csv | match_id, game_datetime, game_version, tft_set, queue_id, game_length, source | 一局一行；patch 为推断值 |
| participants.csv | match_id, puuid, placement, level, gold_left, last_round, time_eliminated, augments, units_n, traits | 一人一行；`time_eliminated` 为原始浮点秒、未取整、未分箱；`units_n=0` 的参赛者保留，不因 join 单位表而丢 |
| units.csv | match_id, puuid, unit_seq, placement, character_id, tier, item_n, items | 一单位一行；`unit_seq` = raw `units` 数组序号（0 起），**只用于唯一化，不是站位、不是上场顺序**；`item_n` 0–3 |
| items.csv | match_id, puuid, unit_seq, item_slot, item | 一装备槽一行；`item_slot` 1–3，保持 `itemNames` 原顺序，**不是合成顺序** |
| traits.csv | match_id, puuid, trait_id, num_units, tier_current, style | 一羁绊一行 |
| validation.json | C1–C12 结果 | 名次均衡、单赛季、单队列、八人、强化、等级范围、单位键唯一、装备键唯一、items 自洽、淘汰时点、左连接覆盖、死字段隔离 |

### 2.1 快照口径（2026-12-20 修订）
- **主键**：`units` 为 `(match_id, puuid, unit_seq)`；`items` 为 `(match_id, puuid, unit_seq, item_slot)`。修订前最细键 `(match_id, puuid, character_id, tier, items)` 在 11,464 局快照上撞 1,878 行 / 900 组（同人同名同星且都无装备），修订后新键碰撞 0（见 `validation.json` C7/C8 与 `src/audit.py`）。
- **items 空值（统一为 NULL 语义）**：无装备 = 空。CSV 落盘为空字段，DuckDB `read_csv_auto` 默认读成 NULL（本轮 332,292 行），因此 **`items = ''` 永远 0 命中**；过滤无装备请用 `item_n = 0` 或 `coalesce(items,'') = ''`。`items.csv` 无行即该单位无装备。
- **恒 0 字段隔离**：raw 的 `total_damage_to_players`、`players_eliminated` 覆盖 100% 但恒 0，**不写入快照、不进入指标**；`validation.json` C12 留档非零行数（本轮 0/0）。
- **time_eliminated / last_round**：淘汰瞬间（冠军为终局）的 post-hoc 终局字段，raw 100% 有值；与 `placement` 严格单调（名次越高越早淘汰），只能做描述/分层，**不得作赛前特征、解释变量或预测输入**（D52 / LK-01）。容差 `time_eliminated <= game_length + 0.5s`（C10）。predictive/exposure 产物出现 `last_round`/`time_eliminated`/`elim_ratio` 或同义字段由 `src/leak_guard.py` 以错误码 `LK01_LEAK_FIELD_FORBIDDEN` fail-closed 拦截。
- **左连接覆盖**：`participants` 与 `units` 按 `(match_id, puuid)` 左连接，`units_n=0` 的人显式保留并标 0；本轮 11,464 局下 79 人无单位行，audit 校验 `units_n=0` 人数 = 无单位行人数。


## 2.2 board 层（生产：`store/v2/fact_board` + `v2_tft.fact_board`）
- 定位：**1 行 = 1 玩家 1 局**（对局 × 玩家），供 board 级统计与模型取数；粒度与 `docs/data_model_v2.md` §4.2/§8.2 一致。
- 位置：发布物 `store/v2/fact_board/patch_id=tft_19.2/part-0.parquet`；本地查询库 `state/v2_board/tft_v2.duckdb`（`state/` 不入公开仓）；DDL `store/dim_v2/ddl_v2_board.sql`；构建 `src/build_v2_board.py`（`run_all.sh` 在 `hypotheses.py` 之后执行）。
- **主键**：`(game, platform, match_id, puuid)`；当前 74,288 行 / 9,286 局，撞键 0。
- **分母**：主口径切片局数 × 8。19.2 冻结口径 **9,286 局 → 74,288 行**；切片哈希 `528c5ab61f07899c…` 与 `eval/hypotheses.json` 的 `meta.slice_sha256` 同源（`v2_tft.board_build` 内 `CHECK (rows_n = slice_matches * 8)`，`v2_tft.v_board_denominator` 的 `ok` 必须为 true）。
- 字段口径：

| 组 | 字段 | 口径 |
|---|---|---|
| 键 | game, platform, match_id, puuid, patch_id | `tft` / `kr`；match_id 已去 `KR_`；patch_id 按 `game_datetime` 推断 |
| 结果 | placement, top4 | 名次 1–8；`top4 = placement<=4`（不叫 win，C3） |
| 终局态 | level, gold_left | 终局等级与剩余金币（不是总收入） |
| 板面 | units_n, has_board, unit_distinct_n, unit_unresolved_n | 人口 / 去重棋子数；`units_n=0` 的 74 人保留 |
| 星级 | star_sum, star3_n | Σ星级 / 三星个数（4 星不并入 3 星） |
| 装备 | item_slot_n, item_unit_n, item_extra_slot_n, item_dupe_unit_n, full_item_n, item_placeholder_n | **槽位与单位两套计数必须同时报**：slot=904,729 槽，unit=携带装备的单位数；差值=第 2/3 件；`item_placeholder_n` 为占位符/未解析装备槽（当前 2,177） |
| 费用 | cost_sum, cost_max, cost_unresolved_n, special_cost7_n, non_shop_unit_n | D47 溯源：dim 精确 → 别名 → raw rarity → none；`cost_unresolved_n=0`；7 费 4 个特殊单位单列；0 费召唤物/克隆体单列（两者都不当未知值） |
| 羁绊 | trait_rows, trait_active_n, trait_unique_n, trait_max_tier, trait_max_style | `trait_rows`/`trait_active_n`/`trait_max_*` **排除** `_UniqueTrait`；`tier_current`(0–7) 与 `style`(0–5) 是两种刻度，不可互换 |
| 强化 | augments_n | 恒 0（源无逐局强化，D33）；不建 usage/胜率列 |
| 质量 | quality_flags, schema_version | 逗号串：`unit_unresolved` / `cost_unresolved` / `item_placeholder` / `non_shop_unit` / `no_board` |

- 与快照对账（`dt=2026-12-24` 快照 / 19.2 切片）：participants 74,288、units 624,515、items 904,729、traits 759,810，键集双向差 0；`sum(units_n)=624,515`、`sum(item_slot_n)=904,729`、`sum(trait_rows+trait_unique_n)=759,810`。
- **不可用边界**：`last_round` / `time_eliminated` / `elim_ratio` 及同义字段一律禁入本表（LK-01 / D52，`src/leak_guard.py` fail-closed）；强化使用率/胜率/携带率不可算；站位、单位伤害/承伤、逐回合经济、真实对位、段位均无；逐局 `src_sha256` 不可得，只有批次级 `raw/matches.json` 哈希（`v2_tft.board_build.source_sha256`）；知识时间只到批次，不到单局。
- 复现：`python3 src/build_v2_board.py`（重建 parquet + 库 + `state/v2_board/build.json`）；同输入重跑 `content_sha256` 与 parquet 字节不变。

## 3. store/wiki/（外部静态）
| 表 | 字段 | 来源与口径 |
|---|---|---|
| tft_unit_stats_set19.csv | name, cost, set, star, hp, dps, ad, attack_speed, armor, mr, start_mana, mana, attack_range | LoL Wiki，CC BY-SA 3.0；页面最后编辑 2026-11-28，早于 19.2 |
| tft_abilities_set19.csv | name, tier, ability, ap_ratios, hp, ad | 同上；系数按星级，四星单位有四段 |
| quarantine.json | reason, rows | 源数据异常隔离，当前为 Amumu 攻速 50 |
| ddragon_tft.json | units, traits, version | DDragon 16.24.1 中文名与棋子-羁绊关系 |
| ddragon_items.json | id -> 中文名 | DDragon 16.24.1 装备名 |

## 4. store/official/（官方榜，独立分区）
- `tft_hero_rank.csv`：unit_id, tier, avg_rank, avg_rank_delta, unit_s, unit_rate, total。
- `tft_trait_rank.csv`：trait_id, tier, avg_rank, avg_rank_delta, trait_s, trait_rate。
- `tft_equip_rank.csv` / `tft_two_equip_rank.csv` / `tft_three_equip_rank.csv`：装备与组合，带 build_s / build_rate。
- `tft_lineup_rank.csv`：官方阵容，带 comp_rate / main_traits。
- `_meta.json`：日期、版本、抓取时间、每个文件的 sha256。
- `_gate.json`：字段闸门结果，逐表记录行数、avg_rank 越界行数、计数不自洽行数、avg 最小/最大值、total。
- 字段边界：avg_rank 只在 [1,8] 内可解释为平均名次，越界行（阵容表出现过 9.9+）直接剔除；`total` 是平台全局分母，逐行相同，禁止用 cnt/total 算率；`top1_cnt/top4_cnt` 有行超过样本，只展示不推导。
- `history/YYYY-MM-DD.csv`：每日英雄榜原样归档，供纯日环比。
- 口径：国服官方代理，`version=19.2.6144448`，分母为当日滚动窗口，**不得与逐局数据混算**。

## 5. eval/
- `metrics.json`：units / traits / items / combos。units、traits 用 `n`（单位/羁绊行数）；**items 同时给 `n_slots`（装备栏槽位次数）与 `n_units`（携带该装备的单位数，同名装备每单位只计 1 次）**，均值与区间按单位计；combos 只给 `n_units`（穿齐该三件套的单位数），不按槽位。另含 n、avg、avg_ci（聚类自助法）、top4、top4_ci（Wilson），以及 gates 与 result_hash。
- `verdict.json`：判级与理由；`G7_reproducible` 记录当前基线哈希、重设时间与原因。
- `slice.json`：本次评估使用的 match_id 列表（单 patch 切片）。

## 6. state/
- `ledger.jsonl`：每次管线跑的数据指纹、结果哈希、判级、官方版本、时间。
- `last_versions.json`：版本监听的已见版本集合。

## 7. 硬约束
- 无逐局/lobby 之外的隐藏数据；克制、站位、对位只能机制推演。
- 强化数据断供：match-v1 字段为空，官方 `tft_augment_rank` 返回 `result 101 访问受限`，wiki 无 Set 19 清单。
- 国服无逐局接口：只有聚合榜，没有对局 ID、玩家维度；逐局结论只来自韩服样本，禁止说成国服。
- 国服总览 `total_games` 与六张榜 `total` 不是同一分母（实测同批次差约 40%），互不算比例，原因未查明。
- 技能伤害类型缺失：94 个技能文本里只有 14 个明确写了 physical/magic/true，其余 80 个无法从文本判定；出装模型的攻击/法强通道权重因此只能对 15% 的棋子计算，剩余标「不确定」。
- 单 patch n≥5,600 才允许出统计结论；当前样本远低于门槛，判级恒为 exploratory。

## 8. 维表口径边界（JJC `store/dim_v2/dim_jjc_unit.csv`）
- `match_n` / `match_total`：487/487 行恒为 `104/104`，是**全局分母复制**，不是该单位出场次数，不可作样本量或分母。
- `is_shop`：**维表内部字段，非官方字段**。官方可购口径是 `chess.js` 的 `tftHeroId mod 10000` + `price`，
  对应 `store/dim/dim_jjc_champion.csv`（94 行）。
- **D59 裁定**：`jjc:u:18568`–`jjc:u:18573`（架子鼓/手风琴/班卓琴/小号/峡谷先锋/科加斯）在 19.19.3
  官方七源 id/名 0 命中，保留行与现值（`is_shop=1`、`cost=1–5` 不改），但降级为
  **「非官方、不可用于任何在售/商店口径」**；任何 `is_shop` / 费用 / 可购集合派生统计必须先过
  `src/shop_scope.py` 的排除清单。证据：`state/d35_absence_evidence.json`、
  `docs/d35_absence_evidence.md`。在售口径行数：`is_shop=1` 467 → 461，`primary & is_shop=1` 100 → 94。

