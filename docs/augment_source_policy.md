# 强化（augments）数据源口径与政策依据

适用版本：TFT 19.2（`tft:19.2`）｜本文件生成：2027-01-01｜登记编号：D33（原因口径更正）、C1（原始响应核验）

## 0. 一句话结论

**逐局强化缺口的原因是「无合规数据源」，不是「Riot 禁止强化统计」。**

旧表述把原因写成「Riot 禁止强化统计」，与政策原文不符：Riot 的 TFT 开发者政策明文允许使用**赛前可得**的强化统计元数据，
只禁止两类展示——Legends / Legend 类强化的胜率，以及对局中展示玩家或大厅的强化信息。真正的堵点在数据侧：
官方逐局接口 match-v1 不返回 `augments`，官方聚合榜 `tft_augment_rank` 访问受限，Wiki 无 Set 19 清单，
CDragon 只有维表元数据、没有逐局使用。四条源都拿不到「合规 + 逐局」，故为「无合规数据源」。

## 1. 候选源逐一核（2027-01-01）

| # | 源 | 能否给逐局强化 | 实测/证据 | 结论 |
|---|---|---|---|---|
| 1 | Riot match-v1（主口径 9,286 局） | 否 | C1：抽 20 个已入库 matchId 直读 raw 原始响应体，`grep -i augment` **命中 0**；全语料 13,667 个 raw 文件 **0 命中**；participant 键集 15 个不含 `augments` | 源缺口，非解析丢失 |
| 2 | 官方聚合 `tft_augment_rank` | 否 | `{"result":101,"msg":"访问受限"}`（2026-12-20 实测，见 `docs/data_model_enhancement_plan.md` §实测） | 不可用 |
| 3 | League of Legends Wiki | 否 | 无 Set 19 强化清单页（19.2 抓取记录） | 不可用 |
| 4 | CDragon `TFTSet19` | 否（只有维表） | augments 列表 353 条 / 唯一 apiName 348；只含名称、档位、描述，无逐局使用 | 维表可用，统计不可用 |

C1 证据文件：``docs/c1_augment_raw_probe.md`（人读）、`state/c1_augment_raw_probe.json`（机器可读，live 工作副本）。
运行命令：`python3 src/check_augment_raw.py`（只读，抽样种子固定 20270101）。

CDragon 对账证据文件：``docs/cdragon_augment_reconcile.md`（人读）、`state/cdragon_augment_reconcile.json`（机器可读，live 工作副本）。
运行命令：`python3 src/reconcile_augments_cdragon.py`（只读，落缓存 `store/wiki/cdragon_tft_set19_augments.json`）。

## 2. Riot 政策原文（Teamfight Tactics 开发者政策）

来源：https://developer.riotgames.com/docs/tft （Developer API Policy 页「General Teamfight Tactics Policy」节；访问日期 2027-01-01）

> Products cannot display win rates for Legends and Legend-based Augments. This applies to all websites, applications, and overlays.

> Products may not provide information that was not available prior to the game. For example, an app can provide metadata on augment statistics as this information is available prior to the game and is not based on in-game activity. An app cannot make suggestions based on the player's current game state as that information is dynamic and not readily available prior to the game start.

> Apps and Overlays during gameplay (including the loading screen) may not track your opponent's champions/plays or predict their next plays. This includes aggregate stats for both individual players and the lobby
>
> - Examples:
>   - A player/lobby's most played champ/synergy/augment may not be displayed during gameplay
>   - A player/lobby's predicted next play based on the board may not be displayed during gameplay

解读（与项目判据无关，只关展示边界）：

- **允许**：赛前即可得的强化统计元数据（政策原句直接以 augment statistics 举例）。
- **禁止**：Legends 与 Legend 类强化的胜率（全渠道，含网站/应用/浮层）；对局中展示玩家或大厅的强化信息。
- 即：政策禁止的是「哪两类」，不是「强化统计」本身。

## 3. Overwolf GEP 原文（与 Riot 政策冲突，待书面澄清）

来源 A：https://dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/teamfight-tactics/ （`augments` 节 warning；访问日期 2027-01-01）

> DO NOT include augment data support in your apps. This data can't be displayed on third-party apps and websites by any means as this is a violation of Riot TOS. Displaying this data can result in banning.

来源 B：https://dev.overwolf.com/ow-native/guides/game-compliance/riot-games/ （「Teamfight Tactics game compliance guidelines · Augments and Legends data」；访问日期 2027-01-01）

> - Do not display Legend Win rates
> - Do not display Augment Win rates
> - Do not display Augment average game placements

冲突点与处置：

- GEP 来源 A 是**全面禁止 augment 数据**（"by any means"），比 Riot 政策（只禁 Legends 胜率与对局中展示）严格得多；
  来源 B 的清单又只列「不要展示强化胜率/平均名次」，三条口径彼此不完全一致。
- 处置：**待书面澄清**。澄清前不从 Overwolf GEP 取任何 augment 数据，也不以 GEP 作为「Riot 禁止强化统计」的依据；
  本项目对外仍不展示 Legends 及 Legend 类强化胜率（Riot 明文要求，无争议）。

## 4. 项目内落地口径（D33）

- 强化只保留维表元数据：355 条（gtimg `hex.js` 16.24 / 2026.S19，抓取 2026-12-16），不做使用率/胜率/携带率统计。
- 相关结论一律标【待核：缺逐局强化字段】。
- 解释缺口时原因统一写「无合规数据源」；不得写「Riot 禁止强化统计」「Riot 政策禁止强化」。
- 判据、阈值、维表数值本任务一律未改（只改表述与新增证据）。

## 5. 待核项（不在本任务修）

CDragon latest 的 `setData` **已含 Set 19**（`mutator=TFTSet19`，「第19赛季」）。
仓库 D23 与团队知识中「CDragon setData 最高只到 Set18」的说法与实测不符，需更正；
对账结果见 `docs/cdragon_augment_reconcile.md`。更正口径**由主控处理**，本任务只登记（D55）与出证据。
