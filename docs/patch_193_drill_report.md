# 19.3 补丁日切换演练报告（隔离沙盒）

- 演练对象：`live/tft_harness`（TFT 韩服逐局主口径），从 19.2 切到 19.3
- 演练时间：2027-01-01（CST）
- 依据：`docs/patch_day_runbook.md`、`docs/patch-agnostic-contract.md`（本次新建）、`docs/TFT-HARNESS-V1.md §5.4/§7.4`、`config.json`、`experiments/PREREG.md`
- 演练脚本：`tests/drill_patch_193.py`（可复跑）
- 回归闸门：`tests/test_patch_switch_193.py`
- 本次改动范围：**只加文档与测试**（`docs/`、`tests/`）+ 重建 `manifest.json`；`src/` 未改、`config.json` 未改、阈值未动、生产 `state/` 与 `raw/` 未写。
- 后续修复（2027-01-01）：**GAP-01…GAP-05 已按 fail-closed 修复**（`src/patch_util.py`、`src/release_check.py`、`src/patch_calendar_check.py`、`src/eval.py`，回归见 `tests/test_patch_193_gaps_fix.py`）；**GAP-06…GAP-09 已按 fail-closed 修复**（`src/g7_accept.py`、`src/eval.py`、`src/patch_calendar_check.py`、`src/release_check.py`、`src/preflight.py`、发布链路去硬编码 + `src/check_hardcoded_patch.py`、`src/audit.py`，回归见 `tests/test_patch_193_gaps_06_09.py`）。演练回归闸门 `tests/test_patch_switch_193.py` 现为 **27 PASS / 0 GAP**。
- 缺口状态：GAP-01…GAP-09 全部闭合（原 9 条缺口的修复建议均已落码并有回归用例）。

## 1. 结论摘要

| 项 | 结果 |
|---|---|
| 演练步骤 | 27 步（A 版本泛化 5 / B 版本钉死 5 / C 上线时刻 3 / D 覆盖不完整 2 / E N_complete 1 / F G7 基线 7 / G 审计门 3 / S0 隔离 1） |
| 通过 | **18 步 PASS** |
| 缺口 | **9 条 GAP**（GAP-01…GAP-09），0 条“脚本自身 FAIL” |
| 生产数据 | S0 复核：8 个生产文件 sha256 + `raw/matches.json` 大小**全程未变** |
| 结论 | 版本归属、版本钉死、G2/G7 的 fail-closed **已经成立**；**上线时刻门（GAP-01/02/03）、完整 patch 定义与 N_complete（GAP-04/05）、日历双源（GAP-07）、版本钉死残留（GAP-08）尚未闭合**，19.3 当天按现有代码**不能**宣称“切换已受控” |

一句话结论：**“未到上线时刻不得发布”和“覆盖不完整必须降级”这两条，目前靠人不出错，不靠代码拦。** 其余 fail-closed（版本、切片、复现基线）已由代码强制。

## 2. 演练设置（可复现）

```bash
cd <repo>
python3 tests/drill_patch_193.py --root /tmp/patch193_drill --json /tmp/patch193_drill/result.json
python3 -m pytest tests/test_patch_switch_193.py -q     # 73s，5 passed
```

- **隔离方式**：每个场景在 `/tmp/patch193_drill/<场景>/` 下复制一份 `src/` + `experiments/` + `config.json` + `ddragon_tft.json`，`ROOT` 由脚本自身位置解析，因此 `eval/hypotheses/qbudget/audit/release_check/page_check/manifest` 全部落在沙盒里；生产仓只做 sha256 指纹比对（S0 步骤）。
- **最小样本**：合成快照（`matches/participants/units/items/traits` 五表，每局 8 人、名次 1–8 轮换、装备 2/3 件、`DA_KDA19` 羁绊 4/6、五费/四费各半），量级按场景需要 80–11,796 局；不复制 400 MB 的真实快照。
- **T0 取值**：演练占位 `2027-01-07T05:00:00+08:00`，取 19.2 的“PT 13:00 发版 → 次日 05:00 CST”模式（2027-01-06 PT + 16h）。**这是演练假设，不是官方 T0**；契约 C-03 要求正式切换时 T0 只能来自 19.3 公告原句 + 首场 19.3 对局 `game_datetime`（当前两者都还没取得，见 runbook 附录 B 第 1 条）。
- **演练“当前时刻”**：`2027-01-06T12:00:00+08:00`（T0 之前），用于验证“未上线不得发布”。

## 3. 步骤明细（命令 / 期望 / 实际）

| 步骤 | 内容 | 命令 | 期望 | 实际 | 结论 |
|---|---|---|---|---|---|
| A1 | 19.3 日历进入 patch_util.CAL 且末项为 T0 | `python3 -c "import patch_util; print(CAL)"` | 末项 ('2027-01-07 05:00:00+08:00', '19.3') | `[('2026-12-02 00:00:00+08:00','19.1'), ('2026-12-16 05:00:00+08:00','19.2'), ('2027-01-07 05:00:00+08:00','19.3')]` | PASS |
| A2 | 归属边界按 CST 时间戳严格切在 T0 | `patch_of(T0-1s)` / `patch_of(T0)` | before_T0 19.2 / at_T0 19.3 | before_T0 19.2 / at_T0 19.3 | PASS |
| A3 | 上线前不会把 19.2 对局算成 19.3 | `python3 src/eval.py` | G0.patch=19.2，G5 由数据复算 | G0.patch=19.2，G5={n_patches:0, need:2, exploratory_only}，patch_counts={'19.2':200} | PASS |
| C1 | T0 前（日历已含 19.3）19.2 报告仍可发布 | `python3 src/release_check.py` | RELEASE_OK | **RELEASE_FAIL（no_version 全部 19.2 页面）** | GAP-01 |
| C2 | T0 前发布 19.3 报告被拦 | `python3 src/release_check.py` | RELEASE_FAIL（now<T0） | **RELEASE_OK（exit 0）** | GAP-02 |
| C3 | T0 写错必须能被发现 | 用 `T0=2027-01-06T05:00` 跑 `python3 src/eval.py` | 拒绝归属或报 T0 来源校验失败 | **2027-01-06 20:00 CST 的对局被静默计入 19.3**（patch_counts={'19.3':40}） | GAP-03 |
| A4 | 上线后主口径切到 19.3 | `python3 src/eval.py` | G0.patch=19.3，G5 按局数计数 | G0.patch=19.3，patch_counts={'19.2':200,'19.3':200} | PASS |
| A5 | 发布版本/赛季由 patch 维表解析 | `release_check.version_meta()` | ('19.3','set19') | ('19.3','set19') | PASS |
| B1 | 报告未改版本 | `python3 src/release_check.py` | RELEASE_FAIL 含 no_version | RELEASE_FAIL（9 页 no_version） | PASS |
| B2 | 报告版本与维表一致 | `python3 src/release_check.py` | RELEASE_OK | RELEASE_OK（manifest/hypotheses/qbudget/leak 全绿） | PASS |
| B3 | 页面主口径与切片不一致 | `python3 src/page_check.py` | PAGE_CHECK_FAIL | `PAGE_STALE index.html:no_main_n(200)` → PAGE_CHECK_FAIL | PASS |
| B4 | 发布链路无写死 19.2 | 扫描 `src` 发布链路字面量 | 0 处 | **46 处**：model_v2=10、name_resolve=9、collect_report=6、portal=6、lineup_model_check=6、item_scores=3、guide=2、decision_guide_page=2、quick_report=1、deviations_page=1 | GAP-08 |
| B5 | 日历双源不一致必须被检出 | config 有 19.3 / 维表无 19.3 → `release_check.py` | RELEASE_FAIL（口径错配） | **RELEASE_OK**：eval G0=19.3 而报告写 19.2 也能过 | GAP-07 |
| D1 | 19.3 只有 2 个自然日 | `python3 src/eval.py` | G5.n_patches=1 | **G5={n_patches:2, pass}，verdict=pass** | GAP-04 |
| D2 | 19.3 差 1 局未过样本门 | `python3 src/eval.py` | n_patches=1 且 exploratory_only | G5={n_patches:1, exploratory_only}，verdict=exploratory_only | PASS |
| E1 | 覆盖起点不可证时的 N_complete | `python3 src/eval.py` → `metrics.json` 键 | 有 `coverage_start_source`/`coverage_ratio`/`n_complete` | **三个字段都不存在**（meta 现有 16 个键，无 coverage 类） | GAP-05 |
| F1 | 缺持久基线 | `python3 src/eval.py` | fail/baseline_missing | reason=baseline_missing，verdict=fail | PASS |
| F2 | 人工 accept 后同 slice 复跑 | `python3 src/eval.py` | pass 无 warning | pass，warning=None | PASS |
| F3 | 同 slice 异 result_hash | 改基线 `result_hash` 后跑 eval | fail/result_hash_mismatch | reason=result_hash_mismatch | PASS |
| F4 | slice 变化 | 追加 1 局后跑 eval | pass + G7_SLICE_CHANGED + next 写出 + 正式基线不动 | warning=G7_SLICE_CHANGED，next=True，baseline_sha 不变 | PASS |
| F5 | 人工 accept（next→正式基线） | `cp next baseline && python3 src/eval.py` | pass 无 warning | pass，warning=None | PASS |
| F6 | accept 留痕/命令/残留告警 | 检查基线键与 next 是否残留 | 含 accepted_by/accepted_at，脚本执行并清 next | **基线只有 5 个键；accept 后 next 仍存在（只能手工 cp）** | GAP-06 |
| F7 | 基线 reason 为空 | 置空后跑 eval | fail/baseline_reason_empty | reason=baseline_reason_empty | PASS |
| G1 | 缺 board 层时 audit 的行为 | `python3 src/audit.py` | AUDIT_FAIL（fail-closed） | AUDIT_FAIL … `v2_board_missing` | PASS |
| G2 | eval→hypotheses→qbudget 链路 | `python3 src/hypotheses.py && python3 src/qbudget.py` | 两条 exit 0，d=0 | d=0 q_current=0.1 q_gate=0.05 | PASS |
| G3 | audit 能否跑子集样本 | `python3 src/audit.py`（隔离样本） | 可 `--sample` 跑通 | **只有全量路径**；缺 snapshots 时直接 `IndexError`（src/audit.py:13） | GAP-09 |
| S0 | 生产 state/raw/config 未被改动 | 8 个文件 sha256 + raw 大小 | 全部一致 | 一致 | PASS |

## 4. 缺口清单与修复建议（9 条）

> 优先级：P0 = 19.3 当天会导致错误发布/错误判级；P1 = 会让人工步骤出错或无法复算；P2 = 可接受但需登记。

### GAP-01（P0）日历一写入，19.2 报告立刻全被判 `no_version`

- 现象：`config.json` 只是**提前**登记了 19.3 的 `start_cst`（runbook §2.2 允许，甚至要求提前写），`release_check` 的发布口径立刻变成 19.3，于是 T0 之前所有 19.2 页面 `no_version`，发布被误伤。
- 证据：演练 C1；代码路径 `src/release_check.py:28-31`（`version_meta` → `patch_util.current_patch`）→ `src/patch_util.py:33-44` 取“patch 维表最后一行”，与当前时刻无关。
- 修复建议：`current_patch(root, game, at=None)` 增加 `at` 参数，按 `start_date <= at` 取**生效中** patch（默认 `now`）；`release_check` 增加 `--now` 以便演练与回放。旧口径（末行）保留为 `latest_patch()` 供“下一版准备”使用。

### GAP-02（P0）未到上线时刻也能发 19.3 报告

- 现象：演练“当前时刻”是 T0 前 17 小时，把报告全写成 19.3，`release_check` 仍然 `RELEASE_OK`。
- 证据：演练 C2。
- 修复建议：`release_check` 增加时间门：设 `E = current_patch(at=now)`，若某页版本 `V != E` → `no_version`；若 `V` 的 `start_cst > now` → 新增失败码 `prelaunch_version <page>`。与 GAP-01 同一处修复，二者互为充要（C-05/C-06）。

### GAP-03（P0）T0 写错没有任何校验

- 现象：把 19.2 的 `05:00` 照搬到 19.3，19.2 尾段的 40 局被静默算进 19.3，`G0`/`patch_counts` 都“正常”。
- 证据：演练 C3（`T0=2027-01-06T05:00`，对局 `2027-01-06T20:00` → 19.3）。
- 修复建议：`config.json` 的每条日历增加来源字段：`source_url`、`source_sha256`、`first_match_ts`、`verified_by`、`verified_at`；在 `src/preflight.py`（或新 `src/patch_calendar_check.py`）加三道校验：①缺来源字段 → 退出 2；②`|first_match_ts - start_cst|` 超过一个采集窗口（建议 ≤24h）→ `T0_SUSPECT`；③首场对局早于 `start_cst` → `T0_TOO_LATE`。**不引入新阈值**，24h 只是“采集窗口”而非判级阈值，需在 runbook 里写明。

### GAP-04（P0）完整 patch 只看局数：2 天数据也能成为“第 2 个完整 patch”

- 现象：19.2=6,096 局、19.3=5,700 局但只跨 2 个自然日，`G5={n_patches:2, status:pass}`，整体 `verdict=pass`。按 `TFT-HARNESS-V1 §5.4`，完整 patch 还需 ≥7 自然日、≥3 采集日、`coverage_ratio ≥0.70`。
- 证据：演练 D1；代码 `src/eval.py:81-85` `g5_patches()` 只比较局数与 `publish_min_matches`。
- 修复建议：`g5_patches` 改为按 `n_complete` 计数；`n_complete` 由新的 `coverage()` 计算（见 GAP-05），三项条件全部来自**已有**口径（局数 5,600、≥7 天、≥3 采集日、`coverage_ratio ≥0.70`），`need=2` 不变。输出增加 `G5_detail`（每 patch 的局数/天数/采集日/覆盖率/是否完整）以便人工复核。

### GAP-05（P0）没有 `coverage_start_source` / `coverage_ratio` / `n_complete`

- 现象：`eval/metrics.json` 的 `meta` 与 `gates` 都没有覆盖类字段，因此“覆盖起点不可证”这件事在产物里无处表达，只能靠人记；一旦 T0 或首场对局不可证，也没有任何东西会阻止晋级。
- 证据：演练 E1（列出 meta 全部 16 个键）。
- 修复建议：`meta` 增加 `coverage_start_source ∈ {announcement, first_match, unverified}`、`coverage_start`、`patch_alive_days`、`observed_days`、`collect_days`、`coverage_ratio`、`n_complete`；`unverified` 时 `n_complete=0` 且 `G5.status=exploratory_only`，同时在 `verdict` 里给出 `downgrade_reason`。契约 C-11/C-12。

### GAP-06（P1）G7 基线人工 accept 无命令、无留痕、`next` 可残留

- 现象：accept 只能手工 `cp state/g7_baseline.next.json state/g7_baseline.json`，基线没有 `accepted_by/accepted_at`，accept 完 `next` 仍然躺着；下次 slice 变化时容易误读“基线没更新”。
- 证据：演练 F6（基线键 `['deviations','reason','recorded_at','result_hash','slice_sha256']`，`next` 残留=True）。
- 修复建议：新增 `src/g7_accept.py --from state/g7_baseline.next.json --by <代号> --note <一句话>`：写 `accepted_by/accepted_at/accepted_note`、校验 `slice_sha256` 与当前 `eval/slice.json` 一致、成功后删除 `next`；`eval.py` 在检测到 `next` 存在时输出 `G7_NEXT_PENDING`（不阻断，只提醒）。

### GAP-07（P1）日历双源：只改一处会造成“数据 19.3、发布口径 19.2”

- 现象：`config.json.patch_calendar_ts` 决定 `eval` 归属，`store/dim_v2/patch_calendar.csv` 决定 `release_check` 的发布口径与 `setNN-stats.html` 文件名。演练里只改 `config`，`eval` 已按 19.3 出数，而报告写 19.2 依然 `RELEASE_OK`。
- 证据：演练 B5。
- 修复建议：新增 `src/patch_calendar_check.py`（或在 `preflight.py` 里加一段）：比对两处的 `(patch, start_date, season_label, official_version)` 集合，不一致 → 退出 2 `CALENDAR_MISMATCH`；`run_all.sh` 在 `eval.py` 之前调用。

### GAP-08（P1）版本钉死残留 46 处（runbook 附录 B 第 12 条未闭环）

- 现象：`src` 发布链路仍有 46 处 `19.2` 字面量：`model_v2.py=10`、`name_resolve.py=9`、`collect_report.py=6`、`portal.py=6`、`lineup_model_check.py=6`、`item_scores.py=3`、`guide.py=2`、`decision_guide_page.py=2`、`quick_report.py=1`、`deviations_page.py=1`。其中 `name_resolve.CURRENT={'tft':'tft:19.2'}` 与 `lineup_model_check.PATCH='tft:19.2'` 是**判定/校验用**的钉死点，切到 19.3 后会静默把 19.3 数据判成“非当期”。
- 证据：演练 B4。
- 修复建议：①判定/校验层（`name_resolve.CURRENT`、`lineup_model_check.PATCH`、`model_v2.PATCH_LABELS`）改为从 `patch_util.current_patch()` / `patch_rows()` 解析；②展示层（`collect_report/portal/quick_report/guide/item_scores/deviations_page`）改为读 `patch_util` 的版本与赛季标识；③确需固定历史版本的地方（如 `19.2_meta_article.html`）进显式白名单；④把本次 B4 的扫描做成闸门 `src/check_hardcoded_patch.py`（白名单外命中即退出 2），挂到 `run_all.sh`。

### GAP-09（P2）audit 不能在子集样本上跑，且缺依赖时抛 traceback

- 现象：演练沙盒里 `audit.py` 只能以 `AUDIT_FAIL v2_board_missing` 收场（fail-closed 正确），但没有 `--sample/--root` 之类入口，真实数据层的审计必须在 400 MB 全量快照 + board 层上跑；另外 `src/audit.py:13` 在缺 `store/snapshots/dt=*` 时直接 `IndexError`，不是错误码退出。
- 证据：演练 G1/G3；`python3 src/audit.py`（空沙盒）→ `IndexError: list index out of range`。
- 修复建议：①`SNAP` 改为函数内解析，缺失时 `print('AUDIT_FAIL no_snapshot'); sys.exit(2)`；②增加 `--root/--snapshot` 参数，允许在隔离根上跑（board 仍必须存在，不允许跳过）；③`board_audit` 缺 parquet 时错误码化（现已返回 `v2_board_missing`，只差顶层统一收口）。

## 5. 已成立、可以依赖的 fail-closed 行为

1. **归属边界**：`patch_of` 严格按 CST 时间戳切，T0 前 1 秒归旧 patch（A2）。
2. **不提前切主口径**：19.3 没有数据时 `G0=19.2`，即使日历已经写了 19.3（A3）。
3. **版本钉死**：报告版本与 patch 维表不一致 → 逐页 `no_version` 拦下（B1）；一致才 `RELEASE_OK`（B2）。
4. **页面口径**：页面主口径局数与 `G0.n_in_slice` 不一致 → `PAGE_CHECK_FAIL`（B3）。
5. **样本门降级**：单 patch < 5,600 → `exploratory_only`（D2）。
6. **G7 全套**：缺基线/字段不全/`reason` 空 → fail；同 slice 同 hash → pass；同 slice 异 hash → fail 且提示“不得靠更新基线掩盖”；异 slice → pass + `G7_SLICE_CHANGED` + 只写 `next`，正式基线不被自动改写（F1–F5、F7）。
7. **审计门**：产物不完整即 `AUDIT_FAIL`，不静默通过（G1）。
8. **隔离**：演练全程未写生产 `state/`、`raw/`（S0）。

## 6. 对 runbook 的修订建议（本次未改 runbook 正文）

| runbook 位置 | 建议 |
|---|---|
| §2.2 写 19.3 日历 | 增加“**同时**更新 `store/dim_v2/patch_calendar.csv`”一步，并跑 `CALENDAR_MISMATCH` 校验（GAP-07）；写明“写日历不等于切换发布口径”，在 GAP-01/02 修好前，T0 前不要提前写日历 |
| §3.1 fail-closed 清单 | 增加两行：`now < T0 且发布新版本` → 停；`config 与 patch 维表日历不一致` → 停 |
| §2.4 首个 19.3 快照 | 增加“检查 `meta.coverage_*` / `n_complete`；`coverage_start_source=unverified` 时不得晋级”（GAP-04/05 修好后才有字段可查） |
| §4.2 G5 | 把“完整 patch”的四条件写成可执行判定（局数+天数+采集日+覆盖率），并注明“有 2 个 patch 的数据 ≠ G5 已过” |
| 附录 A | 补 `G7 accept` 命令（GAP-06 修好后）；补“硬编码 patch 扫描”闸门 |
| 附录 B 第 12 条 | 实测 46 处，仍未闭环；建议直接升级为 P1 并给文件清单（见 GAP-08） |

## 7. 发布门禁实测（生产仓，只读 + 重建 manifest）

```text
$ python3 src/manifest.py
manifest 290 files
$ python3 src/audit.py
AUDIT_PASS slice 9286 placement_bad 0 unit_key_dup 0 item_key_dup 0 units_n0 74 time_eliminated missing 0 over 0
board 74288 board_matches 9286 board_pk_dup 0 board_units 624515 board_item_slots 904729 board_traits 759810
recomputed 1283 records
$ python3 src/release_check.py
RELEASE_OK | index.html; quick.html; guide.html; set19-stats.html; ... ; portal links closed;
manifest 290 files closed; hypotheses slice same source 528c5ab61f07899c;
qbudget d=0 q_current=0.1000 q_gate=0.0500;
leak_guard 29 artifacts clean (predictive+exposure, excluding reports/deviations.html)
$ python3 src/page_check.py
PAGE_CHECK PASS main_n=9286 pages=4
$ python3 src/leak_guard.py
LEAK_GUARD_PASS leak_guard 29 artifacts clean
```

说明：以上为 19.2 生产口径的回归门禁（`slice 9286`），用于证明“本次只加文档与测试”没有破坏发布链路；**它不能证明 19.3 可发布**——按 GAP-01/02/04/05，19.3 当天需要先修代码再跑同一组门禁。

## 8. 本次未覆盖（下次演练/切换前要补）

1. **数据层审计**：隔离样本无 board 层，`audit.py` 只在真实数据上跑过（GAP-09）。
2. **真实 19.3 首场**：T0 与完整版本号 `19.3.x` 尚未取得，日历写入仍是人工动作（GAP-03 未修前只能靠人）。
3. **官方榜**：`quick_official.py` / `official_gate.py` 需要 19.3 完整版本号，演练未跑（`OFFICIAL_STALE` 属预期）。
4. **H2b/H3b**：runner 与 PREREG 门槛冲突（两臂各 ≥5,600 vs 对照臂 ≥1,680）未在演练范围内，按 runbook §4.1 仍是“未运行”。
5. **回滚演练**：本次只覆盖“切换 + 发布门”，`§3.2 回滚到上一快照` 未做端到端演练（建议下一轮补：坏快照隔离 → 恢复 eval JSON → 只读复算 `AUDIT_PASS` → 停发）。
