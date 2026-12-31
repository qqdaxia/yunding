# CDragon Set19 强化对账（353 vs 355）

对账日期：2027-01-01｜适用版本：TFT 19.2（`tft:19.2`）｜性质：只读对账，**未改任何维表数值**

## 1. 两侧口径

| 侧 | 来源 | 抓取时间 | 规模 |
|---|---|---|---|
| 团队 | `store/dim_v2/dim_tft_augment.csv`（gtimg `hex.js` 16.24 / 2026.S19） | 2026-12-16T14:20:03+08:00 | **355 行**，唯一 apiName 355，唯一名称 352 |
| CDragon | `https://raw.communitydragon.org/latest/cdragon/tft/zh_cn.json`（mutator=TFTSet19） | 2027-01-01T00:50:51+08:00 | **augments 列表 353 条**，唯一 apiName 348（重复条目 5 条） |

CDragon 全文件 sha256：`b19e6c67c3f38bdabfdbe6922f1b6935a52350cdf74b8358d8a1f3c410d60c79`（12,363,037 字节）。抓取快照落 `store/wiki/cdragon_tft_set19_augments.json`（只存 Set19 augment 子集，不落 12MB 全量）。

**先纠正一个前提**：`355 − 353 = 2` 不是「CDragon 少两条记录」。CDragon 的 353 里含 5 条重复 apiName 条目（唯一实体 348），团队 355 条是唯一实体。按唯一 apiName 逐条比：命中 330、团队独有 25、CDragon 独有 18；两边净差 2 是 25 − 18 − 5 的结果，不存在「差的 2 条」这种简单形态。

| 口径 | 团队 | CDragon | 说明 |
|---|---|---|---|
| apiName 交集（名称逐字一致 330/330） | 330 | 330 | 同名不同 apiName 0 条 |
| 改名对（同名同档、apiName 变） | 11 | 11 | 见 §2 |
| CDragon 用重复 apiName 条目承载 | 4 | 5 条重复条目 | 见 §3 |
| 真缺/归类差异 | 10 | 7 | 见 §4、§5 |
| 合计 | 355 | 353 | — |

## 2. 改名对 11 组（同实体，apiName 变更，名称与档位一致）

| # | 团队 apiName | 团队 id | 名称 | 档位 | CDragon apiName | CDragon 档位 | 判定 |
|---|---|---|---|---|---|---|---|
| 1 | `DA_BlindBox` | 173748 | 盲盒 | 1(银) | `DA_VIPAccessPlusPlus` | Silver | 改名，非新增 |
| 2 | `DA_BlindBoxII` | 173749 | 盲盒 II | 2(金) | `DA_VIPAccessIIPlus` | Gold | 改名，非新增 |
| 3 | `DA_BlindBoxIIPlus` | 173750 | 盲盒 II | 2(金) | `DA_VIPAccessII` | Gold | 改名，非新增 |
| 4 | `DA_BlindBoxPlus` | 173751 | 盲盒 | 1(银) | `DA_VIPAccessPlus` | Silver | 改名，非新增 |
| 5 | `DA_BlindBoxPlusPlus` | 173752 | 盲盒 | 1(银) | `DA_VIPAccess` | Silver | 改名，非新增 |
| 6 | `DA_BundleOShroomsSilver` | 173765 | 蘑菇大礼包 | 1(银) | `DA_BundleOShrooms` | Silver | 改名，非新增 |
| 7 | `DA_KeepingTempo` | 173845 | 跟上节奏 | 1(银) | `DA_Steamroll` | Silver | 改名，非新增 |
| 8 | `DA_KnowledgeDownloadI` | 173848 | 知识下载 | 1(银) | `DA_KnowledgeDownload` | Silver | 改名，非新增 |
| 9 | `DA_StrangeDuet` | 173894 | 奇异二重奏 | 1(银) | `DA_DangerousDuet` | Silver | 改名，非新增 |
| 10 | `DA_StrangeDuetII` | 173892 | 奇异二重奏 II | 2(金) | `DA_DangerousDuetII` | Gold | 改名，非新增 |
| 11 | `DA_StrangeDuetIII` | 173893 | 奇异二重奏 III | 3(棱彩) | `DA_DangerousDuetIII` | Prismatic | 改名，非新增 |

> 注意：盲盒（3 条同档 Silver）、盲盒 II（2 条同档 Gold）在组内不唯一，表内配对**仅示意顺序**，不得据此定「哪个 id 对应哪个 apiName」，也不得按序号对齐（`docs/dual_game_diff.md` R6）。

## 3. CDragon 用重复 apiName 条目承载的 4 条（未单列名字）

| # | 团队 apiName | 团队 id | 名称 | 档位 | CDragon 重复 apiName | 该 apiName 在列表出现次数 |
|---|---|---|---|---|---|---|
| 1 | `DA_BundleOShroomsGold` | 173764 | 蘑菇大礼包 II | 2(金) | `DA_BundleOShrooms` | 2 |
| 2 | `DA_CritQuintessencePlus` | 173796 | 暴击符文+ | 1(银) | `DA_CritQuintessence` | 2 |
| 3 | `DA_FeelingLuckyPlus` | 173815 | 手气不错+ | 1(银) | `DA_FeelingLucky` | 2 |
| 4 | `DA_GainGoldPlus` | 173827 | 获得28金币 | 2(金) | `DA_GainGold` | 3 |

这 4 条对应 CDragon 列表里 5 条重复条目（`DA_GainGold` ×3、`DA_CritQuintessence` ×2、`DA_FeelingLucky` ×2、`DA_BundleOShrooms` ×2）。即 CDragon 把「基础款 + 加强款」塞进同一个 apiName，用重复条目占位；团队表按 gtimg 的口径给了独立 apiName 与独立 id。**这是承载方式差异，不是团队多算**。

## 4. 团队独有、CDragon 既无同名 augment 也无重复占位（6 条）

| # | 团队 apiName | 团队 id | 名称 | 档位 | CDragon 状态 |
|---|---|---|---|---|---|
| 1 | `DA_19_ManagerCirclet` | 174061 | 经纪人之环 | 3(棱彩) | 完全找不到（无同名条目） |
| 2 | `DA_19_RareCollection` | 173880 | 稀有珍藏 | 2(金) | 完全找不到（无同名条目） |
| 3 | `DA_ComponentBuffet` | 173935 | 基础装备自助餐 | 1(银) | 完全找不到（无同名条目） |
| 4 | `DA_CountingStars` | 173794 | 数星星 | 2(金) | 完全找不到（无同名条目） |
| 5 | `DA_HardCommit` | 173955 | 硬性承诺 | 3(棱彩) | 完全找不到（无同名条目） |
| 6 | `DA_KnowledgeDownloadII` | 173849 | 知识下载 II | 2(金) | 完全找不到（无同名条目） |

## 5. 团队独有、CDragon 以「装备」条目存在（4 条，归类差异）

| # | 团队 apiName | 团队 id | 名称 | 档位 | CDragon 同名条目（非 augment） |
|---|---|---|---|---|---|
| 1 | `DA_ChaliceOfPowerAugment` | 173896 | 能量圣杯 | 2(金) | `DA_ChaliceOfPower`, `TFT_Item_Chalice` |
| 2 | `DA_RanduinsOmenAugment` | 173897 | 兰顿之兆 | 2(金) | `DA_RanduinsOmen`, `TFT4_Item_OrnnRanduinsSanctum` |
| 3 | `DA_ZZRotAugment` | 173899 | 兹若特传送门 | 2(金) | `DA_ZZRotPortal`, `TFT5_Item_ZzRotPortalRadiant`, `TFT_Item_TitanicHydra` |
| 4 | `DA_ZekesHeraldAugment` | 173898 | 基克的先驱 | 2(金) | `DA_ZekesHerald`, `TFT11_Encounter_ChoiceItem_GiveZekes`, `TFT_Item_ZekesHerald` |

这些是「给一件装备」的强化，CDragon 把实体放在 items 下且 `isAugment=false`，没有进 Set19 augments 列表；团队按 gtimg 口径算作强化。**归类差异，待核**。

## 6. CDragon 独有、团队表没有（7 条）

| # | CDragon apiName | 名称 | 档位 | 团队状态 |
|---|---|---|---|---|
| 1 | `DA_Augment19_Manager_ManagementTrackPlus` | 生涯规划+ | Prismatic | 团队无此条 |
| 2 | `DA_BigGrabBag` | 大百宝袋 | Gold | 团队无此条 |
| 3 | `DA_JeweledLotus_I` | 珠光莲花 | Gold | 团队无此条 |
| 4 | `DA_JeweledLotus_II` | 珠光莲花 II | Prismatic | 团队无此条 |
| 5 | `DA_PandorasItemsIIMinus` | 潘朵拉的装备 II | Gold | 团队无此条 |
| 6 | `DA_PandorasItemsIIPlusPlus` | 潘朵拉的装备 II++ | Gold | 团队无此条 |
| 7 | `DA_StarOfTheShow` | 大明星 | Prismatic | 团队无此条 |

## 7. 处理建议（不改数，交主控裁）

| 类别 | 条数 | 建议 | 依据 |
|---|---|---|---|
| 改名对 | 11 组 | 按「同实体·apiName 变更」登记；若将来切 CDragon 作源，需建 apiName 映射表（禁按序号/名称模糊匹配） | 名称、档位逐字一致，无同名冲突 |
| CDragon 重复 apiName 占位 | 4 条 | 视为同实体，不新增；切源时需先定「基础款/加强款」归属，否则会出现 1 名称 N 行 | 重复次数与团队加强款条数对得上 |
| CDragon 归为装备 | 4 条 | 保留团队现有归类，标「CDragon 归类差异」待核；不得因 CDragon 未列而删除团队行 | CDragon items 下 `isAugment=false` |
| CDragon 完全无 | 6 条 | 标「待核·源头缺失」；下一版源头复核后再定增删 | 无同名条目、无重复占位 |
| 团队无、CDragon 有 | 7 条 | 标「待补候选」；不直接入库 | 团队源（gtimg 16.24）未给 |

**本任务的处理：0 条改动。** 维表 355 行、任何 id/名称/档位、判据阈值均未改；以上只出对账证据与分类建议。

## 8. 待核项（主控处理，本任务不改）

- CDragon latest 的 `setData` **已含 Set 19**（`mutator=TFTSet19`，「第19赛季」）。仓库 D23 与团队知识「CDragon setData 最高只到 Set18」与实测不符，需要更正（D55 已登记）。
- 本任务不改 D23 正文、不改团队知识、不改维表；对账结论仅供主控裁定口径。
