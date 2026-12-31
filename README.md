# 云顶与金铲铲攻略 harness（yunding）

两条**独立产品线**的攻略研究 harness，数据、维表、版本与结论互不混用：

- **云顶之弈 TFT**（Riot，Set 19 / patch 19.2）：韩服逐局统计 + 国服聚合榜 + 机制/攻略库。
- **金铲铲之战 JJC**（腾讯，19.19.3）：官方维表、官方阵容与机制可行性分组。

单向数据流：`raw → store → eval → reports`。公开仓库是审阅快照，**不含** `raw/`、`store/official/raw/`、`store/snapshots/`、`state/`、`manifest.json`、`logs/`，因此不能直接复跑全链路；代码、维表与报告用于审阅和复现结构。

## 当前状态（2026-12-20）

- **TFT 19.2 主口径：7,489 局**（Riot match-v1 韩服逐局；语料合计 11,464 局 = 19.1 的 3,975 + 19.2 的 7,489）。
  - 判级 `exploratory_only`：样本门已过（7,489 ≥ 5,600），但本季只有 19.2 一个完整 patch，G5 未过；证据等级上限 exploratory_only；发布级上限观察（阵容强度 T0–T3 另算）。
  - H1 `−0.8477 [−0.9423, −0.7512]` → `exploratory_only`；H2 `−0.1009 [−0.1188, −0.0823]`、H3 `−0.9243 [−0.9621, −0.8864]` → `unit_invalid`。
- **JJC 19.19.3**（S20）：棋子 94 可购名 / 115 cid，羁绊 49，装备 172，官方阵容 44，强化 364；推荐层 F0–F3 为可行性分组（44 = 34 在编 + 10 移出；F0 1 / F1 12 / F2 14 / F3 7），不是强度排序，判定上限 provisional / MECHANISM_ONLY。
- 偏差登记 33 条，见 `DEVIATIONS.md`。

## 无网络 / 无 key 时

    ./run_all.sh --offline     # 或 OFFLINE=1 ./run_all.sh

跳过 `fetch`、`quick_official`、`ingest_wiki`、`dim_tft`、`jjc_source_check`、`jjc_lineup_check`、`dataj_check`、`build_tft_lineup_model --refresh` 这些需要外网的步骤，只打印 `SKIP_OFFLINE <step>`；其余步骤用现有 raw、官方缓存和维表照常重建、出页、跑 `audit` 与 `release_check`。quick 页会按缓存日期显示过期横幅，不会把旧数据当新数据。

## 目录结构

```text
config.json            阈值、限速、patch 日历
run_all.sh             全链路复算入口（release_check 通过后自动推送公开仓库）
src/                   Python 管线（采集/入库/评估/报告/审计/发布检查）
store/                 维表、国服官方榜、机制与规则库（dim/ dim_v2/ official/ wiki/ ...）
eval/                  metrics.json、hypotheses.json、verdict.json、slice.json
reports/               中文 HTML/MD 报告（index/quick/lineups/jjc_v0/portal 等）
docs/                  规范与设计文档（TFT / JJC / 命名 / 偏差）
experiments/           预注册与试验登记
tests/                 单元测试与 fixtures
scripts/               发布脚本 scripts/publish_github.sh
DAILY.md               日常运行手册
DATA_DICT.md           数据字典与口径边界
DEVIATIONS.md          偏差登记
CHANGELOG.md           更新说明
```

## 快速开始

```bash
pip install -r requirements.txt
./run_all.sh            # 复算：raw/matches.json 已存在时不重复抓详情
```

- 需在含 `raw/`、`state/`、`manifest.json` 的**完整工作区**运行；公开快照缺这些目录，无法直接跑通。
- 增量扩样需 `RGAPI_KEY`，使用 `python3 -u src/expand.py`（逐局落盘、可断点续跑，见 `DAILY.md`）。
- 发布前四道检查：`official_gate`、`guide_check`、`audit`、`release_check`；全部通过才打印 `RUN_OK`。
- `run_all.sh` 默认 `AUTO_PUSH=1`，`release_check` 成功后调用 `scripts/publish_github.sh --note "daily pipeline"`；推送失败只记录 `GITHUB_PUSH_FAIL`，不阻断主流程。`AUTO_PUSH=0` 可关闭自动推送。

## 数据边界

- **TFT**：只有 match-v1 逐局结果与国服聚合榜，**没有站位/对位/棋盘坐标**（`unit_seq` 仅用于唯一化）；**没有强化**（match-v1 不返回 augments，D33：原因是**无合规数据源**，不是「Riot 禁止强化统计」，政策原文见 `docs/augment_source_policy.md`）；克制、站位只能机制推演。韩服逐局与国服聚合**不同源、不可混算**。
- **JJC**：**没有逐局数据**，只有官方维表与官方阵容；不计算胜率、平均名次、登场率；F0–F3 是机制可行性分组，不得读作强弱。
- **Ratings 只用平均名次**（`avg_placement` / `avg_rank`，越低越好），前四率仅作同向佐证；国服榜只取 `[1,8]` 内的 `avg_rank`，禁止用 `cnt/total` 推算比例。T0–T3 强度分级与证据等级是两套体系，不得混用。
- **泄漏守卫（D52 / LK-01）**：`last_round` / `time_eliminated` / `elim_ratio` 属淘汰瞬间终局字段，只作描述；`src/leak_guard.py` 在 predictive/exposure 产物中出现即 fail-closed 报 `LK01_LEAK_FIELD_FORBIDDEN`。
- **密钥**：`state/github.token`、`state/riot.key` 仅存本地（0600，已被 `.gitignore` 排除），不进入任何提交或 remote URL；推送前扫描 Riot 密钥前缀、GitHub token 前缀和私钥头标记，命中即中止。

## GitHub 更新说明

- 更新记录：[CHANGELOG.md](CHANGELOG.md)
- 仓库与提交历史：<https://github.com/qqdaxia/yunding>
- 手动发布：`scripts/publish_github.sh --dry-run --note "说明"` 先预览，再 `scripts/publish_github.sh --note "说明"` 提交并推送（普通 push，不 force）。
