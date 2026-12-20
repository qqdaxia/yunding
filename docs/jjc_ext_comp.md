# JJC 外部聚合层 `fact_jjc_ext_comp`（dataj.cc）

## 0. 结论（先行）

`store/dim_v2/fact_jjc_ext_comp.csv` 是 **dataj.cc 的 JJC 外部聚合快照独立层**，33 行，一行 = 一个阵容在一个快照时点的聚合指标。

- 它是**外部聚合**，**不是官方数据**；
- `sampleCount` 是**人次**，不是对局数；
- 站点标签 `19.2` 与官方 `19.19.3` 的**映射未证实**；
- **不得与官方胜率/官方口径混用，不得进入推荐层**。

四条边界同时写死在表列（`semantics / count_unit / version_mapping / official_equivalent / recommendation_eligible`）与本文件 §4，任何下游读取都能直接判出用途。

## 1. 为什么是 fact 而不是 dim

本层每行带 `sample_count / avg_placement / top4_rate / pick_rate` 等随快照变化的度量，粒度是 **(game, version_label, comp_id, snapshot_time)**，属于快照事实表，故按粒度命名为 `fact_jjc_ext_comp.csv`（任务允许 `dim` 或 `fact` 二选一）。它不修改、不替代任何 `dim_jjc_*`。

## 2. 来源与可核指纹

| 项 | 值 |
|---|---|
| 上游原始快照 | `raw/dataj/2026-12-20T0701_jjc_19.2.csv` |
| 原始快照 sha256 | `b1e6a84d8000fe9857646361f5e06afd7e37743587998c81595f49105fb142f9`（10,224 B） |
| 已派生中间表 | `store/ext/dataj_jjc_comp.csv`（builder 会逐行对拍，防止两套口径分叉） |
| 快照时间 | `2026-12-20T07:01:14+08:00` |
| 版本标签 | `19.2`（站点自报） |
| 站点总量 | `gamesAnalyzed=68,799`（局数，不按阵容拆分）、`playersAnalyzed=8,603` |
| 口径核实 | [dataj_version_check.md](../state/dataj_version_check.md) |

> 任务描述里的输入字段（含 `dist_json`）与 `raw/dataj/2026-12-20T0701_jjc_19.2.csv` 表头一致；`store/ext/dataj_jjc_comp.csv` 是已派生的精简表，**不含 `dist_json`**。因此 builder 以 raw 为权威源取分布与 `pickRate`，并把 ext 当对拍对象（33/33 对齐后才落表）。

## 3. 表结构

`store/dim_v2/fact_jjc_ext_comp.csv`，33 行 + 表头，UTF-8。

| 列 | 含义 |
|---|---|
| `game` | 恒为 `jjc` |
| `source` | 恒为 `dataj` |
| `version_label` | 站点自报版本段，`19.2`；**非官方版本号** |
| `comp_id` | 站点阵容 id（整数，快照内唯一） |
| `name` | 站点阵容名（原样，不做别名归一） |
| `sample_count` | 站点 `sampleCount`，单位**人次**（玩家-局-阵容记录） |
| `games_lower_bound` | `ceil(sample_count / 8)`，涉及对局数下限 |
| `games_upper_bound` | `= sample_count`，涉及对局数上限（一局最多 8 人同阵容） |
| `avg_placement` | 站点显示值（2 位小数，原样落表） |
| `top4_rate` | 站点显示值（百分数，2 位小数，原样落表） |
| `pick_rate` | 站点显示值（原样落表；其分母口径未证实，不外推） |
| `tier` | 站点档位；样本过小的 2 行为空（comp 142 / 127，各 7 人次） |
| `snapshot_time` | 快照时间，带 `+08:00` |
| `semantics` | 恒为 `external_aggregate` |
| `count_unit` | 恒为 `player_seats`（人次） |
| `version_mapping` | 恒为 `unverified` |
| `official_equivalent` | 恒为 `false` |
| `recommendation_eligible` | 恒为 `false` |

规模：Σ`sample_count` = 63,803 人次；Σ`games_lower_bound` = 7,991 局；单阵容 `ceil(S/8)` 下限最高为 `153 爵士天使` 1,409 局（11,272 人次；分布紧下界 1,550）。

## 4. 写死的使用边界

1. **版本映射未证实。** 站点有 4 个版本段（19.1 / 19.1 (12/08) / 19.1a / 19.2），官方 mode19 只有 3 版（19.19.1/2/3），段界不是补丁界；仅能确认 19.2 段时间窗（2026-12-17 09:00 CST 起）落在 19.19.3 生效期内，且段首约 6 h（至 12-17 14:57 CST）是否已换版无字段可证。**只能写「时间窗内的外部聚合」，不得写「官方 19.19.3 数据」。**
2. **`sample_count` 是人次，不是对局数。** 33 套合计 63,803 = 0.927 × `gamesAnalyzed`(68,799)；若当局数读，33 套合计不足 1 局/局，而每局 8 个座位，算术上不成立。对局数只给区间 `[ceil(S/8), S]`。
3. **不得当官方 19.19.3、不得与官方胜率混用。** 两套版本编号、分母、统计窗口都不同；本层不参与官方榜对拍，也不参与判级。
4. **不得进推荐层。** 本层不进入 `dim_jjc_*`、不进 F0–F3 推荐层、不进发布链；仅作方向性弱佐证。

补充：**不重算 CI。** 样本单位是人次，不是独立对局观测，任何区间都无效；表中无 `ci_*` 字段，check 也会断言 CI 字段数为 0。

样本门槛：按 `ceil(S/8)` 下限最高 1,409 局（爵士天使），但下限不是上限。三态：**29 套可证低于 5,600；4 套（153 爵士天使 / 156 赌艾希 / 126 6护卫 / 138 五杀摇滚）区间覆盖 5,600、不可判定；0 套可证达标**。4 套的 `ceil(S/8)` 下界分别为 1,409 / 1,222 / 1,167 / 830，分布紧下界分别为 1,550 / 1,485 / 1,488 / 1,089；最大紧下界 1,550（爵士天使）。本层不足以支撑任何达门槛结论；`recommendation_eligible=false` 不变。

## 5. 构建与校验

```bash
python3 src/build_jjc_ext_comp.py   # raw + ext 对拍 → 覆盖写 store/dim_v2/fact_jjc_ext_comp.csv
python3 src/check_jjc_ext_comp.py   # 只读校验表与 raw；写 state/jjc_ext_comp_check.json
```

builder 只写目标表，不触碰 `dim_jjc_*`、manifest、发布链；check 只读表与 raw，不改 store。

最近一次校验输出：

```
JJC_EXT_COMP_CHECK EXTERNAL_PASS rows 33/33 buckets 33 avg 33 top4 33 bounds 33 pick 33 guards 33
| max_avg_err 0.004881 max_top4_err 0.004946 | ci 0
```

校验判据（全部按行计，满分 33）：

| 判据 | 结果 |
|---|---|
| 行数 = 33，comp_id 集合与 raw、ext 三方一致 | 33/33 |
| 8 个名次桶齐全，Σcount = `sample_count` | 33/33 |
| `avg_placement` 用分布复算，误差 ≤ 0.005 | 33/33（最大 0.004881，comp 157） |
| `top4_rate` 用分布复算，误差 ≤ 0.005 | 33/33（最大 0.004946，comp 148） |
| `games_lower_bound=ceil(S/8)`、`games_upper_bound=S` | 33/33 |
| `pick_rate` 与 raw 一致 | 33/33 |
| 使用边界列逐行写死 | 33/33 |
| CI 字段 | 0 |

产物：表 sha256 `ae9f1f4d1a9c7942d3105bdb98330508ef5e3e9176cabce16d9ca917c04fc399`；校验明细见 [jjc_ext_comp_check.json](../state/jjc_ext_comp_check.json)。

## 6. 已知限制

- 站点无任何口径说明页；`pickRate` 分母（`sampleCount/8,603`）只能用算术反推，量纲“/8”是否自洽未证实，本层原样保留、不做换算。
- 站点自标样本为「高分段」，不是全分段口径。
- 阵营名/棋子名存在截断与异写（如 `炼狱偶像`/`地狱偶像`），本层保留站点原文，不做别名解析；需要连接时另行走别名层。
- 站点是否对同一局多名同阵容玩家各计一条，无字段可证（由分布结构推断为各计一条）。
