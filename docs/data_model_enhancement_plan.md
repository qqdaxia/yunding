# TFT 数据模型增强方案（只读评估）

日期：2026-12-20｜范围：TFT 19.2（Set 19）｜性质：只读分析，未改任何表、未写迁移/管道代码

## 0. 结论

**一句话：当前最缺的不是更多抓取量，而是三处结构性缺口——①官方阵容详情这个“结构化处方源”被压扁成 12 列自由文本；②TFT 阵容主数据缺失（D40，解析恒为空）；③match-v1 已返回的终局字段被丢弃或误读。逐回合经济/血量、逐局强化、真实对位、实战坐标在公开源里拿不到，只能录屏小样本或不做。**

### 0.1 三条判断

1. **能拿到的比现在多得多。** 官方阵容详情接口（`lineup_detail_total.json`）本次实测 32 套、`simulator_edition=16.24`（19.2），单套就带 50+ 字段：搜牌三段目标、6/8/9 级棋盘坐标、装备顺序、主 C/副 C 装备替换、强化推荐/替换、克制提示。当前 `store/official/tft_lineup_detail.csv` 只留了 12 个文本字段，坐标、搜牌、装备顺序、强化结构化字段全部被丢掉，且没有 raw 缓存。
2. **处方不等于实测。** 上述数据能把攻略四节的证据级别从“经验/待核”抬到“官方编辑处方（19.2）”，但抬不到“实测/统计”。本季只有 19.2 一个完整 patch，统计结论上限仍是 exploratory。
3. **真正的“不可得”要写死。** 逐回合金币/等级/血量/商店刷新、逐局强化、战斗配对与对位胜率、实战站位坐标、装备合成顺序、国服/JJC 逐局，都没有公开源；录屏只能做小样本，不能外推。

### 0.2 P0/P1/P2 总表

| 级别 | 编号 | 能力 | 主要来源 | 获取成本 | 依赖 | 结论上限 |
|---|---|---|---|---|---|---|
| P0 | P0-1 | 阵容主数据 + 源 ID 桥（修 D40） | 官方阵容详情 32 + 官方阵容榜 100 | 低：2 个请求，无鉴权 | 无 | 实体层可连接；不产生统计结论 |
| P0 | P0-2 | 官方阵容处方全量入模（节奏/站位/装备/强化/克制） | 官方阵容详情原始 JSON | 低：同一 GET，重解析 | P0-1 | 官方编辑处方；非实测 |
| P0 | P0-3 | 对局终局事实与主键/语义纠偏 | match-v1 已有 raw | 零采集：只重解析 | 无（可与 P0-1 并行） | 可做横截面与存活时点；非轨迹 |
| P1 | P1-1 | 官方 19.2 棋子基础属性/技能文本 | 官方 `chess.js` 16.24 | 低：1 个 GET | P0-1 的 unit 键 | 替掉 19.1 基线；仍非实测 |
| P1 | P1-2 | 装备效果结构化 | 官方 `equip.js` + wiki passive | 中：172 件人工归类 | P0-1 的 item 键 | q/p 判据可算；非效应量 |
| P1 | P1-3 | 羁绊 breakpoint | 官方 `race.js` 35 + `job.js` 14 | 低：2 个 GET | P0-1 的 trait 键 | 阵容签名/前排计数更稳 |
| P1 | P1-4 | 同局阵容构成与暴露度 | match-v1 + 官方阵容签名 | 中：归属规则/聚类 | P0-3 + P0-1 | 描述性暴露；非对位胜率 |
| P1 | P1-5 | 官方聚合阵容/装备统计 | 国服官方代理六榜 | 低但易空/易漂 | P0-1 | 弱佐证；计数不可当分母 |
| P1 | P1-6 | 强化文本/元数据补全 | 官方 `hex.js` 355 | 低：1 个 GET | P0-1 | 只能给文本/阶位；无使用率 |
| P2 | P2-1 | 逐回合 telemetry（等级/金币/血量/商店） | 录屏 + OCR | 高：人工、按局 | P0/P1 稳定后 | 小样本观察；不可外推 |
| P2 | P2-2 | 实战站位坐标 | 录屏 + 图像/CV | 高：人工标定 | P0-3 | 小样本观察；不可外推 |
| P2 | P2-3 | 逐局强化小样本补录 | 客户端/公开对局页截图 | 中高：按局、来源杂 | P0-3 | 小样本；不可外推 |

### 0.3 本轮不做什么

- 不改 `store/dim`、`store/dim_v2` 任何现有表；不写迁移脚本、不写采集代码。
- 不把官方编辑处方写成“实测站位/实测胜率”。
- 不把国服聚合榜与韩服逐局混算；不把 JJC 数据混入 TFT。
- 不在 P0 里塞“锦上添花”的字段；P0 只保留没有它就无法产出对应攻略章节的项。

---

## 1. 现状核实（本次只读实测）

### 1.1 语料与快照

| 项 | 实测值 | 证据 |
|---|---|---|
| 对局 | 10,443 局，全部 `source=riot_match_v1` | `store/snapshots/dt=2026-12-17/matches.csv` |
| 参赛者 | 83,544 人 | 同上 `participants.csv` |
| 单位行 | 700,945 行 | 同上 `units.csv` |
| 羁绊行 | 849,716 行 | 同上 `traits.csv` |
| 单局人数 | 8 人，名次 1–8 各 10,443 | `validation.json` C1/C4 pass |
| 等级 | 4–11；11 级 16 人 | `validation.json` C6 |
| 强化 | 0/83,544 有值；C5 warn | D33；`validation.json` |
| 来源构成 | 10,443/10,443 官方 Riot；dakgg 独有场次已回填 | `matches.csv` `source` 全为 `riot_match_v1` |

**结论：主口径干净（单赛季、单队列、八人、名次闭合），问题不在样本层，在字段层与阵容层。**

### 1.2 match-v1 字段可用性：三个“看着有、其实不能用”

本次对 10,443 局逐参与者核对（83,544 人）：

| 字段 | 现状 | 判定 | 说明 |
|---|---|---|---|
| `time_eliminated` | 83,544/83,544 有值；601–2,720.7 秒 | **仅描述（post-hoc）** | 名次的同义变量（单调），可做“快慢局/淘汰时点”，**不能当独立解释变量或预测特征**（D52 LK-01） |
| `win` | 41,772 true / 41,772 false | **语义陷阱** | 实测 true 恰好等于名次 1–4：TFT 的 `win` 是“前四”，不是“吃鸡” |
| `total_damage_to_players` | 83,544/83,544 恒 0 | **不可用** | 字段存在但未填充；不要建“伤害”指标 |
| `players_eliminated` | 83,544/83,544 恒 0 | **不可用** | 同上 |
| `gold_left` | p99=56；108 人 >100；最大 1,350 | **可用但需闸门** | 1,350 不可能；建议 0–200 软上限，超出标 outlier 不参与均值 |
| `last_round` | 10–44 | 仅描述（post-hoc） | 终局回合；不等于“第几阶段”；**不得入模/不得作预测特征**（D52 LK-01） |
| `units_n` | 0–14；69 人 0 单位 | 可用但需闸门 | 人口≠单位数：3,567 人 units>level（4.27%），2,084 人 units<level（2.5%） |
| `unit.tier` | 1–4 | 可用 | 星级；4 星实测 139 行 |
| `unit.rarity` | 0–9 | **被快照丢弃** | 费用/单位类别线索；0 多为召唤/非商店实体 |
| `unit.itemNames` | 0–3 件；56.8% 单位有装备 | 可用但需 slot 键 | 31,347 个单位有同名装备重复（4.5%） |
| `units` 数组顺序 | 与 character_id/tier 排序无关 | **不是站位** | 抽样 400 局中 ≥3 单位的 3,196 人：按 character_id 升序仅 2 人、按 tier 升序仅 195 人；不得当棋盘坐标 |
| `augments` | 0/85,859（原始文件） | **无合规数据源** | D33；不是解析丢失，是源缺口（C1 原始响应核验 0 命中） |

补充：`units_n=0` 的 69 人仍需保留在参赛者表（名次有效），不能在 join 单位表时被静默丢掉。

### 1.3 官方阵容详情：被压扁的结构化源（本次最大发现）

当前 `store/official/tft_lineup_detail.csv` 32 行 × 12 列，来源 `game.gtimg.cn/.../lineup_detail_total.json`。本次只读重抓原始 JSON（769 KB，32 套）核对：

| 维度 | 实测 |
|---|---|
| 版本证据 | `edition=340`、`simulator_edition=16.24`（32/32）、`rel_time=2026-12-16 11:22:37`（32/32） |
| 作者更新时间 | `update_time` 2026-12-02 至 2026-12-16；31/32 早于 19.2 上线，但 32/32 已重发布到 16.24 模拟器版本 |
| 当前 CSV 保留 | `line_name/quality/needLevel/needLevel_early/needLevel_middle/d_time/early_info/equipment_info/location_info/update_time/hex_recomm` |
| 当前 CSV 丢弃 | `search_card_rhythm`、`hero_location_l6/l8/l9/hero_location`、`equipment_order`、`carry_hero_equip_replace`、`enemy_info`、`hero_replace`、`hexbuff.replace`、`contact`、`line_tag` 等 40+ 字段 |
| 原始 raw 缓存 | **没有**；`src/lineups_detail.py` 直接抓取后写 CSV，无法按 sha256 重放 |

关键字段的实测结构与连通性：

| 字段 | 结构 | 覆盖 | 到现有维表连通性 |
|---|---|---|---|
| `search_card_rhythm` | 固定 3 段；每段为 `{id, isNew}` 列表 | 32/32；段大小 4–9 | 664/664 个 id 命中 `dim_tft_unit.unit_id` |
| `hero_location_l6/l8/l9` | 每单位 `{hero_id/chess_id, location:"行,列", numStar, equipment_id, ...}` | 32/32；板面 3–11 个单位 | 棋子 979 个引用，26 个需别名；装备 1,238 个引用，0 缺失 |
| 棋盘坐标 | 行 1–4、列 1–7；同一板面 0 重复格 | 128 个板面 | 可直接落 `(row,col)` |
| `equipment_order` | 组件优先级逗号串 | 32/32；长度 1–5（21×5、8×4、2×1、1×3） | 组件全部命中 `dim_tft_item` |
| `carry_hero_equip_replace` | `{main, backup}` 主/备装备串 | 32/32 | 装备全部命中 |
| `hexbuff.recomm/replace` | 推荐 3 个 / 替换 5 个强化 api name | 32/32；209 个引用 | 209/209 命中 `dim_tft_augment.api_name` |
| `enemy_info` | 克制/环境提示文本 | 22/32 | 只能文本入模，不能结构化方向 |
| `hero_replace` | `{hero_id, replace_heros}` | 18/32 | 可做 flex 表；非本轮四节必需 |
| `line_tag` | 数字码（1/2/3/6/8） | 32/32 | 语义未公开，**不猜**；节奏标签用阵容榜的 `lineup_tag` 文本 |
| `needLevel_early/middle/最终` | 整数 | 32/32；终局 7–10 | 与 `lineup_tag` 配合 |
| `numStar` | 1 或 3 | 849 个 1 星槽、130 个 3 星槽；31/32 套有至少一个追三目标 | 支持“追三”处方 |

**结构语义已验证：** `search_card_rhythm` 三段分别对应 6/8/9 级推荐板面——与 `hero_location_l6` 完全相等 24/32、子集 28/32；与 l8 相等 20/32、子集 26/32；与 l9/终局相等 18/32、子集 26/32。也就是说，这套数据本质上是“同一阵容在 6/8/9 级的三张推荐棋盘 + 每段新增搜牌目标”。

**可直接改变的一条结论：** 攻略 0.4 的“前排人数区间【待核】”可先用官方处方样本替代经验值——终局第 1 行人数 1–7、均值 3.81（32 板面）；8 级 3.19、6 级 2.59（各 32 板面）。这仍是编辑处方，不是实战统计，但比“经验区间”可核查。

### 1.4 官方阵容榜：两套 ID，不能按 id join

`store/official/tft_lineup_rank.csv` 100 行，是另一套数据：

| 项 | 实测 |
|---|---|
| `lineup_tag` | 8级D牌 52、6级D牌 23、低费快D 13、稳健运营 7、7级D牌 5 |
| `final_level` | 9:50、10:22、8:20、7:4、11:2、6:2 |
| `tier`（编辑评级） | B 54、C 45、A 1 |
| 唯一性 | 100 行只有 84 个唯一核心单位集合（同一集合最多出现 4 次） |
| 与详情 ID | 详情数字 id（如 14458）与榜单 `winlineup_<base64>` **0 重叠** |
| 与详情签名 | 32 套详情中 11 套单位集完全相等、8 套重叠 ≥ 集合大小−1（近似）、13 套不在榜内 |
| 统计字段 | `total=2,278`（当前窗口）；`_gate.json`：44/100 计数与样本不自洽、4/100 `avg_rank` 越界 |

**结论：** 详情（32 套处方卡）与榜单（100 行聚合）是两个命名空间；必须建 xwalk，禁止按 id 或名称硬连。榜单的计数类字段不可当分母，只能取 `avg_rank`/`comp_rate` 且要过 [1,8] 闸门（D1–D4）。

### 1.5 官方 js（19.2 / 16.24）还能补什么

本次只读抓取四个官方静态 js：

| 文件 | 版本/时间 | 规模 | 可用字段 | 当前是否入模 |
|---|---|---|---|---|
| `chess.js` | 16.24 / 2026-12-15 15:49 | 102 单位 | `life/attack/armor/spellBlock/attackSpeed/attackRange/magic/startMagic/crit/crit_damage`、`lifeData/attackData` 星级缩放、`skillIntroduce/skillDetail`、`chessRole` | 只入了 name/cost/race/job；基础属性与技能文本未入模 |
| `equip.js` | 16.24 / 2026-12-15 15:49 | 172 件 | `effect` 文本、`keywords`、`type`、`formula`、`englishName` | 只入了 name/type/formula；effect 未入模 |
| `hex.js` | 16.24 / 2026-12-15 15:49 | 355 条 | `type`（1/2/3 阶）、`name`、`description`、`augments` api name | 已入 355 条；`stage_pool` 无字段 |
| `race.js` + `job.js` | 16.24 | 35 + 14 = 49 | `introduce`、`level`（breakpoint 字典） | 只入了名称/kind；breakpoint 未入模 |

两个实测限制：

- `chess.js` 的 `recEquip` 102/102 为空——**不能拿它当官方推荐装备**；装备优先级的官方结构化源只有阵容详情的 `equipment_order`/`carry_hero_equip_replace`/棋盘 `equipment_id`。
- `hex.js` 的 `fetterId`、`hero_EN_name` 355/355 为空，`hero_enhancement_type` 355/355 = 0；`stage_pool` 无字段。**强化与羁绊/棋子的官方结构化关联、以及“每个强化在哪个阶段出现”，都不可得**；只有阶位（type 1/2/3）与描述文本。

官方强化榜接口本次实测（2026-12-20）仍返回：

```
{"result":101,"msg":"访问受限","err_msg":"请求失败:not in white list, invalid acctype"}
```

即 `tft_augment_rank` 不可用；这不是抓取姿势问题。

### 1.6 外部源与不可得边界

| 源 | 能提供 | 不能提供 | 风险 |
|---|---|---|---|
| match-v1（官方） | 终局名次/等级/金币/单位/星级/装备/羁绊 | 逐回合、强化、坐标、战斗配对 | `game_version` 无版本号，patch 只能按时间推断 |
| 官方阵容详情（编辑） | 节奏/坐标/装备顺序/强化推荐/克制文本 | 实战使用率/胜率/逐局 | 编辑内容，不是统计；ID 与榜单不通 |
| 官方六榜（国服聚合） | avg_rank/comp_rate/装备组合 | 逐局、分母、强化 | 计数不自洽、窗口漂移、易空（D1–D4/D19） |
| dakgg/lolchess 外源 | 批量对局、聚合榜 | 强化/星级/装备/羁绊（D25 实测缺） | 赛区偏斜、ToS、版本弱佐证 |
| dataj（JJC） | 聚合阵容/羁绊 | 逐局、官方版本 | `sampleCount` 是人次不是局数（D39）；JJC 单独建库 |
| 录屏/OCR | 逐回合等级/金币/血量/商店、实战坐标、强化 | 大规模、无偏 | 人工成本高、样本小、选择偏差 |

---

## 2. 模型目标与口径

### 2.1 研究单元与粒度

攻略四节对应四种粒度，不能用一张宽表硬塞：

| 问题 | 粒度 | 需要的表 |
|---|---|---|
| D 牌节奏 | 阵容 × 等级阶段 | `fact_tft_lineup_search_rhythm` + `fact_tft_lineup_guide` |
| 强化选择 | 阵容 × 强化槽位 | `fact_tft_lineup_augment` + `dim_tft_augment` |
| 装备优先级 | 阵容 × 单位 × 装备槽 | `fact_tft_lineup_item_priority` + `fact_tft_unit_item` |
| 克制 | 同局 × 阵容构成 | `fact_tft_lobby_comp`（P1） |
| 站位 | 阵容 × 板面 × 格 | `fact_tft_lineup_board` |

**取舍：星型模型为主，宽表只做特征视图。** 当前规模（1 万局、70 万单位行）用 CSV 也能跑；建议新表用 Parquet + DuckDB，理由不是“量大”，而是类型、分区、schema 演进和可复现。宽表（一人一行、units/items 塞 JSON）只用于机器学习特征，不作为统计口径表。

### 2.2 双时间轴（与 TFT-HARNESS-V1 §3.1 对齐）

所有新增事实行必须带两条时间：

| 轴 | 字段 | 本方案取值 |
|---|---|---|
| 事件时间 | `effective_at` / `game_datetime` / `update_time` / `rel_time` / `day` | 对局发生时间；处方作者更新时间；处方重发布到 19.2 的时间；聚合窗口日 |
| 知识时间 | `captured_at`、`src_sha256` | 我们首次/最近一次抓到该版本的时间；raw 文件哈希 |

PIT 三条硬规则沿用 V1：R1 as-of 上界、R2 patch 归属、R3 左删失。新增一条本地方案规则：

- **R4 处方版本规则**：`simulator_edition=16.24` 且 `rel_time >= 2026-12-16 05:00 CST` 才可标 `tft:19.2`；`create_edition=16.23` 的 5 套保留 `created_pre_patch=true`，但不能据此把内容判成 19.1。

### 2.3 键、别名与证据等级

- 实体键统一 `game:etype:sid`；TFT 前缀 `tft:`，不跨游戏 join。
- **阵容键建议用组合签名哈希**：`lineup_key = tft:l:<12hex(sha1(核心单位集合 + 羁绊档位 + 终局等级 + 主C))>`。源站 id 只作属性/桥接，不进主键。理由：详情 32 套与榜单 100 行是两套 id；按 id 建两套实体会让“同一阵容”永久分裂，按名称 join 又会重演 D29。若团队坚持源站 id 作 sid，则必须接受 detail/rank 两个实体集不可合并，二选一。
- 名称只作显示；别名只增不改；`augment` 名称不得作连接键（naming_standard）。
- 每张表带 `evidence_level`：
  - `measured`：逐局/逐单位可复算；
  - `official_editorial`：官方编辑处方（本方案 P0-2）；
  - `external_aggregate`：外部聚合（P1-5/外部强化）；
  - `mechanism` / `experience`：机制推演/经验，不落事实表，只进文本表。

### 2.4 与下游两条线的口径对齐

| 下游 | 必须守住的约定 | 违反后果 |
|---|---|---|
| 数据工程师 | 新表只增不改；raw 按 sha256 不可变；快照只读最新 `dt`；主键/别名按本文；不改现有 dim | 重演 D27/D28/D29；页面回归失败 |
| 量化研究员 | `official_editorial` 不得当实测；统计只用 `measured` 且过 n≥5,600 + ≥2 完整 patch；国服/韩服/JJC 不混算 | 把处方写成胜率；exploratory 冒充结论 |
| 攻略编辑 | 引用处方必须带来源与 `simulator_edition=16.24`；引用聚合必须带窗口日与分母口径 | 读者把编辑建议当官方统计 |

---

## 3. P0：没有它就不能做

> P0 判定标准：缺了它，对应攻略章节**没有任何结构化字段可用**，或继续用现有键/字段会**系统性算错**。P0 不包含“更准一点”的增强。

### P0-1 阵容主数据与源 ID 桥（修 D40）

**为什么是 P0：** `src/name_resolve.py:29` 把 `('tft','lineup')` 指向 `dim_v2/fact_tft_lineup.csv`，该文件不存在；`NameIndex.table()` 缺文件时返回空列表，TFT 阵容解析恒为 `not_found`（D40）。没有阵容主数据，P0-2 的处方无法挂到实体上，也无法和榜单/逐局对齐。

**表结构**

**表 1：`dim_tft_lineup`（阵容主数据）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `game` | VARCHAR(8) | 固定 `tft` |
| `lineup_key` | VARCHAR(64) | PK 组成；`tft:l:<12hex>`，正则 `^tft:l:[a-z0-9]{6,}$` |
| `lineup_name` | VARCHAR(120) | 显示名；可为空（榜单行无名称）；不进键 |
| `patch_id` | VARCHAR(16) | `tft:19.2`；PK 组成 |
| `level_final` | SMALLINT | 1–11；来源 `needLevel`/`final_level` |
| `level_early` | SMALLINT | 1–11，可空 |
| `level_mid` | SMALLINT | 1–11，可空 |
| `rhythm_tag` | VARCHAR(16) | `8级D牌/7级D牌/6级D牌/低费快D/稳健运营/unknown` |
| `quality_editorial` | VARCHAR(8) | SS/S/A/B/C；编辑评级，**不是 T0–T3 强度** |
| `source_id` | VARCHAR(32) | `gtimg_lineup_detail` / `mlol_lineup_rank` |
| `evidence_level` | VARCHAR(20) | `official_editorial` |
| `first_seen_at` | TIMESTAMPTZ | 首次抓取 |
| `last_seen_at` | TIMESTAMPTZ | 最近抓取 |
| `src_url` | VARCHAR(300) | 源地址 |
| `src_sha256` | CHAR(64) | 原始响应哈希 |
| `status` | VARCHAR(12) | `active/retired/unknown` |

PK：`(patch_id, lineup_key)`；分区：`patch_id`。

约束：
- `lineup_key` 不得包含名称、源站 id 或 `#` 复合键。
- 同一 `(source_id, source_lineup_id)` 只能映射一个 `lineup_key`（在 xwalk 中约束）。
- 100 行榜单按核心单位集合去重后只有 84 个唯一集合；`dim_tft_lineup` 必须按签名去重，不能 100 行直接入。

**表 2：`dim_tft_lineup_xwalk`（源 ID 桥）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK → `dim_tft_lineup` |
| `source_id` | VARCHAR(32) | `gtimg_lineup_detail` / `mlol_lineup_rank` |
| `source_lineup_id` | VARCHAR(80) | 详情数字 id 或榜单 `winlineup_<base64>` |
| `match_method` | VARCHAR(12) | `id / signature / manual / unmatched` |
| `confidence` | DECIMAL(4,3) | 0–1；`signature` 需写明阈值 |
| `note` | VARCHAR(200) | 人工判断理由 |

PK：`(patch_id, lineup_key, source_id, source_lineup_id)`。
约束：`match_method` 枚举；`unmatched` 也允许存在（13/32 详情不在榜内，不得强连）；禁止按 `lineup_name` 自动合并。

**表 3：`dim_tft_lineup_member`（阵容成员）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK |
| `member_kind` | VARCHAR(8) | `unit / trait` |
| `member_key` | VARCHAR(64) | `tft:u:*` / `tft:t:*` |
| `member_role` | VARCHAR(12) | `core / flex / carry / tank / support` |
| `stage` | VARCHAR(8) | `final / l6 / l8 / l9` |
| `ord` | SMALLINT | 稳定排序 |
| `source_id` | VARCHAR(32) | 来源 |

PK：`(patch_id, lineup_key, member_kind, member_key, stage)`。
约束：`member_key` 必须能解析到 dim；`core` 与 `flex` 必须显式，不能把 `hero_replace` 的替换单位混进 core；宠物/召唤物可入 member，但 `member_role` 不得标 `carry`（除非有官方 `is_carry_hero`）。

**来源与获取成本**

- 官方阵容详情：`https://game.gtimg.cn/images/lol/act/tftzlkauto/json/lineupJson/s19/6/lineup_detail_total.json`，1 次 GET、769 KB、32 套、无鉴权。
- 官方阵容榜：`https://mlol.qt.qq.com/go/exploit/proxy` 的 `tft_lineup_rank`，1 次 POST、100 行、无鉴权（会空/漂移）。
- 成本：低；主要成本在签名去重与 32 套人工 xwalk（11 套可自动、21 套需签名/人工）。

**依赖：** 无（但 P0-2 依赖它）。

**能改变哪类结论：**
- 修掉 D40 的“TFT 阵容解析恒为空”；攻略里“该阵容官方阵容库有卡”从不可查变为可查。
- 让“阵容”成为可连接实体，而不是页面上的显示字符串；后续处方、榜单、逐局都能挂到同一键。
- 不能改变任何强度/胜率结论；只解决实体层。

**验收：**
- 32 套详情 + 100 行榜单全部有 `lineup_key`；xwalk 32/32 有记录（允许 `unmatched`）；100 行去重后 84 个唯一集合。
- `name_resolve` 的 TFT lineup 映射不再静默空索引（改为读新表或显式报缺表）。
- 键格式检查覆盖新表；无名称/源 id 进主键。

---

### P0-2 官方阵容处方全量入模（节奏/站位/装备/强化/克制）

**为什么是 P0：** 这是目前**唯一**同时覆盖攻略四节的官方结构化源；当前只留 12 个文本列，坐标、搜牌三段、装备顺序、强化推荐、克制提示全部丢失。没有它，四节只能继续手写经验，无法查询、无法校验、无法复现。

**表结构**

**表 4：`fact_tft_lineup_guide`（阵容处方主表）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK |
| `source_id` | VARCHAR(32) | `gtimg_lineup_detail` |
| `need_level_early` | SMALLINT | 1–11 |
| `need_level_mid` | SMALLINT | 1–11 |
| `need_level_final` | SMALLINT | 1–11 |
| `early_round` | VARCHAR(4) | 形如 `2-3`；正则 `^[1-7]-[1-7]$` |
| `metaphase_round` | VARCHAR(4) | 形如 `4-3` |
| `rhythm_tag` | VARCHAR(16) | 与 `dim_tft_lineup` 一致 |
| `d_time_text` | TEXT | 搜牌节奏原文 |
| `early_info_text` | TEXT | 前期过渡原文 |
| `equipment_info_text` | TEXT | 装备优先级原文 |
| `location_info_text` | TEXT | 站位原文 |
| `enemy_info_text` | TEXT | 克制/环境提示原文；22/32 非空 |
| `hex_info_text` | TEXT | 强化选择提示原文；32/32 非空 |
| `equipment_order_raw` | VARCHAR(200) | 组件顺序原文 |
| `augment_recomm_raw` | VARCHAR(300) | 推荐强化原文 |
| `augment_replace_raw` | VARCHAR(300) | 替换强化原文 |
| `simulator_edition` | VARCHAR(8) | 必须 `16.24` |
| `edition` | VARCHAR(8) | 记录 `340` |
| `rel_time` | TIMESTAMPTZ | 处方重发布时间 |
| `update_time` | TIMESTAMPTZ | 作者更新时间 |
| `created_pre_patch` | BOOLEAN | `create_edition=16.23` 的 5 套置 true |
| `evidence_level` | VARCHAR(20) | `official_editorial` |
| `captured_at` | TIMESTAMPTZ | 知识时间 |
| `src_sha256` | CHAR(64) | 原始 JSON 哈希 |
| `schema_version` | SMALLINT | 契约版本 |

PK：`(patch_id, lineup_key, source_id, update_time)`；分区：`patch_id`。
约束：`simulator_edition='16.24'`；`rel_time >= 2026-12-16T05:00:00+08:00`；文本字段保留原文，不覆盖；若同一 `lineup_key` 出现新 `update_time`，新增一行而不是原地改。`guide_revision` 即本行 `update_time`；四张子表的 `guide_revision` 必须与主表一致，禁止把不同修订的子表混拼。

**表 5：`fact_tft_lineup_augment`（阵容→强化）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK |
| `source_id` | VARCHAR(32) | 来源 |
| `guide_revision` | TIMESTAMPTZ | 对应 `fact_tft_lineup_guide.update_time` |
| `kind` | VARCHAR(10) | `recommend / replace` |
| `rank` | SMALLINT | 1–5 |
| `augment_key` | VARCHAR(64) | FK → `dim_tft_augment` |
| `raw_api_name` | VARCHAR(80) | 原始 `DA_*` |
| `captured_at` | TIMESTAMPTZ | 知识时间 |

PK：`(patch_id, lineup_key, source_id, guide_revision, kind, rank)`。
约束：209/209 引用可解析；`rank` 不得跳号；`replace` 与 `recommend` 不得混池。

**表 6：`fact_tft_lineup_item_priority`（阵容→装备）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK |
| `source_id` | VARCHAR(32) | 来源 |
| `guide_revision` | TIMESTAMPTZ | 对应 `fact_tft_lineup_guide.update_time` |
| `scope` | VARCHAR(20) | `component_order / carry_main / carry_backup / unit_build` |
| `unit_key` | VARCHAR(64) | `unit_build` 时必填；其余可空 |
| `rank` | SMALLINT | 1–5 |
| `item_key` | VARCHAR(64) | FK → `dim_tft_item` |
| `raw_api_name` | VARCHAR(80) | 原始 `DA_*` |
| `captured_at` | TIMESTAMPTZ | 知识时间 |

PK：`(patch_id, lineup_key, source_id, guide_revision, scope, unit_key, rank)`；`unit_key` 为空时用 `-` 占位。
约束：1,238/1,238 引用可解析；`component_order` 只存组件，`carry_*` 只存成品/神器；`unit_build` 与 `fact_tft_lineup_board` 的装备必须逐项一致（同一来源）。

**表 7：`fact_tft_lineup_board`（阵容×阶段×棋盘格）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK |
| `source_id` | VARCHAR(32) | 来源 |
| `guide_revision` | TIMESTAMPTZ | 对应 `fact_tft_lineup_guide.update_time` |
| `stage_level` | SMALLINT | `6 / 8 / 9 / 0`（0=终局板） |
| `cell_row` | SMALLINT | 1–4 |
| `cell_col` | SMALLINT | 1–7 |
| `slot_kind` | VARCHAR(8) | `hero / pet / summon`；宠物来自 `chess_type=pet` |
| `unit_key` | VARCHAR(64) | 优先 `hero_id`，空则用 `chess_id`（36 个宠物槽） |
| `star` | SMALLINT | 1–4 |
| `equipment_keys` | VARCHAR(300) | JSON 数组，保持槽位顺序 |
| `is_carry` | BOOLEAN | 官方 `is_carry_hero`；每套 1 个 |
| `raw_hero_id` | VARCHAR(80) | 原始字段 |
| `raw_chess_id` | VARCHAR(80) | 宠物/特殊实体 |
| `captured_at` | TIMESTAMPTZ | 知识时间 |

PK：`(patch_id, lineup_key, source_id, guide_revision, stage_level, cell_row, cell_col)`。
约束：同一板面格唯一（实测 128 个板面 0 重复格）；`stage_level` 枚举；板面单位数 1–11；`slot_kind=pet` 默认不计入“前排人数”，需单列；`unit_key` 允许 2 个别名（`DA_Seraphine19_Indie→DA_SeraphineIndie19`、`DA_19_Ahri→DA_Ahri19`），别名表只进解析层，不改 dim。

**表 8：`fact_tft_lineup_search_rhythm`（阵容×搜牌段）**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `lineup_key` | VARCHAR(64) | FK |
| `source_id` | VARCHAR(32) | 来源 |
| `guide_revision` | TIMESTAMPTZ | 对应 `fact_tft_lineup_guide.update_time` |
| `phase_no` | SMALLINT | 1–3 |
| `phase_level` | SMALLINT | 推断 6/8/9；标 `inferred` |
| `seq` | SMALLINT | 段内顺序 |
| `unit_key` | VARCHAR(64) | FK → `dim_tft_unit` |
| `is_new` | BOOLEAN | 本段新增 |
| `board_match` | VARCHAR(8) | `exact / subset / none`（与对应阶段板面比对） |
| `captured_at` | TIMESTAMPTZ | 知识时间 |

PK：`(patch_id, lineup_key, source_id, guide_revision, phase_no, seq)`。
约束：`phase_no` 1–3；664/664 单位 id 可解析；`phase_level` 必须标来源（`inferred`），不得写成官方明示；`board_match` 记录 24/20/18 exact、28/26/26 subset 的实测口径。

**来源与获取成本**

- 同一份 `lineup_detail_total.json`，无需新增抓取；成本在解析 + 建 raw 缓存 + 人工确认 `line_tag` 语义。
- 关键契约：**先落 raw JSON（按 sha256 命名），再解析**；当前 `lineups_detail.py` 无 raw 缓存，必须补这一层，否则处方文本变更不可重放。

**依赖：** P0-1。

**能改变哪类结论：**

| 攻略节 | 现在 | 入模后 | 仍不能 |
|---|---|---|---|
| D 牌节奏 | “2-1 上 4…”经验表 | 官方 32 套的 `need_level_early/mid/final`、`early_round/metaphase_round`、`rhythm_tag`（100 行榜单：8级D牌 52 等）、三段搜牌目标 | 玩家实际几级搜、搜几次、每刷花多少金 |
| 强化选择 | 355 条维表，无法给选择建议 | 阵容→推荐/替换强化（209 引用，0 缺失）+ 强化描述/阶位 | 使用率、胜率、携带率、每局实际选择、阶段池 |
| 装备优先级 | 模型打分 + 先验 | 官方组件顺序（32/32）+ 主/备装备（32/32）+ 每单位三件（296 个三件套） | 合成顺序、实战收益、三件套分母 |
| 克制 | 纯机制/经验 | 22/32 套官方 `enemy_info` 文本可查 | 真实对位胜率、战斗配对 |
| 站位 | 纯文字/机制推演 | 128 个 4×7 板面、0 重复格；终局第 1 行 1–7 人（均值 3.81） | 实战站位、站位收益 |

**验收：**
- 32/32 处方主表；209/209 强化、1,238/1,238 装备、664/664 搜牌单位可解析；26 个单位别名有登记；四张子表 `guide_revision` 与主表逐行一致。
- 128 个板面坐标合法（行 1–4、列 1–7、无重复格）；36 个宠物槽正确标 `slot_kind=pet`。
- 三段搜牌与 l6/l8/l9 板面的 exact/subset 计数写入质量表；不把 `phase_level` 写成官方明示。
- 原文与结构化字段并存；任何解析失败保留原文并标 `parse_failed`，不丢弃。

---

### P0-3 对局终局事实与主键/语义纠偏

**为什么是 P0：** 现有快照把 `time_eliminated`、`players_eliminated`、`win`、`unit.rarity` 全丢了；单位/装备没有 slot 键，3.37% 的人有重复棋子、4.5% 的单位有同名装备，直接用 `(match, puuid, character_id)` 或 `(match, puuid, item)` 会撞键；`total_damage`/`players_eliminated` 恒 0 却可能被当有效字段。这不是“更准”，是“不算错”。

**表结构**

**表 9：`fact_tft_match`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `match_id` | VARCHAR(32) | PK；规范化数字 id（去 `KR_`） |
| `riot_match_id` | VARCHAR(40) | `metadata.match_id` 原值 |
| `info_match_id` | VARCHAR(40) | `info.matchId`（UUID） |
| `patch_id` | VARCHAR(16) | `tft:19.2` |
| `patch_inferred` | BOOLEAN | 实测 10,443/10,443 为 true |
| `patch_confidence` | VARCHAR(12) | `high / boundary / low` |
| `queue_id` | SMALLINT | 仅 1100 |
| `tft_game_type` | VARCHAR(12) | `standard`（语料内还有 pairs/pve，已被过滤） |
| `region` | VARCHAR(8) | `kr` |
| `set_number` | SMALLINT | 19 |
| `game_datetime` | TIMESTAMPTZ | 事件时间 |
| `game_length_sec` | DECIMAL(8,2) | 1,813–2,721 |
| `source_id` | VARCHAR(24) | `riot_match_v1` |
| `captured_at` | TIMESTAMPTZ | 知识时间 |
| `left_censored` | BOOLEAN | patch 起点边界 |

PK：`match_id`；分区：`patch_id`。
约束：`queue_id=1100`、`set_number=19`；`game_version` 只留原值，不参与 patch 判定（实测全为 `TFT Unreal Version ?.?.?.?`）。

**表 10：`fact_tft_participant`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `match_id` | VARCHAR(32) | PK 组成；FK |
| `puuid` | VARCHAR(80) | PK 组成；不存显示名 |
| `placement` | SMALLINT | 1–8；同一局唯一 |
| `level` | SMALLINT | 1–11 |
| `gold_left` | SMALLINT | 0–200 软上限；超出 `gold_outlier=true` |
| `gold_outlier` | BOOLEAN | 108 人 >100；最大 1,350 |
| `last_round` | SMALLINT | 1–50 |
| `time_eliminated` | DECIMAL(8,2) | 0–game_length；83,544/83,544 有值 |
| `win_top4` | BOOLEAN | 实测等于 `placement<=4`；字段名必须写 top4 |
| `total_damage_to_players` | INTEGER | 恒 0；仅留档 |
| `damage_unpopulated` | BOOLEAN | 恒 true |
| `players_eliminated` | SMALLINT | 恒 0；仅留档 |
| `elim_unpopulated` | BOOLEAN | 恒 true |
| `units_n` | SMALLINT | 0–14；69 人 0 单位 |
| `traits_n` | SMALLINT | 派生 |
| `comp_key` | VARCHAR(64) | 可空；P1-4 回填 |
| `quality_flags` | VARCHAR(200) | JSON/逗号串 |

PK：`(match_id, puuid)`；唯一：`(match_id, placement)`；分区：`patch_id`。
约束：`placement` 1–8；`level` 1–11；`time_eliminated <= game_length_sec`；`win_top4 = (placement<=4)`；`total_damage_to_players=0` 时 `damage_unpopulated=true`，不得进入任何均值/模型。

**表 11：`fact_tft_unit`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `match_id` | VARCHAR(32) | PK 组成 |
| `puuid` | VARCHAR(80) | PK 组成 |
| `unit_seq` | SMALLINT | PK 组成；match-v1 `units` 数组序号 |
| `character_id_raw` | VARCHAR(80) | 原始 `DA_*` |
| `unit_key` | VARCHAR(64) | 可空；经别名/桥接解析 |
| `star` | SMALLINT | 1–4（4 星实测 139 行） |
| `cost_rarity` | SMALLINT | 原始 `rarity` 0–9；0 多为召唤/非商店 |
| `is_shop` | BOOLEAN | 由 dim `is_shop` 派生；可空 |
| `item_n` | SMALLINT | 0–3 |
| `quality_flags` | VARCHAR(200) | 解析失败/未知单位 |

PK：`(match_id, puuid, unit_seq)`；分区：`patch_id`。
约束：`unit_seq` **只用于唯一化，不是棋盘坐标**；允许同一 `character_id` 重复（实测 2,813/83,475 人，3.37%）；`star` 1–4（4 星 139 行不得丢）；`cost_rarity` 不得当星级。

**表 12：`fact_tft_unit_item`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `match_id` | VARCHAR(32) | PK 组成 |
| `puuid` | VARCHAR(80) | PK 组成 |
| `unit_seq` | SMALLINT | PK 组成 |
| `item_slot` | SMALLINT | PK 组成；1–3；保持 `itemNames` 顺序 |
| `item_key` | VARCHAR(64) | FK → `dim_tft_item` |
| `raw_item_id` | VARCHAR(80) | 原始 `DA_*` |
| `is_component` | BOOLEAN | 组件/成品；终局可带组件 |

PK：`(match_id, puuid, unit_seq, item_slot)`；分区：`patch_id`。
约束：同一单位同名装备可出现两次（实测 31,347 个单位，4.5%），因此不能用 `(match,puuid,item_key)` 作主键；`item_slot` 是装备栏顺序，**不是合成顺序**。

**表 13：`fact_tft_trait`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `match_id` | VARCHAR(32) | PK 组成 |
| `puuid` | VARCHAR(80) | PK 组成 |
| `trait_key` | VARCHAR(64) | PK 组成；FK |
| `num_units` | SMALLINT | 0–15 |
| `tier_current` | SMALLINT | 当前档位 |
| `style` | SMALLINT | 原始 style |

PK：`(match_id, puuid, trait_key)`；分区：`patch_id`。

**来源与获取成本**

- 全部来自现有 `raw/matches.json`；零新增抓取；只需重解析。
- 成本：低；主要成本在回归（现有页面/指标依赖旧 CSV 列名，需并存视图，不能直接换表）。

**依赖：** 无（可与 P0-1 并行）；P1-4 依赖它。

**能改变哪类结论：**
- 修正 `win=前四` 的语义误读；防止把“前四率”写成“吃鸡率”。
- `total_damage`/`players_eliminated` 恒 0 被识别并隔离，避免“伤害转化/击杀参与”类伪指标。
- `gold_left` 极值（1,350）不再污染均值；4.27% 的 `units>level` 不再被误当异常删掉（其中包含召唤物/特殊）。
- `time_eliminated` 可用于“快慢局/淘汰时点”描述；它与名次单调，**不能当独立结果或解释变量**。
- 单位/装备 slot 键让 3.37%/4.5% 的重复不再撞键；`unit_seq` 明确“非站位”。

**验收：**
- 10,443 局 / 83,544 人；`placement` 每局唯一；`time_eliminated` 100% 覆盖且 ≤ game_length。
- `win_top4 = placement<=4` 100% 成立；`total_damage=0` 100% 标 `damage_unpopulated`；`gold_outlier` 108 人。
- 2,813 个重复棋子、31,347 个重复装备单位全部靠 `unit_seq`/`item_slot` 唯一化；4 星 139 行保留；零丢行。
- 旧快照保留，新增事实表并存；页面回归通过。

---

## 4. P1：显著提升，但不是阻断

### P1-1 官方 19.2 棋子基础属性与技能文本

**表：`dim_tft_unit_stat` + `dim_tft_unit_skill`**

| 表 | 关键字段 | 类型/约束 |
|---|---|---|
| `dim_tft_unit_stat` | `patch_id, unit_key, star, hp, ad, armor, mr, attack_speed, attack_range, mana, start_mana, crit, crit_damage, source_id, captured_at, src_sha256` | PK `(patch_id, unit_key, star)`；star 1–4；数值 >0（特殊单位 0 另标） |
| `dim_tft_unit_skill` | `patch_id, unit_key, skill_name, skill_type, skill_text, damage_type, ratios_text, source_id, captured_at` | PK `(patch_id, unit_key)`；`damage_type ∈ magic/physical/true/mixed/unknown` |

**来源：** `chess.js` 16.24（2026-12-15 15:49），102 单位；`lifeData/attackData` 给星级缩放，`skillIntroduce/skillDetail` 给技能文本，`crit_damage=140`。

**实测：**
- 与 wiki 19.1 基础属性匹配 91/94；仅 19 个数值单元不同（Ahri AS 0.85→0.80、Alistar AR/MR 60→65、Aphelios AD 60→65、DrMundo AR/MR 60→65、Mel AS 0.75→0.80、MissFortune AD 80→85/AS 0.80→0.85、Senna AS 0.70→0.75、Alune 起始法力 0→20、Varus 法力 70→65 等；另含 4 个非商店/占位单位 hp 1000→0 与 Amumu 隔离项，不计入商店单位口径）；3 个未匹配（Akali K/DA、Nunu、Seraphine 别名）。
- 技能文本伤害类型：魔法 55、物理 37、真实 2（关键词出现次数，可有重叠）；去重后覆盖 90/102 个单位；对比现有“94 个技能只有 14 个明确写类型”。
- `recEquip` 102/102 为空，**不可用**。

**成本：** 1 次 GET，无鉴权；低。
**依赖：** P0-1 的 unit 键。
**改变哪类结论：** 装备模型的 EHP/DPS 基线从 19.1 wiki 换成 19.2 官方；技能伤害类型覆盖从 14/94 提到 90/102（约 88%）；暴击基础伤害冲突可用官方 140 作第三源（仍需标源，不裁决全部冲突）。仍不能给“技能基础值/AP 系数分离”（D21 未解）。

### P1-2 装备效果结构化

**表：`dim_tft_item_effect`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `item_key` | VARCHAR(64) | PK 组成；FK |
| `effect_code` | VARCHAR(32) | 枚举：`antiheal/armor_shred/magic_shred/shield/stun/mana/crit/omnivamp/damage_amp/...` |
| `value_text` | VARCHAR(120) | 原文数值 |
| `condition` | VARCHAR(200) | 触发条件 |
| `target` | VARCHAR(40) | `self/ally/enemy/team` |
| `source_text` | TEXT | `equip.js effect` / wiki passive 原文 |
| `confidence` | DECIMAL(4,3) | 人工编码置信度 |
| `source_id` | VARCHAR(32) | `gtimg_equip` / `wiki_item` |

PK：`(patch_id, item_key, effect_code)`；分区：`patch_id`。
**来源：** `equip.js` 16.24 172 件 `effect/keywords/type` + `store/wiki/item_cache/*.json` 的 `passive`。
**实测：** 172 件官方 effect 全部有文本；现有 item_model 记 143/145 无字典，说明效果词表是缺口。
**成本：** 中；172 件人工归类，需要二次复核。
**依赖：** P0-1 的 item 键。
**改变哪类结论：** 减疗 q、破甲 p 从“方向性判据”变成“可按效果标签筛选”；装备优先级的组合层可排除无增益通道；仍不能给实战效应量（无对局反事实）。

### P1-3 羁绊 breakpoint

**表：`dim_tft_trait_breakpoint`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `trait_key` | VARCHAR(64) | PK 组成 |
| `breakpoint` | SMALLINT | 2/3/4/5/6/7… |
| `style` | SMALLINT | 档位色/等级 |
| `description` | TEXT | 该档效果原文 |
| `source_id` | VARCHAR(32) | `gtimg_race/job` |

PK：`(patch_id, trait_key, breakpoint)`。
**来源：** `race.js` 35 + `job.js` 14（合计 49），`level` 字典的键即 breakpoint（如 摇滚恶魔 3/4/5/7）。
**成本：** 低；2 个 GET。
**依赖：** P0-1 的 trait 键。
**改变哪类结论：** 阵容签名可用“羁绊档位”而不是原始人数；前排/羁绊成型判断可校验；仍不能替代逐局羁绊的实际档位（P0-3 已有 `tier_current`）。

### P1-4 同局阵容构成与暴露度

**表：`bridge_tft_match_lineup` + `fact_tft_lobby_comp`**

| 表 | 关键字段 | 约束 |
|---|---|---|
| `bridge_tft_match_lineup` | `match_id, puuid, lineup_key, match_method, confidence, candidate_n` | PK `(match_id, puuid)`；每参与者一条主映射；`match_method ∈ official_exact/official_coverage/cluster/unmapped` |
| `fact_tft_lobby_comp` | `match_id, lineup_key, player_count, share, patch_id` | PK `(match_id, lineup_key)`；`player_count` 1–8；`share=player_count/8` |

**来源：** match-v1 终局单位 + 官方阵容签名（P0-1/P0-3）。
**实测覆盖：** 抽样 4,800 人，1,694 人（35.3%）能被至少一个官方阵容核心单位集合完全包含；其余 64.7% 需聚类或标 `unmapped`。100 行榜单去重后 84 个核心集合，32 套详情卡。
**成本：** 中；归属规则/阈值需要预注册，不能事后调参。
**依赖：** P0-3 + P0-1。
**改变哪类结论：** 可描述“同局有几个 X 阵容/某阵容的暴露度”，做描述性克制暴露；**不能**做“A 打 B 的胜率”，因为 match-v1 没有战斗配对。不得把 lobby 相关写成对位因果。

### P1-5 官方聚合阵容/装备统计

**表：`fact_tft_lineup_stats` + `fact_tft_item_combo_stats`**

| 表 | 关键字段 | 约束 |
|---|---|---|
| `fact_tft_lineup_stats` | `patch_id, lineup_key, day, tier_bucket, source_id, avg_rank, comp_rate, final_level, top1_cnt, top4_cnt, captured_at, quality_flags` | PK `(patch_id, lineup_key, day, tier_bucket, source_id, captured_at)`；`avg_rank` 必须 [1,8]；计数只展示 |
| `fact_tft_item_combo_stats` | `patch_id, item_combo_key, day, tier_bucket, source_id, avg_rank, build_rate, captured_at, quality_flags` | PK `(patch_id, item_combo_key, day, tier_bucket, source_id, captured_at)` |

**来源：** 国服官方代理（`tft_lineup_rank/tft_equip_rank/tft_two_equip_rank/tft_three_equip_rank`）。
**实测风险：** 当前 `total=2,278`；`_gate.json` 44/100 计数不自洽、4/100 `avg_rank` 越界；`total` 是平台分母，不能算率（D2/D3）。
**成本：** 低但易空/易漂；需要 `_meta` 的 STALE 逻辑（D19）。
**依赖：** P0-1。
**改变哪类结论：** 提供“官方聚合同方向”的弱佐证；不能替代逐局，不能出统计结论。

### P1-6 强化文本/元数据补全

**表：`dim_tft_augment_text`**

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `patch_id` | VARCHAR(16) | PK 组成 |
| `augment_key` | VARCHAR(64) | PK 组成 |
| `tier_raw` | SMALLINT | 1/2/3（银/金/彩）；现有 `tier` 已入 |
| `description` | TEXT | 官方 `description` |
| `stage_pool` | VARCHAR(40) | **NULL/不可得**；字段保留但必须标 `source=none` |
| `fettered_trait_key` | VARCHAR(64) | **NULL**（实测 355/355 为空） |
| `hero_unit_key` | VARCHAR(64) | **NULL**（实测 355/355 为空） |
| `source_id` | VARCHAR(32) | `gtimg_hex` |

PK：`(patch_id, augment_key)`。
**实测：** 355 条；type 1/2/3 = 97/140/118；`fetterId/hero_EN_name` 全空；`tft_augment_rank` 101 受限。
**成本：** 低；1 个 GET。
**依赖：** P0-1 的 augment 键。
**改变哪类结论：** 能给强化描述/阶位；**不能**给是否英雄强化（官方 `hero_enhancement_type` 355/355=0，`is_hero_augment` 现有表也全 0）、阶段池、使用率、胜率、携带率。

**可选：公开站聚合强化统计（未验证）**
若逐站实测发现某站提供“patch × 段位 × 强化”的聚合（当前 dakgg 批量端点不含，D25），可建 `fact_tft_augment_agg(patch_id, augment_key, day, tier_bucket, source_id, games, pick_rate, avg_placement, captured_at)`，PK 含 `captured_at`；只能标 `external_aggregate`，不能与逐局 join，不能当官方数据。未实测前不列入 P1 主线。

---

## 5. P2：高成本抽样，只做小样本

> P2 的共同前提：P0/P1 已稳定；P2 数据只进独立 `sample_id` 表，不与全量事实混算；报告必须写样本量、录制/标注方法、账号段位与选择偏差。

### P2-1 逐回合 telemetry（等级/金币/血量/商店）

**表：`fact_tft_round_telemetry`**

| 字段 | 类型 | 说明 |
|---|---|---|
| `sample_id` | VARCHAR(32) | PK 组成 |
| `match_ref` | VARCHAR(32) | 可空；能对上 match-v1 时填 |
| `puuid_ref` | VARCHAR(80) | 可空 |
| `round_no` | SMALLINT | 1–50 |
| `stage` | VARCHAR(4) | 如 `4-1` |
| `level` | SMALLINT | 1–11 |
| `gold` | SMALLINT | 0–200 |
| `hp` | SMALLINT | 0–100（校准后） |
| `shop_units` | VARCHAR(300) | JSON；每刷 5 格 |
| `actions` | VARCHAR(300) | JSON；买/卖/刷/升级/站位 |
| `capture_method` | VARCHAR(20) | `screen_recording/OCR/manual` |
| `annotator` | VARCHAR(40) | 标注人 |
| `confidence` | DECIMAL(4,3) | 0–1 |
| `captured_at` | TIMESTAMPTZ | 知识时间 |

PK：`(sample_id, round_no)`。
**来源：** 录屏 + OCR/人工；1080P 血条刻度未校准（团队既有待办）。
**成本：** 高；按局人工，样本量受账号与标注限制。
**依赖：** P0/P1 稳定。
**改变哪类结论：** 可观察“实际几级搜/金币曲线/血量阈值”；只能小样本描述，不能替代 5,600 局门槛。

### P2-2 实战站位坐标

**表：`fact_tft_board_position_observed`**

| 字段 | 类型 | 说明 |
|---|---|---|
| `sample_id` | VARCHAR(32) | PK 组成 |
| `round_no` | SMALLINT | PK 组成 |
| `puuid_ref` | VARCHAR(80) | PK 组成 |
| `cell_row` | SMALLINT | 1–4 |
| `cell_col` | SMALLINT | 1–7 |
| `unit_key` | VARCHAR(64) | 解析后 |
| `star` | SMALLINT | 1–4 |
| `items` | VARCHAR(120) | JSON |
| `capture_method` | VARCHAR(20) | `screen_recording/CV/manual` |
| `confidence` | DECIMAL(4,3) | 0–1 |

PK：`(sample_id, round_no, puuid_ref, cell_row, cell_col)`。
**来源：** 录屏 + 图像/CV/人工；需先完成 1080P 血条与棋盘格标定。
**成本：** 高。
**改变哪类结论：** 可从“官方处方站位”走到“小样本实战站位”；仍不能给站位收益的统计结论。

### P2-3 逐局强化小样本补录

**表：`fact_tft_participant_augment_observed`**

| 字段 | 类型 | 说明 |
|---|---|---|
| `sample_id` | VARCHAR(32) | PK 组成 |
| `match_ref` | VARCHAR(32) | 可空 |
| `puuid_ref` | VARCHAR(80) | PK 组成 |
| `augment_slot` | SMALLINT | 1–3 |
| `augment_key` | VARCHAR(64) | FK |
| `evidence_source` | VARCHAR(24) | `client_screenshot/public_match_page` |
| `confidence` | DECIMAL(4,3) | 0–1 |
| `captured_at` | TIMESTAMPTZ | 知识时间 |

PK：`(sample_id, puuid_ref, augment_slot)`。
**来源：** 客户端对局历史/公开对局页截图；需实测是否存在稳定展示、是否覆盖韩服账号。
**成本：** 中高；来源杂、样本小。
**改变哪类结论：** 可做“小样本强化携带”描述；不能替代全量使用率/胜率。

---

## 6. 明确不可得

> 这些不是“P2 以后再做”，而是**公开源里没有**。可以建空表带 `source=none` 标记，但不能出数。

| # | 拿不到的东西 | 原因 | 现有替代 | 结论上限 |
|---|---|---|---|---|
| 1 | 逐回合金币/等级/血量/商店刷新 | match-v1 无 timeline；官方无逐局接口 | 终局 `level/gold/last_round/time_eliminated`；P2 录屏 | 横截面/小样本，不是轨迹 |
| 2 | 逐局强化（每局实际 3 个） | match-v1 0/83,544；`tft_augment_rank` 101 受限 | P0-2 官方推荐/替换；P2 截图 | 处方/小样本，不是使用率/胜率 |
| 3 | 每强化阶段池 | `hex.js` 无 `stage_pool` 字段 | 只有阶位 1/2/3 | 不可得 |
| 4 | 战斗配对/真实对位胜率 | match-v1 不记录谁打谁；无 lobby 配对 | P1-4 同局构成暴露；机制推演 | 相关性/机制，不是对位胜率 |
| 5 | 实战站位坐标 | match-v1 无坐标；`units` 顺序非站位 | P0-2 官方处方坐标；P2 录屏 | 处方/小样本，不是实战收益 |
| 6 | 装备合成顺序 | 只给终局三件；`itemNames` 是装备栏顺序 | P0-2 `equipment_order` 组件优先级 | 处方，不是逐局顺序 |
| 7 | 商店概率/实际 D 牌结果 | 无商店日志 | 公开概率表 + 官方搜牌段 | 机制/处方，不是实际结果 |
| 8 | 玩家买/卖/站位调整操作序列 | 无操作日志 | 无 | 不可得 |
| 9 | 国服逐局 | 国服只有聚合；无对局 ID/玩家维度 | 国服六榜（聚合） | 聚合，不能与韩服混算 |
| 10 | JJC 逐局 | 只有外部聚合（dataj）；`sampleCount` 是人次 | JJC 聚合（D39） | 聚合/时间窗弱佐证 |
| 11 | 隐藏 MMR/对手强度 | 无接口 | 段位/分段代理 | 代理，不是真实强度 |
| 12 | 伤害总量/击杀参与 | `total_damage_to_players`、`players_eliminated` 恒 0 | 无 | 不可用 |
| 13 | 真实 HP 绝对值 | match-v1 无 HP；只有名次/淘汰时间 | `time_eliminated` + 名次 | 序数/时点，不是血量 |

---

## 7. 数据契约、版本与幂等

### 7.1 每张新增表必带字段

| 字段 | 类型 | 用途 |
|---|---|---|
| `patch_id` | VARCHAR(16) | 版本归属；`tft:19.2` |
| `source_id` | VARCHAR(32) | `riot_match_v1/gtimg_lineup_detail/mlol_lineup_rank/gtimg_chess/...` |
| `src_url` | VARCHAR(300) | 可追溯 |
| `src_sha256` | CHAR(64) | 原始响应/文件哈希 |
| `captured_at` | TIMESTAMPTZ | 知识时间；as-of 查询 |
| `effective_at` / `game_datetime` / `update_time` / `day` | TIMESTAMPTZ/DATE | 事件时间 |
| `left_censored` | BOOLEAN | patch 起点/首日 |
| `evidence_level` | VARCHAR(20) | `measured/official_editorial/external_aggregate` |
| `schema_version` | SMALLINT | 契约版本 |
| `quality_flags` | VARCHAR(200) | 解析失败/值域/口径告警 |

### 7.2 版本映射

| 数据 | 版本证据 | 映射 | 备注 |
|---|---|---|---|
| match-v1 | `game_version` 全为 `TFT Unreal Version ?.?.?.?` | 按 `game_datetime` 推断 `tft:19.2` | `patch_inferred=true`；19.2 起点 2026-12-16 05:00 CST |
| 官方阵容详情 | `edition=340`、`simulator_edition=16.24`、`rel_time=2026-12-16 11:22` | `tft:19.2` | 5 套 `create_edition=16.23` 标 `created_pre_patch=true` |
| 官方六榜 | `version=19.2.6144448` | `tft:19.2` | 窗口日 `day`；空/全 0 不覆盖（D19） |
| 官方 js | `version=16.24`、`time=2026-12-15` | `tft:19.2` | 与客户端版本映射需登记 |
| JJC | `19.19.3` | `jjc:19.19.3` | 独立库；不跨线 join |

### 7.3 分区、增量与幂等

- **分区：** 事实表按 `patch_id` + `dt`（抓取日）；聚合表再加 `tier_bucket/region`；raw 按 `source_id/sha256`。
- **幂等：** 以主键 upsert；同一主键内容变化时新增 `captured_at` 行（处方文本/统计窗口），不原地覆盖；旧行保留供 as-of。
- **增量：** 
  - match-v1：按 `match_id` 增量，已有 raw 跳过；快照只读最新 `dt`（D28）。
  - 阵容详情：单文件 32 套，按 `(id, update_time, sha256)` diff；新 `update_time` 才写新行。
  - 官方六榜：按日抓取；空数组/`total_games=0` 不覆盖（D19）。
- **去重：** match_id 规范化（D29）；阵容按签名去重（100→84）；同一 `(match,puuid)` 只保留一条主阵容映射。

### 7.4 质量闸门（建议直接进 `validate_schemas.py`/`alias_check.py`）

| 闸门 | 规则 | 失败动作 |
|---|---|---|
| 键格式 | `tft:l:* / tft:u:* / tft:i:* / tft:a:*`；无名称/# | 拒收 |
| 阵容去重 | 签名唯一；100 行榜单→84 个集合 | 报警 |
| 坐标 | 行 1–4、列 1–7、同板面不重复 | 拒收该板面 |
| 板面大小 | 1–11；宠物单列 | 报警 |
| 等级 | 1–11；`need_level_*` 同域 | 拒收 |
| 回合 | `^\d-\d$`；`last_round` 1–50 | 拒收 |
| 棋子解析 | 26 个别名登记；解析失败保留原文 | 报警/不丢行 |
| 装备/强化解析 | 1,238/209 引用 100% 命中 | 拒收该行 |
| 搜牌段 | `phase_no 1–3`；`phase_level` 标 inferred | 报警 |
| 值域 | `gold_left>200` 标 outlier；`total_damage=0` 标 unpopulated | 不参与均值 |
| 语义 | `win_top4=placement<=4`；`unit_seq` 非坐标 | 拒收/报警 |
| 版本 | `simulator_edition=16.24`；`rel_time>=2026-12-16 05:00` | 拒收 |

### 7.5 研究数据与生产数据一致性

- 攻略/报告只读 `dim_*`/`fact_*` 的只读视图；不在页面脚本里做名称 join。
- `evidence_level` 必须随行传播到报告；`official_editorial` 不得显示成“实测”。
- 发布层不落键（现状 17 页 0 键引用）；新表也不应在 HTML 里暴露内部键。
- 研究复现：raw → staging → fact 的每一步都有 sha256/ledger；两次跑结果哈希一致。

---

## 8. 落地顺序与依赖

```
官方阵容详情(32) ──> P0-1 dim_tft_lineup/xwalk/member ──> P0-2 guide/augment/item/board/search
官方阵容榜(100)  ──┘                                      │
                                                           ├─> P1-5 聚合统计（弱佐证）
match-v1(raw) ──> P0-3 fact_match/participant/unit/item ──┼─> P1-4 同局阵容暴露
                                                           │
官方 js(chess/equip/race/job/hex) ──> P1-1/P1-2/P1-3/P1-6（可与 P0 并行）
                                                           │
                                                           └─> P2 录屏抽样（最后）
```

**建议顺序：**

1. **P0-1**（先建阵容主数据与 xwalk，修 D40；否则 P0-2 无处挂）。
2. **P0-3**（与 P0-1 并行；先把对局事实的键/语义/值域纠正，避免后续所有分析踩坑）。
3. **P0-2**（同一份详情 JSON，先建 raw 缓存，再一次解析出 guide/augment/item/board/search 五张表；先文本/标签，后坐标/搜牌）。
4. **P1-1/P1-3**（官方 js 低成本的属性/技能/breakpoint，先替掉 19.1 基线）。
5. **P1-2**（装备效果人工编码，放最后做，因为最费人力）。
6. **P1-4/P1-5/P1-6**（同局归属、聚合统计、强化文本；均为弱佐证/描述层）。
7. **P2**（只在 P0/P1 稳定后做小样本录屏）。

**每阶段停止条件：**
- P0-1：32 套 + 100 行全部有键；xwalk 32/32；D40 不再空索引。
- P0-3：10,443 局零丢行；重复键全部唯一化；值域闸门通过。
- P0-2：五张表全部可解析；坐标/搜牌/装备/强化验收通过。
- P1：新表与旧快照并存，回归通过；报告标注 `evidence_level`。
- P2：样本量、标注一致性、选择偏差写进报告；不做全量外推。

---

## 9. 证据索引

**本次只读实测（2026-12-20）：**

- 语料/快照：`store/snapshots/dt=2026-12-17/{matches,participants,units,traits}.csv`、`validation.json`、`filter.json`
  - 10,443 局 / 83,544 人 / 700,945 单位 / 849,716 羁绊；C1–C6；C5 warn。
- 字段语义：`raw/matches.json` 逐参与者核对
  - `total_damage_to_players` 0/83,544；`players_eliminated` 0/83,544；`win=true` 恰好名次 1–4；`time_eliminated` 83,544/83,544；`gold_left` >100 108 人、max 1,350。
- 官方阵容详情：`https://game.gtimg.cn/images/lol/act/tftzlkauto/json/lineupJson/s19/6/lineup_detail_total.json`（769 KB，32 套）
  - `edition=340`、`simulator_edition=16.24` 32/32、`rel_time=2026-12-16 11:22:37` 32/32；`search_card_rhythm` 3 段；`hero_location_l6/l8/l9` 128 板面；坐标 1–4/1–7、0 重复格；装备 1,238 引用 0 缺失；强化 209 引用 0 缺失；单位 979 引用 26 需别名；`enemy_info` 22/32；`hero_replace` 18/32。
- 官方阵容榜：`store/official/tft_lineup_rank.csv`、`_gate.json`
  - 100 行 / 84 唯一核心集合；`lineup_tag` 52/23/13/7/5；`total=2,278`；44/100 计数不自洽；4/100 avg_rank 越界；详情 id 与榜单 id 0 重叠；11/32 单位集完全相等。
- 官方 js（2026-12-20 只读抓取）：
  - `chess.js` 16.24：102 单位；`lifeData/attackData`；技能文本魔法 55/物理 37/真实 2；`recEquip` 0/102。
  - `equip.js` 16.24：172 件；`effect/keywords/type`。
  - `hex.js` 16.24：355 条；type 97/140/118；`fetterId`/`hero_EN_name` 全空；`hero_enhancement_type` 全 0。
  - `race.js` 35 + `job.js` 14 = 49；`level` 字典给 breakpoint。
- 官方强化榜：`mlol` 代理 `tft_augment_rank` → `{"result":101,"msg":"访问受限"}`（2026-12-20 实测）。
- 现有偏差：`D1–D4`（榜单值域/分母/计数/去重）、`D19`（空响应）、`D25`（dakgg 字段缺失）、`D28`（快照重复计数）、`D29`（跨源主键）、`D33`（augments 缺失）、`D39`（JJC sampleCount 人次）、`D40`（TFT 阵容表死引用）。
- 现有文档：`docs/TFT-HARNESS-V1.md` §3.1–3.4（PIT/事实表）、`docs/naming_standard.md`（键/别名）、`docs/decision_guide.md`（四节与 U1–U18）、`docs/item_model.md`（装备模型与污染项）、`docs/dual_game_diff.md`（跨线隔离）。

**未验证/需人工确认：**
- `line_tag` 数字码（1/2/3/6/8）的官方语义；本方案不猜，节奏标签用榜单 `lineup_tag` 文本。
- `search_card_rhythm` 三段与 6/8/9 级的对应是实测结构关系，不是官方字段说明；落表时 `phase_level` 必须标 `inferred`。
- 客户端/公开对局页是否能稳定看到逐局强化，需实测后再决定 P2-3 是否可行。
- 1080P 血条刻度未校准；P2-1/P2-2 依赖该项。
