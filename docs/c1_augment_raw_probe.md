# C1 原始响应核验：match-v1 是否返回强化（augments）

核验日期：2027-01-01｜适用版本：TFT 19.2（`tft:19.2`）｜性质：只读核验，未改任何数据与判据

## 1. 目的与判据

抽查已入库对局的 **raw 原始响应体**（不是快照 CSV），直接 grep `augment`，验证「match-v1 不返回强化」是源缺口还是解析层漏字段。

- 判据：抽样的 20 个响应体 `grep -i augment` 命中数 = 0 → 闭环（源缺口成立）。
- 非 0 → 说明响应体里其实有该字段，需定位解析层（本项目解析在 `src/store.py`）漏字段并记录。

## 2. 方法与运行命令

```
python3 src/check_augment_raw.py            # 抽样 20，种子 20270101；同时做全语料扫描与解析层对照
```

- 抽样母体：`eval/slice.json` 的 19.2 主切片 **9,286 局**；9,286 局全部能在 raw 中定位到原始响应体（未解析 0）。
- raw 索引三源合并：`raw/matches_riot`（按文件名）、`raw/matches`（按 `metadata.match_id`）、`raw/incremental/dt=*/hour=*`（按 `metadata.match_id`），共 **13,667** 个文件键。
- 抽样：`random.Random(20270101).sample(sorted(已解析对局), 20)`，可复现。
- 命中统计：对文件原始字节做大小写不敏感正则 `augment` 计数（等价 `grep -i augment`）。
- 解析层对照：`src/store.py#L106` 写入 `participants.augments`（`'|'.join(p.get('augments') or [])`），检查快照该列是否有值。

## 3. 结果

### 3.1 抽样 20 局：命中 0

| # | matchId（切片） | raw 原始响应体 | 字节 | sha256 前 12 | augment 命中 |
|---|---|---|---|---|---|
| 1 | 8517661347 | raw/incremental/dt=2026-12-23/hour=17/8517661347.json | 21036 | 475775a386c7 | 0 |
| 2 | 8507484419 | raw/matches/KR_8507484419.json | 19637 | 591115c6d26a | 0 |
| 3 | 8513329454 | raw/incremental/dt=2026-12-20/hour=20/8513329454.json | 20343 | 8be98b9a0d04 | 0 |
| 4 | 8506081099 | raw/matches/KR_8506081099.json | 19537 | cdc1a6aa523f | 0 |
| 5 | 8507423654 | raw/matches/KR_8507423654.json | 19241 | fb27335f0b48 | 0 |
| 6 | 8507933194 | raw/matches_riot/KR_8507933194.json | 19991 | 11e4d579b9a0 | 0 |
| 7 | 8506674796 | raw/matches/KR_8506674796.json | 21256 | 7632cab936c1 | 0 |
| 8 | 8507523504 | raw/matches_riot/KR_8507523504.json | 21523 | 3f6e2b3e4244 | 0 |
| 9 | 8513475411 | raw/incremental/dt=2026-12-20/hour=19/8513475411.json | 19970 | 5b0c4d497955 | 0 |
| 10 | 8513153405 | raw/matches/KR_8513153405.json | 21543 | 6c19eca9974d | 0 |
| 11 | 8507428280 | raw/matches/KR_8507428280.json | 20873 | 4d5b2597ef4a | 0 |
| 12 | 8512527941 | raw/matches/KR_8512527941.json | 19600 | 3d8871291255 | 0 |
| 13 | 8512661922 | raw/matches/KR_8512661922.json | 19610 | be7d63127cb9 | 0 |
| 14 | 8507490302 | raw/matches_riot/KR_8507490302.json | 20079 | 8b5eff4a7097 | 0 |
| 15 | 8507057899 | raw/matches/KR_8507057899.json | 20273 | a0a0394b1281 | 0 |
| 16 | 8506939100 | raw/matches/KR_8506939100.json | 20430 | e29623da044b | 0 |
| 17 | 8506733043 | raw/matches_riot/KR_8506733043.json | 21220 | 9edfa3ef7ee1 | 0 |
| 18 | 8507687295 | raw/matches_riot/KR_8507687295.json | 20890 | edac9dfc4bd2 | 0 |
| 19 | 8517600778 | raw/incremental/dt=2026-12-23/hour=17/8517600778.json | 20688 | 1d826505bf22 | 0 |
| 20 | 8506353176 | raw/matches_riot/KR_8506353176.json | 20445 | 19c86b84e6e6 | 0 |

**命中合计：0 / 20。**

participant 键集（20 局并集，15 个，无 `augments`）：
`companion, gold_left, last_round, level, missions, placement, players_eliminated, puuid, riotIdGameName, riotIdTagline, time_eliminated, total_damage_to_players, traits, units, win`

### 3.2 全语料扫描（额外证据，不只抽样）

- 扫描 raw 原始响应体 **13,667** 个（三源合并键），`augment` 命中 **0**，含命中的文件 **0**。
- 说明：13,667 是 raw 文件键数（含跨源重复 id 150 个），主口径去重后 13,261 局；此处只用于「有没有这个字面」的判断，不做样本量引用。

### 3.3 解析层对照（排除「解析漏字段」）

| 检查项 | 结果 |
|---|---|
| `src/store.py` 是否写 `participants.augments` 列 | 是（第 106 行 `p.get('augments')`，缺键时落空串） |
| 快照 `dt=2026-12-24` 是否含 `augments` 列 | 是 |
| 该列非空行数 | **0 / 106,088** |

即：解析层已经按 augment 字段接线，落库为空只是因为源里没有这个键，不是解析代码丢字段。

## 4. 结论

- **C1 闭环成立**：抽样 20 局命中 0，全语料 13,667 个原始响应体命中 0，participant 键集不含 `augments`，解析层已接线且落库全空。
- 未发现解析层漏字段，无需定位漏字段分支。
- 与 D33 的关系：本核验把缺口的**原因**钉在数据源侧，D33 的原因表述已由「Riot 禁止强化统计」更正为「无合规数据源」（政策原文见 `docs/augment_source_policy.md`）。

## 5. 限制（如实登记）

- 抽样只覆盖 19.2 主切片（9,286 局），未覆盖 19.1 的 3,975 局；但全语料扫描覆盖了三源全部 raw 文件，结论一致。
- 「命中 0」只证明响应体里没有 `augment` 这个字面，不证明 Riot 未来版本不返回；换 patch 后需重跑本核验（纳入 `docs/patch_day_runbook.md` 的 C5 项）。
- raw 索引按 `metadata.match_id` 建键，若某文件 metadata 损坏会落入未解析（本次 0 个）。
