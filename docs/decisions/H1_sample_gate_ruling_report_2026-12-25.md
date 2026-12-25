# H1 样本门口径裁决报告（方案 C，带护栏）

- 报告日期：2026-12-25（CST）
- 对应裁决：[DEC-2026-12-25-01-H1-sample-gate.md](DEC-2026-12-25-01-H1-sample-gate.md)
- 复算脚本：[h1_gate_recalc.py](h1_gate_recalc.py)
- 复算输出：[h1_gate_recalc_output.md](h1_gate_recalc_output.md)
- 性质：落地登记与复核报告；不改代码、不改任何既有判据数值

## 0. 结论摘要

1. **每臂 5,600 保留**；8,241 只作等臂 80% 功效校核，不入判据。
2. **19.2 的 H1 判级不变**：`exploratory_only`、`gate_met=false`；两臂 2,914 / 9,295 player-match（对局 2,810 / 6,485），较小臂差 **2,790 局**。
3. **新增 H1c**（跨 patch 合并计样本），前置写死：G5 两个完整 patch、各 patch 同号、Cochran Q / I² 与分层必须报告、r/L_v 变化必须重算 q-budget。
4. **H1b → `superseded_pending`**，原文保留；新条目 **H1b2（H1b′）** 替代，每臂门槛 5,600；旧 1,680/臂不就地修改。
5. **19.2 已见**：只有 `H1c-P`（仅 19.3 前瞻）可称严格预注册；`H1c-R`（含 19.2）只能作 exploratory/supportive，并必须做 S1–S7 敏感性对比。
6. **q-budget**：`r=9` 不变（代价比，不是检验数）；`N` 5→7；H1 判定族 `m=2`（H1b2、H1c；若重跑 H1 则 3）；`d=0` 时 `q_current=0.1000`、`q_gate=0.0500`。判据数值不变。
7. **未决项原文保留**：2,014 与 SE≈0.0508 不自洽；19.3 起始日与 `DA_KDA19` 留存未核；到样日期以采集恢复为前提；表内功效未计 BH 收紧属上界。

## 1. 落地清单

| 文件 | 变更 | 说明 |
|---|---|---|
| `experiments/PREREG.md` | 新增 `H1c`、`H1b2` 两节；H1b 加 `superseded_pending` 状态行 | 旧 H1b 原文保留；1,680 不就地改 |
| `experiments/registry.csv` | +`H1b2`、+`H1c` 两行 | `N` 5→7；H1b 历史无 registry 行，不追溯补行 |
| `docs/decisions/DEC-2026-12-25-01-H1-sample-gate.md` | 正式 DEC | 公式、代入值、数据来源、日期、签署 |
| `docs/decisions/H1_sample_gate_ruling_report_2026-12-25.md` | 本报告 | 结论摘要与验证记录 |
| `docs/decisions/h1_gate_recalc.py` | 复算脚本 | 只读；从仓内文件取值 |
| `docs/decisions/h1_gate_recalc_output.md` | 脚本输出 | 由脚本 `tee` 生成，可复跑 |
| `state/qbudget.json` | 由 `src/qbudget.py` 重算 | `N_total` 5→7；r/L_v/d/q 不变 |

## 2. 复算结果

### 2.1 现行 H1（只读）

| 项 | 值 | 来源 |
|---|---:|---|
| 切片 | 9,286 局；sha256 `528c5ab6…` | `eval/verdict.json` / `eval/hypotheses.json` |
| 两臂 player-match | 2,914 / 9,295 | `eval/hypotheses.json` |
| 两臂对局 | 2,810 / 6,485 | 同上 |
| Δ（95% CI） | −0.8528 [−0.9393, −0.7648] | 同上 |
| `gate_met` / `verdict` | false / exploratory_only | 同上 |
| G5 | 1 / 2，exploratory_only | `eval/verdict.json` |

### 2.2 5,600 推导

```
基础项 = (1.96 × 2.29 / 0.10)² = 2,014.57 → 文档取整 2,014
n_min = 2,014 × 2.75 = 5,538.5 → 5,600
```

- 5,600 保持；8,241 只作等臂 80% 功效校核。
- 精确基础项 2,014.57 与文档 2,014 差 0.6，不影响取整。

### 2.3 功效矩阵（上界；未计 BH 收紧）

| 口径 | 每臂 n | SE(Δ) | 功效 @Δ=−0.10 |
|---|---:|---:|---:|
| 独立两臂，D=1 | 5,600 | 0.0433 | 63.7% |
| 独立两臂，D=2.75 | 5,600 | 0.0718 | 28.5% |
| 总样本 5,600 等臂，D=1 | 2,800 | 0.0612 | 37.2% |
| 总样本 5,600 等臂，D=2.75 | 2,800 | 0.1015 | 16.5% |
| 上游 SE=0.0508 口径 | — | 0.0508 | 50.3% |

- 80% 功效所需每臂：D=1 约 8,241；D=2.75 约 22,664。
- 5,600/臂在 D=2.75 下只有约 28.5% 功效，说明它是**材料性门槛**，不是 80% 功效设计；边界结论必须标 `low_power`。
- 上游 0.0508 若当 SE(Δ)，隐含有效样本约 2,032，与 2,014 同量级；但 2,014 是两组比较中单组的量级，两独立臂还需乘 2，推导链不自洽。原文保留，不改 5,600。

### 2.4 q-budget

```
q_current = (1 − d/20) / (9 + 1 − d/20)
d = 0 → q_current = 0.1000
q_gate = min(0.05, 0.1000) = 0.0500
```

| 项 | 裁决前 | 裁决后 |
|---|---:|---:|
| r | 9 | 9（不变） |
| L_v | 20 | 20 |
| N | 5 | **7** |
| H1 判定族 m | — | **2**（H1b2、H1c；重跑 H1 则 3） |
| d | 0 | 0 |
| q_current | 0.1000 | **0.1000** |
| q_gate | 0.0500 | **0.0500** |

- `r` 是代价比，不是检验数；新增条目改变 `N` 与 `m`，不改变 `r`。
- 若把 `r` 误当检验数改为 11：`q_current=0.0833`，`q_gate` 仍 0.05；本轮不采纳，且 r 改动须单独 DEC。

### 2.5 当前缺口与到样条件

| 项 | 值 |
|---|---:|
| 门槛（每臂） | 5,600 |
| 较小臂对局 | 2,810 |
| 缺口（对局） | **2,790** |
| 较小臂 player-match | 2,914 |
| 缺口（player-match） | 2,686 |

| 情景 | 对照臂日增 | 补齐 2,790 局天数 |
|---|---:|---:|
| 保守 | 113 | 24.7 |
| 中性 | 176 | 15.9 |
| 乐观 | 299 | 9.3 |

- 情景锚点来自 `state/h1_accrual_forecast.md` §4.1（2026-12-20），不是承诺。
- 当前采集为 0（key 于 2026-12-23 01:30 写入后失效，12-25 无分区）；任何日期以 key 恢复并恢复日更为前提。

## 3. 两种口径

| 项 | `H1c-P` 仅 19.3 前瞻 | `H1c-R` 含 19.2 |
|---|---|---|
| 数据 | 19.3 及以后 | 19.2 + 19.3 |
| 严格预注册 | 是 | **否**（19.2 已见） |
| 确认性结论 | 满足门槛时可以 | **不可以** |
| 判级上限 | G5 满足后可脱离 exploratory_only | exploratory / supportive |
| 必须披露 | 逐 patch 分层、G5 | 19.3-only、合并、留一、固定/随机、含/不含 19.2、m=2/3、聚类/CR0 |

- `H1c-R` 的任何“显著”只能写成“含已见数据的探索性合并”，不得写成预注册通过。
- 若 `H1c-P` 与 `H1c-R` 不一致，以 `H1c-P` 为准；`H1c-P` 不可判定时，`H1c-R` 不能替代为 `pass`。
- 敏感性 S1–S7 见 DEC §3.2；任一符号反转或结论翻转，最终只能 `inconclusive` / `exploratory`。

## 4. 未决项（原文保留）

| 编号 | 原文 | 影响 |
|---|---|---|
| U1 | 2,014 上游推导与 SE≈0.0508 不自洽 | 本报告只复算，不改 5,600；不得用 0.0508 宣称功效达标 |
| U2 | 19.3 起始日与 DA_KDA19 留存未核 | H1b2/H1c 生效日与臂定义以官方 patch 页/维表实测为准 |
| U3 | 到样日期以采集恢复为前提 | 只给条件式缺口与情景，不给承诺日期 |
| U4 | 表内功效未计 BH 收紧属上界 | 表中功效均为上界，实际 ≤ 表中值 |

## 5. 脚本来源与运行记录

- 运行命令：`python3 docs/decisions/h1_gate_recalc.py`
- 输出文件：`docs/decisions/h1_gate_recalc_output.md`（由 `tee` 落盘）
- 输入：`eval/hypotheses.json`、`eval/verdict.json`、`config.json`、`experiments/registry.csv`、`state/qbudget.json`、`state/h1_accrual_forecast.md`
- 只读：脚本不写任何文件；输出由 shell 重定向落盘。
- **来源说明**：父任务的“原报告目录”在本沙盒不可见，脚本未从该目录复制；本脚本按裁决书公式在仓内重写，文件头与 DEC §4 均注明来源。所有数字来自仓内文件，未使用任何未落仓或合成数据。
- 可复现性：脚本无随机数、无时间依赖；同一输入重复运行输出一致（除 Markdown 渲染外无时间戳）。

## 6. 验证记录（manifest / audit / release_check）

> 本节为实际运行结果；HEAD 为提交后回执，见 CHANGELOG 与交付回执（HEAD 会随提交变化，不在文件内自引用）。

| 检查 | 命令 | 结果 |
|---|---|---|
| 预注册表 | `python3 src/prereg.py` | `PREREG OK N=7` |
| q-budget | `python3 src/qbudget.py` | `QBUDGET d=0 q_current=0.1000 q_gate=0.0500` |
| manifest | `python3 src/manifest.py` | `manifest 271 files` |
| audit | `python3 src/audit.py` | `AUDIT_PASS slice 9286 placement_bad 0 unit_key_dup 0 item_key_dup 0 units_n0 74 time_eliminated missing 0 over 0 recomputed 1283 records` |
| release_check | `python3 src/release_check.py` | `RELEASE_OK ... manifest 271 files closed; hypotheses slice same source 528c5ab61f07899c; qbudget d=0 q_current=0.1000 q_gate=0.0500` |
| live 工作区 | `git status --porcelain` | 提交后为 0 行 |
| live HEAD / 公开仓 HEAD | `git rev-parse HEAD` | 见交付回执与 CHANGELOG 行 |

## 7. 风险与下一步

| 风险 | 影响 | 处理 |
|---|---|---|
| 19.3 单 patch 达不到每臂 5,600 | `H1c-P` 不可判定 | 只报当前点估计与 CI，不判通过/失败；`H1c-R` 仅探索 |
| 19.3 移除 `DA_KDA19` | H1b2/H1c 臂定义不可执行 | 先验证维表与对局字段；未核前不宣称生效 |
| 采集 key 未恢复 | 到样日期无法估计 | 只给缺口 2,790 与情景；恢复后按日更补采 |
| 异质性高（I²≥50%） | 合并估计不可解释 | 不判 pass，只报分层；必要时改随机效应敏感性 |
| 19.2 已见导致选择偏差 | `H1c-R` 不可确认 | 严格版只用 `H1c-P`；`H1c-R` 明确标注非预注册 |

下一步（按优先级）：

1. 换 `state/riot.key` 后补采 12-24 02–23 与 12-25 空档，恢复日更；目标是把 19.2 较小臂从 2,810 补到 5,600（差 2,790 局）。
2. 19.3 到样前核两件事：起始日、`DA_KDA19` 是否留存；未核不得启动 H1b2/H1c。
3. 19.3 首个完整 patch 后，先跑 `H1c-P`（19.3-only）；若不可判定，再跑 `H1c-R` 并完整披露 S1–S7。
4. 若主控意图是把 q-budget 的 `r` 当作检验数改为 11，需另开 DEC；本轮不执行，`q_gate` 仍为 0.05。
