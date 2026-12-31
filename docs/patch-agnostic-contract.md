# 补丁无关契约（Patch-Agnostic Contract）

适用范围：TFT 韩服逐局主口径（`game=tft`）的**跨版本切换与发布**。JJC 走独立版本线（`jjc:19.19.x`），不在本契约内。
本契约把 `docs/patch_day_runbook.md` 与 `docs/TFT-HARNESS-V1.md` 里散落的“应该怎样”整理成**可判定条款**：每条都有判定方式、落地字段/命令、演练步骤编号，以及当前状态。

- 契约版本：v1（2027-01-01 起草，随 19.3 切换演练首次验证）
- 验证状态：2027-01-01 演练复核 **27 PASS / 0 GAP**（GAP-01…GAP-09 全部闭合）；条款状态以本版为准，操作步骤见 `docs/patch_day_runbook.md` v2
- 验证方式：`python3 tests/drill_patch_193.py --root <临时目录>`（隔离沙盒，不写生产 state/raw）
- 回归闸门：`python3 -m pytest tests/test_patch_switch_193.py tests/test_patch_193_gaps_06_09.py tests/test_patch_193_gaps_fix.py tests/test_version_generalization.py -q`（当前 47 passed）
- 本契约**不新增任何统计阈值**；所有阈值沿用 `config.json` 与 `experiments/registry.csv`。

状态标记：`成立` = 已由演练验证通过；`缺口 GAP-xx` = 演练未通过，见 `docs/patch_193_drill_report.md`。

---

## 1. 版本归属（attribution）

| 编号 | 条款 | 判定方式 | 演练 | 状态 |
|---|---|---|---|---|
| C-01 | patch 归属**只**按 `game_datetime` 换 CST 时间后与 `patch_calendar_ts` 比对；`game_version` 不含版本号，不得作判据 | 用 `patch_of(T0-1s)` / `patch_of(T0)` 检查边界；`eval.meta.G0.attribution` 必须是 `inferred_by_game_datetime` | A1、A2、A3 | 成立 |
| C-02 | 日历**双源必须一致**：`config.json.patch_calendar_ts`（`eval` 归属用）与 `store/dim_v2/patch_calendar.csv`（`release_check` 发布口径用）同步新增同一条 patch 行；`season_label` 决定发布页文件名（`setNN-stats.html`） | 两边同时加 19.3 后 `release_check.version_meta()==('19.3','setNN')`；只加一边必须被检出 | A5、B5 | 成立（`patch_calendar_check.check_calendar_sync`；GAP-07 已修） |
| C-03 | `T0` 必须来自 19.3 官方公告原文 + 首场 19.3 对局的 `game_datetime`；只有 PT 日期、或把 19.2 的 05:00 照搬，都不得写进日历 | 写一个早/晚 24h 的 `T0`，归属结果必须被拒或报警 | C3 | 成立（`src/patch_calendar_check.py`；GAP-03 已修） |
| C-04 | 单 patch 主口径：`G0_single_patch.patch` 只有一个值，跨 patch 不混算；`excluded_other_patch` 必须能对上冻结归档 | `eval` 输出的 `G0` / `patch_counts` | A3、A4 | 成立 |

## 2. 生效时刻（与发布门）

| 编号 | 条款 | 判定方式 | 演练 | 状态 |
|---|---|---|---|---|
| C-05 | `now < T0` 时**不得发布**新版本报告：新版本页面一律 `RELEASE_FAIL` | 把报告写成 19.3 后跑 `release_check.py`，必须退出非 0 | C2 | 成立（`prelaunch_version`；GAP-02 已修） |
| C-06 | `now < T0` 时**旧版本仍应可发**：日历里提前写入 19.3 不得让 19.2 的报告被判 `no_version` | 日历含 19.3、报告为 19.2，跑 `release_check.py`，应 `RELEASE_OK` | C1 | 成立（`current_patch(at=now)`；GAP-01 已修） |

> C-05 与 C-06 是一对：发布口径必须按“**当前生效**的 patch”取，而不是按“日历最后一行”取。

## 3. 版本钉死（pinning）

| 编号 | 条款 | 判定方式 | 演练 | 状态 |
|---|---|---|---|---|
| C-07 | 发布页必须写明当前生效 patch；任一页缺版本号 → `RELEASE_FAIL no_version <page>` | `release_check.py` | B1、B2 | 成立 |
| C-08 | 页面里的主口径局数必须等于 `G0.n_in_slice` | `page_check.py` | B3 | 成立 |
| C-09 | 发布链路（页面生成器、模型/命名层）不得写死某个 patch 字面量；版本一律由 `patch_util` 解析 | 扫描 `src` 发布链路里的 `19.2` 字面量，应为 0；闸门 `src/check_hardcoded_patch.py` 白名单外命中退出 2 | B4 | 成立（GAP-08 已修） |

## 4. 完整 patch 与降级（N_complete）

| 编号 | 条款 | 判定方式 | 演练 | 状态 |
|---|---|---|---|---|
| C-10 | “完整 patch”= 该 patch 的覆盖证据同时满足：局数 ≥ `publish_min_matches`(5600)、自然日 ≥7、采集日 ≥3、`coverage_ratio ≥ 0.70`（`TFT-HARNESS-V1 §5.4`）；`G5.n_patches` 只数完整 patch | 造一个“5,700 局但只跨 2 天”的 patch，`G5.n_patches` 必须仍为 1 | D1 | 成立（`G5_detail` + `coverage_detail`；GAP-04 已修）。**已知实现事实**：`collect_days = len(dates)` 与 `observed_days` 同源、恒相等，故“采集日 ≥3”不能自证采集，必须另附 `raw/incremental/**/_SUCCESS` 分区清单（PREREG_19.3 §6.1） |
| C-11 | `coverage_ratio` 的分母是 patch 存活天数，起点必须可证；评估产物必须落 `coverage_start_source`（`announcement` / `first_match` / `unverified`）、`coverage_ratio`、`n_complete` | 检查 `eval/metrics.json` 的 `meta` 键 | E1 | 成立（GAP-05 已修）。参考读数（19.2）：`observed_days=7`、`collect_days=7`、`patch_alive_days=9`、`coverage_ratio=0.7778`、`coverage_start_source=announcement`、`n_complete=1` |
| C-12 | 起点不可证（`unverified`）时：`n_complete=0`，`G5` 锁在 `exploratory_only`，即使局数 ≥5,600 也不得晋级 | 同 C-11 的字段 + `verdict.downgrade_reason` | E1 | 成立（`coverage_start_unverified`；GAP-05 已修） |
| C-13 | 单 patch 局数 < 5,600 → `G2=exploratory_only`，整体 `verdict=exploratory_only`，不得写“显著” | `eval` 输出的 `G2` / `verdict` | D2 | 成立 |

## 5. 可复现与基线（G7）

| 编号 | 条款 | 判定方式 | 演练 | 状态 |
|---|---|---|---|---|
| C-14 | 缺持久基线 → `G7=fail/baseline_missing`；基线字段不全、`reason` 空、`deviations` 非 list → `G7=fail`（fail-closed，不得默认通过） | 删/改 `state/g7_baseline.json` 后跑 `eval.py` | F1、F7 | 成立 |
| C-15 | 同 `slice_sha256` + 同 `result_hash` → `pass`（真复现）；同 slice 但 `result_hash` 不同 → `fail/result_hash_mismatch`，不得靠改基线掩盖 | 改基线的 `result_hash` 后跑 `eval.py` | F2、F3 | 成立 |
| C-16 | `slice_sha256` 变化 → `pass` + `warning=G7_SLICE_CHANGED`，写出 `state/g7_baseline.next.json`，**正式基线不得被自动改写** | 追加 1 局后跑 `eval.py`，比对基线 sha256 | F4 | 成立 |
| C-17 | 新基线只能**人工 accept**：把 `next` 核过后覆盖正式基线，复跑必须 `pass` 且无 `warning`；accept 必须有留痕（`accepted_by` / `accepted_at` / `accepted_note`）并由脚本 `src/g7_accept.py --from --by --note [--reason]` 执行、清掉 `next`，`eval` 检测到残留 `next` 输出 `G7_NEXT_PENDING` | 检查基线字段与 `next` 是否残留 | F5、F6 | 成立（GAP-06 已修）。失败码：`missing_by` / `missing_note` / `reason_empty` / `next_missing` / `next_unreadable` / `next_not_object` / `next_incomplete` / `next_reason_empty` / `next_deviations_invalid` / `slice_missing` / `slice_mismatch` / `baseline_write_failed`；失败不改正式基线、不删 `next`，**禁止用 `cp` 代替** |
| C-18 | `eval.py` 只写 `next`，绝不写正式基线 | 观察 `state/g7_baseline.json` 的 sha256 是否被 `eval` 改动 | F4 | 成立 |

## 6. 审计与冻结

| 编号 | 条款 | 判定方式 | 演练 | 状态 |
|---|---|---|---|---|
| C-19 | `audit.py` 只读；产物不完整（缺 board 层、缺快照、缺 hypotheses）必须 `AUDIT_FAIL`，不得静默通过 | 在缺 board 的样本上跑 `audit.py` | G1 | 成立 |
| C-20 | `audit.py` 需能在**子集样本**上跑（切换演练/回滚演练不该要求 400MB 全量快照）；缺依赖时应给错误码而不是抛 traceback | 隔离样本（`--root` / `--snapshot`；缺快照 `AUDIT_FAIL no_snapshot` 退出 2） | G3 | 成立（GAP-09 已修）。实测：`--root <子集>` → `AUDIT_PASS slice 1 …`；`--root <空根>` → `AUDIT_FAIL no_snapshot`（退出 2） |
| C-21 | 阈值冻结：切换过程不得改 `publish_min_matches=5600`、`stats.r=9`、`loss_budget_lv=20`、`q_target=0.05`、`bootstrap_B=2000`、`bootstrap_seed=20261216`、`min_n_unit=60`、`min_n_trait_bp=40`、`request_interval_sec=1.25` | `git diff config.json` 只允许 `patch_calendar_ts` 变化 | 全流程 | 成立（本次演练未改 config） |
| C-22 | 已冻结的旧 patch 数字不改写；发现错误走偏差登记（`state/deviations.json`，从 D61 起连续编号），不改归档、不改阈值 | 复核 `state/deviations.json` 与归档 | —（人工） | 约定（当前 60 条，末条 D60） |
| C-23 | 演练与切换准备不得写生产 `state/`、`raw/`；演练产物落临时目录，并留生产文件 sha256 指纹比对 | `S0` 步骤 | S0 | 成立 |
| C-24 | 契约条款与演练步骤**同源维护**：新增/修改门禁必须同时改 `tests/drill_patch_193.py` 与回归用例，演练保持 `27 PASS / 0 GAP`、pytest 全绿；条款状态列不得先写“成立”再补验证 | 跑 C-24 的验证命令并核对 `docs/patch_193_drill_report.md` 的步骤-条款映射 | 全流程 | 成立（2027-01-01 复核 27 PASS / 0 GAP、47 passed） |

---

## 附：术语与字段速查

| 记号 | 含义 | 来源 |
|---|---|---|
| `T0` | 新 patch 生效时刻（CST，含时区） | 19.3 官方公告 + 首场对局 `game_datetime` |
| `current_patch(at=…)` | **当前生效** patch（= 发布口径，C-05/C-06） | `patch_util.current_patch()` |
| `latest_patch()` | 日历末行 patch（仅供“下一版准备”） | `patch_util.latest_patch()` |
| `main_patch` | 主口径 patch（`G0_single_patch.patch`） | `eval.py`：日历末项若有数据则取之，否则取局数最多者 |
| `slice_sha256` | `eval/slice.json` 的 sha256，数据版本指纹 | `eval.py` |
| `result_hash` | units/traits/items/combos 统计体的 sha256，结果指纹 | `eval.py` |
| `n_complete` | 满足 C-10 全部条件的 patch 数 | `eval.py`（已落码） |
| `coverage_ratio` | 观测自然日 / patch 存活自然日 | `TFT-HARNESS-V1 §5.4` |
