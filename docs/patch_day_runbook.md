# 19.3 补丁日切换手册（v2：演练后门禁口径）

适用范围：TFT 韩服逐局主口径，从 19.2 切到 19.3。JJC 走独立版本线（`jjc:19.19.x`），不在本手册内。
本手册只写操作步骤、判断条件、期望输出与人工边界；**所有阈值沿用 `config.json`、`experiments/PREREG.md`、`experiments/PREREG_19.3.md` 与现有脚本，不新增判据**。

| 项 | 值 |
|---|---|
| 手册版本 | v2（2027-01-01，19.3 切换演练收口后修订） |
| 依据 | `docs/patch-agnostic-contract.md` v1（C-01…C-23）、`docs/patch_193_drill_report.md`、`experiments/PREREG_19.3.md` v1.0、`docs/TFT-HARNESS-V1.md` §5.3/§5.4/§7.4 |
| 演练基线 | `python3 tests/drill_patch_193.py --root /tmp/patch193_drill` → **27 PASS / 0 GAP**；GAP-01…GAP-09 全部闭合 |
| 本版只改文档 | 不改 `src/**`、不改 `config.json`、不改 `experiments/registry.csv`、不写 `state/`、不写 `raw/` |

## 0.0 v1 → v2 的实质变更（先看这一张表）

| 主题 | v1 写法 | v2 口径（已由演练验证） |
|---|---|---|
| 发布取哪个 patch | 取日历末行 | **`patch_util.current_patch(at=now)` 按生效时刻取**；“日历末行”另立 `latest_patch()`，只供下一版准备，不作发布口径（C-05/C-06） |
| 未上线能不能发新版页 | 靠人记 | `release_check.py` 出 `prelaunch_version <page>` 并退出 1（C-05）；同时旧版页面仍可 `RELEASE_OK`（C-06） |
| 日历怎么写 | 只改 `config.json` | **双源**：`config.patch_calendar_ts` + `store/dim_v2/patch_calendar.csv`，由 `src/patch_calendar_check.py` 校验（C-02/C-03） |
| T0 写错怎么办 | 无校验 | `T0_SOURCE_MISSING` / `T0_TOO_LATE` / `T0_SUSPECT` / `CALENDAR_MISMATCH`，退出 2（C-03） |
| “完整 patch”怎么判 | 只看局数 ≥5,600 | 局数 + 自然日 ≥7 + 采集日 ≥3 + `coverage_ratio ≥0.70` + **起点可证**；`G5.n_patches = n_complete`（C-10…C-12） |
| 覆盖起点证据 | 无字段 | `meta.coverage_start_source / coverage_start / patch_alive_days / observed_days / collect_days / coverage_ratio / n_complete / G5_detail`（C-11/C-12） |
| G7 基线 accept | 手工 `cp` | **只走 `src/g7_accept.py --from --by --note [--reason]`**，成功后清 `next`；残留 `next` 会打 `G7_NEXT_PENDING`（C-17） |
| 版本钉死 | 46 处残留 | `src/check_hardcoded_patch.py` → `HARDCODED_PATCH_OK 0`，白名单外命中退出 2（C-09） |
| 审计入口 | 只能全量 | `src/audit.py --root <隔离根> --snapshot <快照目录>`；缺快照 `AUDIT_FAIL no_snapshot` 退出 2（C-19/C-20） |

---

## 0. 角色、时间锚点与硬约束

### 0.1 角色

| 代号 | 角色 | 负责范围 |
|---|---|---|
| OPS | 当班运维 | 采集、汇总、备份、回滚、发布开关、门禁串跑 |
| DATA | 数据/维表 | 公告原文、客户端原句、维表与别名、快照校验、日历双源与 T0 证据 |
| RES | 研究负责人 | 预注册、判级、完整 patch 判定、H2b/H3b |
| REL | 发布审阅 | 对外过期提示、偏差登记复核、报告版本钉死 |

同一个人可以兼多个代号，但每一步必须留下执行人和时间。

### 0.2 时间锚点与版本语义

| 记号 / 接口 | 含义 | 确定方式 |
|---|---|---|
| `T0` | 19.3 生效时刻（CST，含时区） | **只认 19.3 官方公告原文 + 首场 19.3 对局的 `game_datetime`**（C-03）；不得沿用 19.2 的 05:00，也不得用 PT 日期推算 |
| `D193` | `T0` 的 CST 日期 | `T0` 换算 |
| `D192` | 19.2 最后一个完整采集日 | 冻结时实际选中的最新 `dt=` 目录日期 |
| `ARCH` | 19.2 冻结归档目录 | `../tft_harness_archive/19.2_<D192>`（仓库外，避免进入 `manifest.json`） |
| `current_patch(at=…)` | **当前生效**的 patch（`start_cst/start_date <= at` 的最后一行） | `src/patch_util.py`；发布口径只能用它 |
| `latest_patch()` | 日历**末行**，可能尚未生效 | `src/patch_util.py`；只供“下一版准备”，**不得当发布口径** |
| `patch_alive_days` | patch 存活自然日数（`T0` 到 `as_of` 或下一 patch 起始前一天） | `eval.coverage_detail()` |
| `coverage_start_source` | 覆盖起点证据类型：`announcement` / `first_match` / `unverified` | `eval._coverage_start()`（C-11） |
| `n_complete` | 满足“完整 patch”五条件的 patch 数 | `eval.py`；`G5.n_patches` 直接取它 |
| `next` | `state/g7_baseline.next.json`（自动写，待人工 accept） | `eval.g7_gate()`（C-16/C-18） |

截至本手册落笔（2027-01-01），仓库内仍只有 19.1/19.2；`state/official/recent_versions.json` 最新为 `19.2.6144448`，**19.3 的生效时刻与完整版本号尚未取得**（官方无 19.3 页，下一补丁计划 2027-01-06 PT）。T-1 的第一件事就是把这两个值取到并登记，取不到就不能进入 T0。

### 0.3 本次切换的硬约束

1. 19.2 与 19.3 不混算：主口径只允许单 patch 切片，19.2 的数字冻结后不再改写。
2. patch 归属只按 `config.json.patch_calendar_ts`（CST）+ `game_datetime` 推断，`game_version` 不含版本号，不能当判据。
3. 不改阈值：`publish_min_matches=5600`、`publish_min_patches=2`、`stats.r=9`、`stats.loss_budget_lv=20`、`stats.q_target=0.05`、`bootstrap_B=2000`、`bootstrap_seed=20261216`、`min_n_unit=60`、`min_n_trait_bp=40`、`request_interval_sec=1.25` 全部保持（C-21）。
4. T0 当天不新增假设、不改 H2b/H3b 阈值、不改 H2/H3 的历史字段。
5. 任何“19.3 更强/更弱”的对外说法，在 G2、完整 patch 与 G5 未满足前都不成立。
6. **切换准备与演练不得写生产 `state/`、`raw/`**（C-23）；演练一律落 `/tmp` 隔离根。

### 0.4 门禁地图（命令 / 期望输出 / 退出码 / 失败码）

| # | 门禁 | 命令 | 通过输出 | 退出码 | 失败码与处置 |
|---|---|---|---|---|---|
| 1 | 依赖 + 日历 | `python3 src/preflight.py` | `PREFLIGHT_OK 5 deps` | 0 | 缺依赖退出 1 → `pip install -r requirements.txt`；日历不过退出 2 → 见 §1.2 |
| 2 | 日历双源 + T0 证据 | `python3 src/patch_calendar_check.py` | `T0_CHECK_OK CALENDAR_OK` | 0 | `CALENDAR_CHECK_FAIL N`（2）：`T0_SOURCE_MISSING` / `T0_SOURCE_INVALID` / `T0_TOO_LATE` / `T0_SUSPECT` / `CALENDAR_MISMATCH` |
| 3 | 版本钉死扫描 | `python3 src/check_hardcoded_patch.py` | `HARDCODED_PATCH_OK 0` | 0 | `HARDCODED_PATCH_FAIL N \| file=k …`（2）：改代码解析版本或进白名单（需说明） |
| 4 | 预注册 | `python3 src/prereg.py` | `PREREG OK N=7`（写入 19.3 三条行后为 `N=10`） | 0 | 重复 id / 非法 status / `min_n<5600` → 停，只改登记错误，不改阈值 |
| 5 | 评估 | `python3 src/eval.py` | `units … n <N> external 0 hash … verdict exploratory_only …` | 0 | G0/G2/G5/G7 任一 `fail` → 停，见 §2.4 |
| 6 | 假设 | `python3 src/hypotheses.py` | 写 `eval/hypotheses.json`，`meta.slice_sha256` 与切片同源 | 0 | 缺 `unit`/`verdict` → `qbudget` 会 `QBUDGET_FAIL` |
| 7 | q 预算 | `python3 src/qbudget.py` | `state/qbudget.json` 中 `d` 可复算 | 0 | `QBUDGET_FAIL`：键不在 registry、`d` 不可复算 |
| 8 | 审计 | `python3 src/audit.py [--root …] [--snapshot …]` | `AUDIT_PASS slice 9286 placement_bad 0 …` | 0 | `AUDIT_FAIL no_snapshot`（2）；`AUDIT_FAIL` + 具体项（1）→ 不发布 |
| 9 | 页面口径 | `python3 src/page_check.py` | `PAGE_CHECK PASS main_n=9286 pages=4` | 0 | `PAGE_CHECK_FAIL`：页面主口径 ≠ `G0.n_in_slice` |
| 10 | 泄漏守卫 | `python3 src/leak_guard.py` | `LEAK_GUARD_PASS leak_guard 29 artifacts clean` | 0 | `LK01_LEAK_FIELD_FORBIDDEN` → 停（D52） |
| 11 | 清单 | `python3 src/manifest.py` | `manifest 294 files` | 0 | 只在产物定稿后跑；跑完必须紧跟 `release_check` |
| 12 | 发布 | `python3 src/release_check.py [--now ISO8601]` | `RELEASE_OK \| calendar sources match; …; manifest 294 files closed; …` | 0 | `RELEASE_FAIL`（1）：`no_version` / `prelaunch_version` / `manifest_mismatch` / `qbudget_mismatch` / `portal_broken_links` |
| 13 | G7 accept | `python3 src/g7_accept.py --from state/g7_baseline.next.json --by <代号> --note "<说明>"` | `G7_ACCEPT_OK by=… accepted_at=… slice=<16位>` | 0 | `G7_ACCEPT_FAIL <code>`（2），码表见 §2.4.4 |
| 14 | 切换演练（回归） | `python3 tests/drill_patch_193.py --root /tmp/patch193_drill` | `汇总：PASS=27` / `缺口 0 个` | 0（0 只代表跑完） | 出现 GAP 即按 `docs/patch_193_drill_report.md` 定位；**新增门禁必须同步演练** |
| 15 | 回归用例 | `python3 -m pytest tests/test_patch_switch_193.py tests/test_patch_193_gaps_06_09.py tests/test_patch_193_gaps_fix.py tests/test_version_generalization.py -q` | 全 passed | 0 | 任一 failed 即停，切版本前必须先绿 |

---

## 1. T-1 预检

目标：把公告、维表、预注册、运行环境四件事在 `T0` 前固定下来。T-1 不做数据切换。

### 1.1 环境自检（OPS）

```bash
cd <仓库根>
python3 src/preflight.py            # 期望 PREFLIGHT_OK 5 deps
git status --porcelain | wc -l      # 期望 0（或只有已知 raw/ 未跟踪）
git log -1 --format='%H %ad %s' --date=iso
df -h .
du -sh raw/matches.json
stat -c '%a %n' state/riot.key
```

判断条件：

- `PREFLIGHT_OK`；它内部已经跑过 `patch_calendar_check.check_all()`，日历问题会以 `PREFLIGHT_FAIL calendar_check N`（退出 2）先暴露。
- `git status` 除已知 `raw/` 未跟踪文件外不应有代码改动；有就先说明再继续。
- 磁盘至少留 1 GB（`raw/matches.json` 约 234 MB，合并原子重写需要临时空间）。
- `state/riot.key` 权限 0600；development key 约 24 小时过期，T0 前必须换新，过期后采集 `AUTH_FAIL`（退出 2）。
- 备份合并文件：`cp raw/matches.json raw/matches.json.pre_patch_19.3`，并记 `sha256sum`。
- 版本监听基线：若 `state/last_versions.json` 仍是 `baseline_at: "test"`，先备份再重建：

```bash
mv state/last_versions.json state/last_versions.json.bak_test
python3 src/watch_version.py   # 首次写 BASELINE；之后新版本 exit 2 + NEW_VERSION
```

### 1.2 日历双源与 T0 证据（DATA）

**两处必须同时加 19.3，缺一处即 `CALENDAR_MISMATCH`**（C-02）：

1. `config.json` → `patch_calendar_ts`：`eval` 的归属口径。
2. `store/dim_v2/patch_calendar.csv`：`release_check` 的发布口径与 `setNN-stats.html` 文件名来源。

config 条目（字段一个都不能少，缺任一即 `T0_SOURCE_MISSING`）：

```json
{
  "patch": "19.3",
  "start_cst": "<T0，CST ISO8601，例 YYYY-MM-DDTHH:MM:SS+08:00>",
  "source_url": "<19.3 官方公告 URL>",
  "source_sha256": "<公告原文 sha256>",
  "first_match_ts": "<首场 19.3 对局 game_datetime 换 CST>",
  "verified_by": "DATA",
  "verified_at": "<核验时刻，CST ISO8601>"
}
```

- **不要写 `left_censored`**：19.1 是历史左删失才写它；19.3 若写 `left_censored=true`，`coverage_start_source` 会被判 `unverified`，直接触发 C-12（`n_complete=0`、G5 锁 `exploratory_only`）。
- `patch_calendar_pt_reference` 只有历史参照，不参与判级；不要自己减 16 小时凑 PT。

维表行（`season_label` 与 `official_version` 不能留空，否则 `CALENDAR_MISMATCH dim:<patch> missing_*`；`start_date` 必须等于 config `start_cst` 的 CST 日期）：

```csv
tft,tft:19.3,Set 19,<19.3 完整版本号>,<T0 的 CST 日期>,,<日期依据原句>,https://game.gtimg.cn/images/lol/act/img/tft/js/chess.js,<备注>
```

校验：

```bash
cd <仓库根>
python3 src/patch_calendar_check.py      # 期望 T0_CHECK_OK CALENDAR_OK
python3 src/preflight.py                 # 期望 PREFLIGHT_OK 5 deps
```

失败码与处置：

| 失败码 | 含义 | 处置 |
|---|---|---|
| `T0_SOURCE_MISSING <patch>:<field>` | 来源字段缺失/空串（`source_url`、`source_sha256`、`first_match_ts`、`verified_by`、`verified_at`、`start_cst`） | 补齐公告原句证据后重跑；**不许先上线后补证** |
| `T0_SOURCE_INVALID` | 时间字段解析不出 ISO8601 | 改成带时区的 ISO8601 |
| `T0_TOO_LATE` | `first_match_ts < start_cst`（首场对局早于生效时刻） | T0 写晚了：核对公告时刻，改 `start_cst` 并重跑 eval |
| `T0_SUSPECT` | `first_match_ts - start_cst > 24h` | 采集空窗过长或 T0 写早了：核对公告，不能靠“等到有对局”糊过去 |
| `CALENDAR_MISMATCH config:…` / `dim:…` / `only_in_config` / `only_in_dim` / `start_date` | 双源集合或日期/赛季标签不一致 | 同步两处；**两边都不得缺行** |
| `CALENDAR_MISMATCH dim:patch_calendar_missing` | 维表文件不存在 | 补 `store/dim_v2/patch_calendar.csv` |

> 24h 只是**采集窗口**，不是统计阈值、不是判级阈值；本手册不因此新增任何判据。

### 1.3 生效时刻语义与发布口径回放（REL）

三条硬规则：

1. 发布口径 = `current_patch(at=now)`，**不是** `latest_patch()`。
2. 提前把 19.3 写进日历，不会让 19.2 页面失去发布资格（C-06）；把 19.3 页面提前发出去会被 `prelaunch_version` 拦下（C-05）。
3. `release_check --now` 是**回放/演练开关**，只影响版本判定时刻，不改任何数据。

```bash
cd <仓库根>
python3 - <<'PY'
import sys; sys.path.insert(0, 'src')
import patch_util as p
print('current_patch(now)  =', p.current_patch())
print('current_patch(T0-1s)=', p.current_patch(at='<T0 前 1 秒>'))
print('current_patch(T0)   =', p.current_patch(at='<T0>'))
print('latest_patch()      =', p.latest_patch(), '  # 只供下一版准备，不作发布口径')
print('CAL 末两项          =', p.CAL[-2:])
PY
```

期望：`current_patch(T0-1s)` 仍是 `19.2`，`current_patch(T0)` 起为 `19.3`；`latest_patch()` 在日历写完 19.3 后立刻就是 `19.3`——**这正是不能拿它当发布口径的原因**。

回放实测（2027-01-01，19.2 生产口径，可原样复跑）：

```bash
python3 src/release_check.py --now 2026-12-20T00:00:00+08:00   # 期望 RELEASE_OK
python3 src/release_check.py --now 2026-12-15T00:00:00+08:00   # 期望 RELEASE_FAIL + prelaunch_version <page>
```

- 前者落在 19.2 生效期 → 报告写 19.2，`RELEASE_OK`。
- 后者落在 19.1 生效期 → 报告写的是尚未生效的 19.2，逐页 `prelaunch_version quick.html`（等）并退出 1。这就是“未到上线时刻不得发布新版”的可执行证明。

### 1.4 版本钉死扫描闸门（OPS + DATA）

```bash
cd <仓库根>
python3 src/check_hardcoded_patch.py     # 期望 HARDCODED_PATCH_OK 0
```

- 扫描对象：`TARGETS`（`collect_report/quick_report/portal/guide/decision_guide_page/deviations_page/name_resolve/lineup_model_check/model_v2/item_scores/filter_raw/store`）里出现的当前/历史 patch 标签字面量；注释行不算。
- 命中白名单 `WHITELIST`（当前 0 处）之外即退出 2。确需固定历史版本的地方（如 `19.2_meta_article.html` 不在 `TARGETS` 内）才考虑登记白名单，并写清理由。
- 切到 19.3 前这条必须是 0；否则会出现“数据 19.3、判定/报告写 19.2”的错配。

### 1.5 维表只读核对（DATA）

```bash
cd <仓库根>
python3 src/alias_check.py          # 期望退出 0；C1–C9 全过
python3 src/check_xwalk.py          # 期望退出 0；X1–X3 全过
python3 src/validate_schemas.py     # 期望 OK；wiki Set19 表仍为 94 个单位
python3 - <<'PY'
import csv
for name in ('dim_tft_unit', 'dim_tft_trait', 'dim_tft_item', 'dim_tft_augment'):
    rows = list(csv.DictReader(open(f'store/dim_v2/{name}.csv', encoding='utf-8-sig')))
    print(name, len(rows), sorted({r.get('patch_id') for r in rows}))
PY
```

判断条件：

- 新 patch 层每个实体必须有 `patch_id=tft:19.3`、`src_sha256`、`src_version`、`ingested_at`；缺一项就不能作为 19.3 维表。
- 改名只走别名：`dim_alias.csv` 只增不改；括号只改显示层；主键仍是 `game:etype:sid`。
- 跨线同名/跨 etype 多命中的进 `quarantine`，禁止自动合并；映射不到就保留 `unmapped`。
- 19.3 新实体未进 `dim_tft_unit_xwalk.csv` 时 `check_xwalk.py` 会失败——停线条件，不是警告。
- 仓库内仍**没有** dim_v2 TFT 表的生成器，也没有 `chess.js`/`equip.js` 原始快照；19.3 新实体必须在仓外取数、生成新 patch 层后再谈切换（附录 C 第 2 条）。

### 1.6 预注册与登记路线（RES）

19.3 的样本门已预注册：`experiments/PREREG_19.3.md`（`PREREG-19.3-01`，v1.0 冻结，2027-01-01），要点：

- 判据数值一个不改：`Δ ≤ −0.10`（H3 为 `−0.15`）、95% CI 上界 `< 0`、`q_gate = min(0.05, q_current)`。
- 新增的是**更严**的设计门 B（`n_a ≥ 5,907` 且 `n_b ≥ 13,633`）与产能门 C（19.3 语料 ≥19,521 局），**不放宽任何既有门槛**。
- 门 B/C 是预注册的**报告义务**，不在代码里；不得为了“看起来一致”去改 `eval/hypotheses.json` 的 `gate_met`/`verdict`。
- 写死结论：**在现有产能下，19.3 单 patch 本轮只能 `exploratory_only`**（乐观 1,021 局/天也未整季维持过）。

```bash
cd <仓库根>
python3 src/prereg.py
python3 - <<'PY'
import csv
rows = list(csv.DictReader(open('experiments/registry.csv')))
print('N=', len(rows))
for r in rows:
    print(r['id'], r['metric'], r['threshold'], r['min_n'], r['unit'], r['status'])
PY
```

判断条件：

- 当前 `PREREG OK N=7`；`H2b/H3b` 均为 `registered`，阈值 `-0.10` / `-0.15`，`min_n=5600`，`unit=player-match`。
- 不得改 H2/H3 的 metric/threshold/min_n 历史字段；H2/H3 的 `unit_invalid` 保持（D41/D42）。
- **U5 路线必须在跑数前定死**（二选一，跑完不许换）：
  - 路线 1：新增 `H1-193` / `H2-193` / `H3-193` 三行（`N_total=10`，19.3 家族 `m=3`）；
  - 路线 2：沿用既有 `H1b2/H1c/H2b/H3b` 行（`N_total=7`，`m=3`）。
- `N_total` 变化是**披露口径变化**，必须在报告与运行记录里写明。
- T0 当天不许新增假设；确需新增必须在看到 19.3 数据之前登记并写明替代关系。

### 1.7 备份与 key（OPS）

```bash
cd <仓库根>
cp raw/matches.json raw/matches.json.pre_patch_19.3
sha256sum raw/matches.json raw/matches.json.pre_patch_19.3
stat -c '%a %n' state/riot.key
```

---

## 2. T0 当天

顺序固定：**先冻结 19.2 → 再写日历双源 → 再让 19.3 对局进入评估 → 最后跑首个快照校验与发布门**。顺序颠倒就会出现“19.3 对局被算进 19.2”或“19.2 数字被 19.3 覆盖”。

### 2.1 冻结 19.2 快照与评估产物（OPS + RES）

选取“最后一个不含 19.3 对局的 `dt=` 目录”：

```bash
cd <仓库根>
D=$(ls -d store/snapshots/dt=* | sort | tail -1)
echo "$D"
python3 - "$D" <<'PY'
import csv, datetime, sys
D = sys.argv[1]
CST = datetime.timezone(datetime.timedelta(hours=8))
T0 = datetime.datetime.fromisoformat('<T0，CST ISO8601，必须来自 19.3 公告>')
ts = [datetime.datetime.fromtimestamp(int(r['game_datetime']) / 1000, CST)
      for r in csv.DictReader(open(D + '/matches.csv'))]
print('snapshot', D, 'matches', len(ts), 'max_game_datetime', max(ts), 'T0', T0)
print('CLEAN_19_2', max(ts) < T0)
PY
```

`CLEAN_19_2` 必须为 `True`；为 `False` 说明该目录已混入 19.3，改用前一个 `dt=`，**不要手工删行**。

冻结（仓库外，避免进入 `manifest.json`）：

```bash
BASE=${D##*/}
ARCH="../tft_harness_archive/19.2_${BASE#dt=}"
mkdir -p "$ARCH"
tar -czf "$ARCH/snapshot_eval.tgz" \
  "$D" eval/metrics.json eval/hypotheses.json eval/verdict.json \
  eval/slice.json eval/slice_mixed.json config.json store/dim_v2/patch_calendar.csv \
  state/qbudget.json state/g7_baseline.json reports
sha256sum "$ARCH/snapshot_eval.tgz" > "$ARCH/SHA256SUMS"
cat "$ARCH/SHA256SUMS"
```

同时落一份边界账：

```bash
python3 - "$D" <<'PY' | tee "$ARCH/patch_counts.txt"
import collections, csv, sys
sys.path.insert(0, 'src')
import patch_util
D = sys.argv[1]
c = collections.Counter()
for r in csv.DictReader(open(D + '/matches.csv')):
    c[patch_util.patch_of(int(r['game_datetime']))] += 1
print('patch_counts_CST', dict(c))
PY
chmod -R a-w "$ARCH"
```

判断条件：

- 冻结目录里的 19.2 计数必须与 `eval/metrics.json.meta.patch_counts['19.2']` 一致。**当前实测（2027-01-01）**：快照 `dt=2026-12-24`、19.2 `9,286`、19.1 `3,975`；日更若恢复会继续增长，**冻结时必须以实际读数为准，不能照抄**。
- 冻结后 19.2 的数字只读；后补采的 19.2 对局不追写冻结归档，只在偏差登记里写“冻结后新增”。
- `ARCH/SHA256SUMS` 必须写进 T0 执行记录。
- 归档里额外带上 `store/dim_v2/patch_calendar.csv` 与 `state/g7_baseline.json`，回滚时才能把“发布口径”和“复现基线”一起还原。

### 2.2 写日历双源并验证隔离（OPS + DATA）

按 §1.2 同时写 `config.json` 与 `store/dim_v2/patch_calendar.csv`，然后：

```bash
cd <仓库根>
python3 src/patch_calendar_check.py    # 期望 T0_CHECK_OK CALENDAR_OK
python3 src/preflight.py               # 期望 PREFLIGHT_OK 5 deps
python3 -c "import sys; sys.path.insert(0,'src'); import patch_util; print(patch_util.CAL[-3:], patch_util.current_patch(), patch_util.latest_patch())"
```

判断条件：

- 日历末项必须是 `('…','19.3')`，且与官方公告完全一致；`CALENDAR_OK` 必须来自脚本，不许口头确认。
- 19.3 首场对局必须 `>= T0`；T0 当天 00:00–T0 之间的对局仍算 19.2，这是正确行为，不能为了“整天都算 19.3”把 `start_cst` 改成 00:00。
- 写日历**不等于**切换发布口径：`current_patch()` 在 T0 前仍是 19.2，19.2 页面照常可发（C-06）。

写日历前若 `raw/matches.json` 已可能出现 19.3 对局，先只读确认；有候选但日历还没写，**必须在任何 `eval.py` 之前停下**：

```bash
python3 - <<'PY'
import datetime, json
CST = datetime.timezone(datetime.timedelta(hours=8))
T0 = datetime.datetime.fromisoformat('<T0>')
ms = json.load(open('raw/matches.json'))
cand = [m for m in ms if datetime.datetime.fromtimestamp(m['info']['game_datetime'] / 1000, CST) >= T0]
print('candidates_since_T0', len(cand))
if cand:
    print('min', min(m['info']['game_datetime'] for m in cand),
          'max', max(m['info']['game_datetime'] for m in cand))
PY
```

### 2.3 采集切换的时间点（OPS）

采集脚本本身**没有 patch 开关**：`scripts/daily_collect.sh` 的窗口是 `--date` 当天 00:00 CST 起，patch 归属在读取时由 `patch_util.patch_of(game_datetime)` 决定。因此：

- T0 00:10 的默认任务采的是前一天（全 19.2），不需要改参数。
- T+1 00:10 的默认任务采 T0 当天，窗口天然包含 00:00–T0 的 19.2 与 T0 之后的 19.3；**这是预期混合，不要清理**。
- 若要在 T0 当晚就拿到部分 19.3 数据，必须在 `T0` 之后手工跑；**不要在 T0 之前用 `--date D193` 跑**，否则 `raw/by_puuid/D193/` 的 id 缓存会在换版前定死，之后同日期重跑 `new=0`，19.3 对局会被漏掉。

误跑后的处置（脚本不删任何 raw）：

```bash
cd <仓库根>
mv raw/by_puuid/<D193> raw/by_puuid/<D193>_prelaunch
./scripts/daily_collect.sh --date <D193> --cap 600 --budget-sec 1800
```

正常流程：

```bash
./scripts/daily_collect.sh --dry-run --date <D193>
./scripts/daily_collect.sh --date <D193> --cap 600 --budget-sec 1800
cat state/daily_collect/<D193>.json
grep -E 'DAILY_COLLECT_|MERGED|RUN_LOG' logs/daily_collect_<D193>.log | tail
```

判断条件：

- `exit_code=0`，`reason` 为 `ok` 或 `budget_exhausted`；`new>0`。
- `AUTH_FAIL`（退出 2）立即停，不重试，换 key；`MERGE_GUARD_FAIL`（退出 4）立即停，不许用 `MERGE_ALLOW_SHRINK=1` 绕过；`RUN_BUSY`（退出 3）等对方结束。
- 采集与 `run_all.sh` 共用 `.run.lock`，不要并发。
- **当前事实（2027-01-01）**：`state/riot.key` 自 2026-12-23 01:30 未更换，连续 401；2026-12-25 13:20 起平台额度 4008 阻断派发，12-26 至 12-31 日更与 0 点分派均无产出，raw 保持 13,261。额度与 key 未恢复前，19.3 采集不可能开始（附录 C 第 1 条）。

### 2.4 首个 19.3 快照与校验（OPS + DATA + RES）

按依赖顺序单独跑；`manifest.py` 放到 2.4.5 最后（它要给产物定稿）：

```bash
cd <仓库根>
python3 src/filter_raw.py
python3 src/store.py
python3 src/eval.py
python3 src/hypotheses.py
python3 src/qbudget.py
python3 src/audit.py
```

#### 2.4.1 快照层（`store/snapshots/dt=<D193>/validation.json`）

| 检查 | 通过条件 | 失败动作 |
|---|---|---|
| `status` | 不是 `fail`；`warn` 允许，且只应来自 C5 | `fail` 停线，逐项看 C1–C12 |
| C1 名次均衡 | 1–8 每个名次各出现 `n_matches` 次 | 停 |
| C2 单赛季 | 快照内 `tft_set` 只有 1 个值 | 停；若为 20 见 §3.6 |
| C3 单队列 | `queue_id` 只有 1100 | 停 |
| C4 八人 | 每局参与者恰好 8 | 停 |
| C5 强化 | 全空时 `warn`，不是故障（D33：无合规数据源） | 不阻断，但不得做强化使用率 |
| C6 等级 | 全部在 1–11 | 停 |
| C7 单位键 | `(match_id,puuid,unit_seq)` 碰撞 0 | 停 |
| C8 装备键 | `(match_id,puuid,unit_seq,item_slot)` 碰撞 0 | 停 |
| C9 装备自洽 | `item_n` 与 `items` 一致，`items.csv` 行数 = `item_n` 之和 | 停 |
| C10 淘汰时点 | 无缺失、无超过 `game_length+0.5s` | 停 |
| C11 左连接 | `units_n=0` 人数 = 无单位行人数，参与者 = 8×局数 | 停 |
| C12 死字段 | `total_damage_to_players` / `players_eliminated` 未写入快照 | 停 |

同时核对 `filter.json`：`kept` 必须等于快照局数；`dropped` 里的 queue/set/8 人过滤计数要能解释。`check_raw.py` 看的是 `raw/matches/` 全量（含未过滤旧文件），不能拿它的 `sets/queues` 当快照口径。

#### 2.4.2 评估层：覆盖证据与 `n_complete`（RES）

`eval.py` 会把覆盖证据写进 `meta`，并让 `G5.n_patches = n_complete`。首个 19.3 快照必须逐项对下表：

| 字段 | 期望（首个 19.3 快照） | 不符合时 |
|---|---|---|
| `meta.patch` | `19.3` | 没切过去：查日历双源与采集 |
| `meta.patch_counts` | 含 19.1/19.2/19.3；19.2 与冻结值一致 | 不等先停发布：区分“冻结后补采旧 19.2”（登记偏差）与“重采/污染”（拒绝） |
| `meta.t0_check.status` | `pass`，`failures=[]` | `fail` → 先修 T0 证据（§1.2），任何发布数字作废 |
| `meta.coverage_start_source` | `announcement`（首选）或 `first_match` | `unverified` → 触发 C-12：`n_complete=0`、G5 锁 `exploratory_only` |
| `meta.coverage_start` | `T0` 的 ISO 串（`announcement`）或 `first_match_ts`（`first_match`） | 与日历条目不一致即停 |
| `meta.patch_alive_days` | `(as_of − T0.date()).days + 1` | 用 `as_of` 反算复核 |
| `meta.observed_days` | 19.3 出现过的 CST 自然日数 | 小于预期说明采集中断 |
| `meta.collect_days` | 与 `observed_days` 同源（见下“已知实现事实”） | 不能用它证明确有采集 |
| `meta.coverage_ratio` | `min(1, observed_days / patch_alive_days)`，要求 `≥0.70` | `<0.70` → `G5_detail` 的 `reasons` 含 `coverage_ratio_lt_0.70` |
| `meta.n_complete` | 首个 19.3 快照通常为 `1`（只有 19.2 完整） | `0` → 主口径起点 `unverified`，查 §1.2 |
| `gates.G5_patches` | `{n_patches: 1, need: 2, status: exploratory_only}` | `n_patches≥2` 但 `n_complete<2` 即代码回归，停 |
| `gates.G5_detail.patches` | 每个 patch 的 `matches/observed_days/collect_days/patch_alive_days/coverage_ratio/coverage_start_source/complete/reasons` | 缺字段即回归 |
| `verdict.downgrade_reason` | `coverage_start_unverified` 或 `t0_check_failed`（仅当触发） | 出现即降级，不得晋级 |

**已知实现事实（必须在记录里写明）**：`coverage_detail()` 里 `collect_days = len(dates)`（`src/eval.py`），与 `observed_days` **同源、恒相等**。因此“采集日 ≥3”在“自然日 ≥7”自动满足，**它不能证明“确有采集”**。要证明采集存在，必须另附 `raw/incremental/dt=*/hour=*/_SUCCESS` 分区清单作外部佐证：

```bash
cd <仓库根>
find raw/incremental -name _SUCCESS | sed 's#/hour=.*##' | sort | uniq -c | tail -30
find raw/incremental -name _SUCCESS -newermt '<D193>' | wc -l
```

参考读数（19.2 冻结时 `eval/metrics.json`）：`matches=9,286`、`observed_days=7`、`collect_days=7`、`patch_alive_days=9`、`coverage_ratio=0.7778`、`coverage_start_source=announcement`、`complete=true`；19.1 `unverified`、`reasons=[n_lt_min, coverage_start_unverified]`、`complete=false`；`n_complete=1`。

#### 2.4.3 假设与 q 预算（RES）

```bash
cd <仓库根>
python3 - <<'PY'
import json
h = json.load(open('eval/hypotheses.json'))
print('meta', h['meta'])
for k in ('H1', 'H2', 'H3'):
    v = h[k]
    print(k, v['delta'], v['ci'], v['n_matches_a'], v['n_matches_b'], v['gate_met'], v['verdict'])
q = json.load(open('state/qbudget.json'))
print('d', q['d'], 'q_current', q['q_current'], 'q_gate', q['q_gate'])
PY
```

判断条件：

- `meta.slice_sha256` 与 `eval/slice.json` 实际 sha256 一致；`meta.result_hash` 与 `eval/metrics.json.result_hash` 一致。
- H2/H3 仍是 `unit_invalid`；H1 在首个快照只能是 `exploratory_only`。
- `d=0`、`q_current=0.1000`、`q_gate=0.0500`（前提：G2 未过、无假设过门）。若 `d>0`，逐条核对是哪条假设、样本门是否真满足；首个快照不允许默认接受 `pass`。
- 19.3 的 `gate_met`/`verdict` 只按代码值与 PREREG_19.3 §8.2 表读；门 B/C 与 `low_power` 是**报告义务**，不写进 `eval/hypotheses.json`。

#### 2.4.4 G7 基线：`next` → 正式 accept（OPS，人工签署）

`eval.py` 在切片变化时只写 `state/g7_baseline.next.json`（`warning=G7_SLICE_CHANGED`），**绝不自动改正式基线**（C-16/C-18）。19.3 首个快照必然换切片，因此必须走一次人工 accept：

```bash
cd <仓库根>
python3 - <<'PY'
import json
n = json.load(open('state/g7_baseline.next.json'))
print({k: n[k] for k in ('slice_sha256', 'result_hash', 'recorded_at', 'reason')})
print('deviations', n['deviations'])
PY
python3 src/g7_accept.py --from state/g7_baseline.next.json --by DATA \
  --note "19.3 首个快照切换基线；切片 <N> 局，reason/deviations 已复核" \
  [--reason "可选的覆盖原因"]
python3 src/eval.py     # 复跑：期望 G7 pass、无 warning
```

- 期望输出：`G7_ACCEPT_OK by=DATA accepted_at=<ISO> slice=<16位>`，且 `state/g7_baseline.next.json` **已不存在**（脚本成功后自行删除）。
- 失败码（退出 2，且**不改正式基线、不删 next**）：

| 失败码 | 处置 |
|---|---|
| `missing_by` / `missing_note` | 补 `--by` / `--note`，不许留空签署 |
| `reason_empty` | `--reason` 传了空串；要么不传，要么给非空原因 |
| `next_missing` | 没有待签的 next（可能已 accept 或被误删）：重新跑 `eval.py` 生成 |
| `next_unreadable` / `next_not_object` | next 文件损坏：隔离后重跑 `eval.py` |
| `next_incomplete missing=…` | next 缺 `slice_sha256/result_hash/recorded_at/reason/deviations`；查 `eval.py` 版本是否落后 |
| `next_reason_empty` / `next_deviations_invalid` | next 的 reason 为空 / deviations 非 list：查写出方 |
| `slice_missing` | 缺 `eval/slice.json`：先跑 `eval.py` |
| `slice_mismatch next=… current=…` | next 与当前切片不同源：**先确认哪份数据才是主口径**，不要硬签 |
| `baseline_write_failed …` | 磁盘/权限问题；修环境后重签 |

- **禁止**用 `cp state/g7_baseline.next.json state/g7_baseline.json` 代替：手工 cp 没有 `accepted_by/accepted_at/accepted_note`，且 next 会残留（GAP-06 已修，演练 F6 覆盖）。
- `eval.py` 若检测到残留 `next`，会打 `G7_NEXT_PENDING …`（不阻断，只提醒）；看到就必须处理，不许带着残留发布。

#### 2.4.5 审计、页面、清单与发布门（OPS + REL）

```bash
cd <仓库根>
python3 src/audit.py                     # 期望 AUDIT_PASS slice <N> placement_bad 0 …
python3 src/leak_guard.py                # 期望 LEAK_GUARD_PASS …
python3 src/page_check.py                # 期望 PAGE_CHECK PASS main_n=<N> pages=4
python3 src/check_hardcoded_patch.py     # 期望 HARDCODED_PATCH_OK 0
python3 src/manifest.py                  # 定稿清单（doc/产物改过才需要重跑）
python3 src/release_check.py             # 期望 RELEASE_OK …
```

隔离/子集审计（切换演练、回滚演练用，400 MB 全量快照不方便时）：

```bash
python3 src/audit.py --root /tmp/audit_subset            # 缺快照：AUDIT_FAIL no_snapshot（退出 2）
python3 src/audit.py --snapshot store/snapshots/dt=2026-12-24
```

判断条件：

- `AUDIT_PASS` 且重点看：`external_in_main_slice 0`、`placement_closure`、`recompute_mismatch`、`hypotheses_slice_hash_mismatch`、`item_key_collision`、`board_*` 全无失败项。
- `audit.py` 只读；**产物不完整必须 `AUDIT_FAIL`**，不得静默通过（C-19）。缺快照给 `AUDIT_FAIL no_snapshot`，不是 traceback（C-20）。
- `manifest` 文件数会随文档/产物增减（当前 294）；`release_check` 报 `manifest N files closed` 才算闭合。
- `RELEASE_OK` 里必须同时看到 `calendar sources match`、逐页文件名、`manifest … closed`、`hypotheses slice same source`、`qbudget d=…`、`leak_guard … clean`。
- 首个 19.3 快照的 `verdict` 应为 `exploratory_only`；出现 `pass` 立即停，查 qbudget 与假设。

### 2.5 官方榜与过期提示（OPS + REL）

`reports/quality.html` 的 `F_patch_mix` 在双 patch 期会是 `warn`，属预期；`F_patch_mix_PT_参照` 只看不判。`OFFICIAL_STALE` 不是数据故障，但官方榜不能用于当天结论。刷新官方榜必须显式带 19.3 完整版本号：

```bash
TFT_VERSION=<19.3 完整版本号> python3 src/quick_official.py
python3 src/official_gate.py
```

玩家可见的过期提示模板见 §4.3。

---

## 3. 完整 patch 判定与判级

### 3.1 “完整 patch”的五个条件（`src/eval.py` 的 `coverage_detail()`）

| 条件 | 判据 | `reasons` 码 | 说明 |
|---|---|---|---|
| 局数 | `matches ≥ publish_min_matches = 5,600` | `n_lt_min` | 指该 patch 的对局数，不是两臂之和 |
| 观测自然日 | `observed_days ≥ 7` | `observed_days_lt_7` | 该 patch 出现过的 CST 自然日数 |
| 采集日 | `collect_days ≥ 3` | `collect_days_lt_3` | **实现同源缺陷**：`collect_days = len(dates)` 与 `observed_days` 恒相等 → 必须另附 `raw/incremental/**/_SUCCESS` 佐证 |
| 覆盖率 | `coverage_ratio ≥ 0.70` | `coverage_ratio_lt_0.70` | `min(1, observed_days / patch_alive_days)` |
| 起点可证 | `coverage_start_source ∈ {announcement, first_match}` | `coverage_start_unverified` | `unverified` 时 `complete` 恒 false |

`n_complete` 与 G5：

```
n_complete = 0                                     若主口径 patch 起点 unverified
           = #{ p : coverage_detail[p].complete }  否则
G5 = pass ⇔ n_complete ≥ publish_min_patches(2) 且未锁 exploratory
```

### 3.2 `coverage_start_source` 三态与备料

| 形态 | 需要落地的字段 | 后果 |
|---|---|---|
| `announcement`（首选） | 19.3 条目的 `source_url`、`source_sha256`、`verified_by`、`verified_at` 四项全非空（或显式 `coverage_start_source=announcement`） | `coverage_start` = `T0`；可计 `n_complete` |
| `first_match`（退路） | `first_match_ts` 非空 | `coverage_start` = `first_match_ts`；可计 `n_complete` |
| `unverified`（禁用） | `left_censored=true` 或显式 `coverage_start_source=unverified` | C-12：`n_complete=0`、G5 锁 `exploratory_only`、`verdict.downgrade_reason=coverage_start_unverified` |

19.2 里 19.1 是 `left_censored=true`，所以 19.1 永远不计入 `n_complete`；19.3 必须复刻 19.2 的证据形态（公告四件套 + 首场时间）。

### 3.3 G5 与 19.3：为什么首轮只能是 `exploratory_only`

- G5 只数完整 patch，`need=2`。19.2 已经是 1 个完整 patch；19.3 完整后才可能到 2。
- 即使 `n_complete=2`，还要过 PREREG_19.3 的门 A（每臂 ≥5,600）、门 B（`5,907 / 13,633`，`MDE80 ≤ 0.10`）与效应量、BH、`top4` 同号。
- PREREG_19.3 §5.2 已写死：门 B 需要 19.3 语料 19,521 局（22 天口径 887 局/天），乐观上限 1,021 局/天也只在“22 天且天天满速”才勉强够；**当前产能下 19.3 单 patch 本轮只能 `exploratory_only`**。
- 结论写法：`n_complete=1` 或门 B 未达 → 一律写“证据等级上限 `exploratory_only`”，不得把“有 2 个 patch 的数据”写成“G5 已过”。
- 校准层：`calibration.status=frozen` 时发布级最高“观察”；σ_ξ 需 ≥3 个完整 patch 才可能 `calibrated`。G5 过 2 个 patch 不等于可以写“推荐”。

### 3.4 H2b/H3b 什么时候可以跑

同时满足才允许出数（PREREG 写死）：

1. 数据只取 19.3 单 patch 切片；禁止在 19.2 上事后宣称 H2b/H3b 通过。
2. 19.3 是“完整 patch”（§3.1 五条件）；H3b 对照臂 ≥1,680 玩家-局；总样本按 G2 的 5,600 局门槛。
3. `python3 src/hypotheses_b.py --patch 19.3 --allow-patch` 可跑：默认 `--patch 19.2` 时直接输出 `H_B_NOT_ACTIVE`，这是设计行为，不是故障。
4. `qbudget` 能复算 `d`，`prereg` 仍 `OK`。

判定口径（不得改）：

- H2b：`Δ ≤ -0.10` 且 95% CI 上界 <0 且同局配对佐证同号 → `pass`；否则 `inconclusive`。
- H3b：`Δ ≤ -0.15` 且 95% CI 上界 <0 且等级 8/9 层内均不反转 且佐证同号 → `pass`；否则 `inconclusive`。
- 撤回触发：H2b 的 Δ>-0.10 / CI 含 0 / 两口径符号冲突；H3b 另加等级 8 或 9 层内 Δ>0。
- 区间：对局簇自助 `B=2000`、`seed=20261216`；同局配对用 MH 权重作佐证，必须同号。

### 3.5 首个 19.3 快照的判级下限

- `G2` 未到 5,600：只出 exploratory；H1/H2b/H3b 都不判 `pass`。
- `G2` 到了但 `n_complete<2`：整体仍 `exploratory_only`。
- 首个快照若 G2 未过，`d` 应为 0、`q_current=0.1000`；若 G2 已过且 `d>0`，逐条核对假设是否真的过门，不得默认接受。
- H2b/H3b 未运行前不要把它们的键写进 `eval/hypotheses.json`，否则 `qbudget` 会因缺 `unit/verdict` 直接 `QBUDGET_FAIL`。

### 3.6 新赛季（Set 20）分支

| 情况 | 判定 | 动作 |
|---|---|---|
| 19.3 仍是 Set 19 | 快照 `unique(tft_set) == {19}` | 19.2 是第 1 个完整 patch，19.3 是第 2 个；G5 具备数据条件，但仍需门 A/B 与效应量 |
| 19.3 换到 Set 20 | 快照出现 `tft_set=20`；`store.py`/`filter_raw.py` 硬编码 `set==19` 会把 20 全丢，最终 `no valid matches after filter` | 立即停采集/评估；19.2 属上一季不计入；先改 set 过滤与维表，再重新定义新季基线 |

---

## 4. 失败与回滚

### 4.1 fail-closed 清单

| 信号 | 判断条件 | 必须停？ | 动作 | 谁 |
|---|---|---|---|---|
| `PREFLIGHT_FAIL calendar_check N` / `CALENDAR_CHECK_FAIL N` | 日历双源或 T0 证据不过 | 是 | 按 §1.2 失败码表修；修前不跑 eval | DATA |
| `HARDCODED_PATCH_FAIL N` | 发布链路有写死 patch 字面量 | 是 | 改成 `patch_util` 解析；白名单需写明理由 | OPS+DATA |
| `RELEASE_FAIL prelaunch_version <page>` | 页面写了尚未生效的 patch | 是（不发） | 撤下该页或等 T0；不得改 `--now` 绕过 | REL |
| `RELEASE_FAIL no_version <page>` | 页面缺当前生效 patch 版本号 | 是 | 重生成页面 | REL |
| `DAILY_COLLECT_AUTH_FAIL` / 退出 2 | 401/403 | 是 | 换 `state/riot.key`（0600），不自动重试 | OPS |
| `MERGE_GUARD_FAIL` / 退出 4 | 既有语料或回填对局会丢 | 是 | 不绕过；核对 `raw/matches` 与 `raw/matches_riot` | OPS+DATA |
| `RUN_BUSY` / 退出 3 | `.run.lock` 被占用 | 是（等待） | 等对方结束，不并发 | OPS |
| `no valid matches after filter` | `store.py` 过滤后为空 | 是 | 查 raw 与 set/queue/8 人；不要绕过 | DATA |
| `validation.json status=fail` | C1–C4、C6–C12 任一 fail | 是 | 停，逐项定位 | DATA |
| C5 `warn` | 强化全空 | 否 | 继续，但禁止强化指标 | DATA |
| 19.2 计数变化 | 首个 19.3 快照里 19.2 ≠ 冻结值 | 是（先停发布） | 区分冻结后补采（登记偏差）与重采/污染（拒绝） | DATA |
| `G0.patch != 19.3` | 切片仍是 19.2 | 是 | 不发布；查日历与采集 | RES |
| `G0.status=fail` / `meta.t0_check.status=fail` | T0 证据校验不过 | 是 | 先修 T0；该批数字作废 | DATA+RES |
| `coverage_start_source=unverified` | 起点不可证 | 否（降级） | `n_complete=0`、G5 锁 exploratory；按 §3.2 补证据后重跑 | RES |
| `G5.n_patches` 与 `n_complete` 不一致 | 代码回归 | 是 | 停，查 `g5_patches`/`coverage_detail` | RES |
| `AUDIT_FAIL no_snapshot` | 缺 `store/snapshots/dt=*` 或 `--snapshot` 指错 | 是 | 先 `store.py`；隔离演练用 `--root/--snapshot` | OPS |
| `AUDIT_FAIL`（其他） | 任一审计项失败 | 是 | 不发布；查复算/键/覆盖/board | RES+OPS |
| `G7_ACCEPT_FAIL <code>` | accept 前置校验不过 | 是 | 按 §2.4.4 码表处置；**不许 `cp` 绕过** | OPS |
| `G7=fail/result_hash_mismatch` | 同 slice 但结果指纹不同 | 是 | 查确定性（哈希随机化/装备排序）；不得改基线掩盖 | RES |
| `G7_NEXT_PENDING` | 有残留 next | 否（提醒） | 复核后 `g7_accept` 或隔离；不许带残留发布 | OPS |
| `QBUDGET_FAIL` | 缺 unit/verdict、unit 与 registry 不一致 | 是 | 停；查 `hypotheses.json` 与 registry | RES |
| `PREREG FAIL` | 重复 id、非法 status、`min_n<5600` | 是 | 停；只改登记错误，不改阈值 | RES |
| `RELEASE_FAIL`（其他） | manifest 哈希不闭合、qbudget 不一致、入口断链 | 是 | 停发布；先修产物并重跑 `manifest.py` | OPS |
| `OFFICIAL_GATE WARN` / `OFFICIAL_STALE` | 官方榜不是今天或版本不是 19.3 | 否（阻断官方榜结论） | 页面标过期，不用旧榜 | OPS |
| `F_patch_mix warn` | 双 patch 共存 | 否 | 预期；主口径仍按 G0 单 patch | DATA |
| G2 `<5600` | 单 patch 样本不足 | 否（降级） | 只出 exploratory，不写“显著” | RES |
| 快照 `tft_set != 19` | 出现 20 或其他 | 是 | 见 §3.6；先停采集与评估 | DATA+RES |

### 4.2 回滚到上一快照

前置：先确认没有管线在写。不要对正在 `finally` 合并的 `expand.py` 直接 `SIGKILL`。

```bash
cd <仓库根>
flock -n .run.lock true && echo LOCK_FREE || echo LOCK_BUSY
pgrep -af 'src/(expand|store|eval|hypotheses|qbudget|audit|release_check)\.py' || true
```

1. **隔离坏快照，不删除**：

```bash
BAD="store/snapshots/dt=<坏日期>"
mv "$BAD" "${BAD}_rejected_$(date +%Y%m%dT%H%M%S)"
```

2. **恢复评估 JSON 与发布口径文件**（从 `ARCH` 解出的副本；2.1 的 tar 里已含 `store/dim_v2/patch_calendar.csv` 与 `state/g7_baseline.json`）：

```bash
ARCH="../tft_harness_archive/19.2_<D192>"
mkdir -p /tmp/restore_192
tar -xzf "$ARCH/snapshot_eval.tgz" -C /tmp/restore_192
cp /tmp/restore_192/eval/metrics.json eval/metrics.json
cp /tmp/restore_192/eval/hypotheses.json eval/hypotheses.json
cp /tmp/restore_192/eval/verdict.json eval/verdict.json
cp /tmp/restore_192/eval/slice.json eval/slice.json
cp /tmp/restore_192/eval/slice_mixed.json eval/slice_mixed.json
cp /tmp/restore_192/store/dim_v2/patch_calendar.csv store/dim_v2/patch_calendar.csv
cp /tmp/restore_192/state/g7_baseline.json state/g7_baseline.json
```

3. **只读复算**：`python3 src/audit.py` 必须重新 `AUDIT_PASS`；`python3 src/patch_calendar_check.py` 必须 `T0_CHECK_OK CALENDAR_OK`（回滚要连发布口径一起回）。这一步只证明回滚后的 19.2 自洽，不产生 19.3 结论。

4. **raw 只在上一步对不上时才动**。合并是原子替换且带只增不减守卫；正常失败不需要还原 `raw/matches.json`：

```bash
sha256sum raw/matches.json
# 与 T-1 备份比对；不一致才还原
cp raw/matches.json.pre_patch_19.3 raw/matches.json
python3 -c "import sys; sys.path.insert(0,'src'); import expand; print(expand.merge())"
```

坏单局不要 `rm`，移到隔离区：

```bash
mkdir -p raw/quarantine/$(date +%Y%m%dT%H%M%S)
mv raw/matches/<坏match_id>.json raw/quarantine/<时间戳>/
```

5. **报告回滚**：报告在 git 里，回到上一份已审阅版本，不要手改数字：

```bash
GOOD=$(git log -1 --format=%H -- reports/)
git checkout "$GOOD" -- reports/
python3 src/manifest.py
python3 src/release_check.py    # 回滚后必须重新 RELEASE_OK 才能发布
```

6. **停止发布**：不运行 `scripts/publish_github.sh`；`run_all.sh` 用 `AUTO_PUSH=0` 或直接不跑尾部。

### 4.3 旧结论如何标过期

19.2 的结论不删除，只标“已过期，见新版本”（`docs/TFT-HARNESS-V1.md` §7.4 的归档 + expired 规则）：

- `reports/index.html`、`reports/decision_guide.html`、`reports/19.2_meta_article.html`、`reports/quick.html` 顶部加同一句过期提示，日期用 `D192`，不写 19.3 的强度判断。
- `docs/decision_guide.md` §7 的“已过期”清单追加 19.3 切换条目；不要改旧条目的历史数字。
- 阵容强度 T0–T3 与证据等级 `exploratory_only` 分开写，禁止“T3=exploratory”这类混用（D9/D15）。
- 过期是“版本状态”，不是新的统计结论；不因为标了过期就改写 19.2 的 Δ/CI。

固定模板（日期与版本替换）：

```text
【版本提示】本页数据为 19.2，数据截至 <D192>。19.3 已于 <T0>（北京时间）上线。
19.2 的强度与名次结论已过期，仅供对照，不代表 19.3。
19.3 的统计要等单 patch 样本达到 5,600 局、且该 patch 被判定为完整 patch 后才会更新；
在此之前，任何“19.3 更强/更弱”的说法都不成立。
```

要求：必须写清“数据截止日 / 生效版本 / 结论状态”；不得删旧结论假装没有；不得“T3/探索级”混写；不展示 Legends 及其强化胜率（Riot 政策）；官方榜若仍是 19.2 或不是当天，页面单独标“官方榜过期”。

---

## 5. 人工边界（这些事脚本不替你做）

1. **T0 取值**：只能来自公告原文 + 首场对局 `game_datetime`；脚本只能事后校验（`T0_TOO_LATE/T0_SUSPECT`），不能替你选对。
2. **公告/客户端原文采集**：`source_url`/`source_sha256`/`source_quote` 必须人来取与贴，禁止猜数值、禁止用攻略站转述顶替官方原句。
3. **G7 正式 accept**：必须由 `g7_accept.py` 执行并署名 `--by` + `--note`；复核 `slice_sha256` 与 `reason` 是人做的（C-17）。
4. **U5 登记路线**（新增 3 行 vs 沿用既有行）：跑数前定死，`N_total` 披露随之变化。
5. **门 B / 门 C 与 `low_power` 标注**：代码不输出，报告必须人工按 PREREG_19.3 §8.2 加注，且保留代码原值。
6. **19.3 维表新实体**（新棋子/新装备/改羁绊）：仓内无生成器，需仓外取数并人工核对 `patch_id/src_sha256/src_version`。
7. **官方榜刷新版本号**：`TFT_VERSION` 必须人工给 19.3 完整版本号。
8. **过期提示文案**：REL 起草、RES 核事实、OPS 发布。
9. **偏差登记**：`state/deviations.json` 从 D61 起连续编号（当前 60 条，D60 为最后一条），必须人写 `evidence`（路径 + 行号 / 命令 + 时间戳 + sha256）。
10. **回滚决定**：是否回滚、回滚到哪个 `dt=`，由 RES+OPS 共同签字；脚本只做只读复算。

---

## 6. 一页执行清单

| 时点 | 动作 | 命令/判断 | 谁 |
|---|---|---|---|
| T-1 | 依赖 + 日历 | `python3 src/preflight.py` → `PREFLIGHT_OK 5 deps` | OPS |
| T-1 | 日历双源 | `python3 src/patch_calendar_check.py` → `T0_CHECK_OK CALENDAR_OK` | DATA |
| T-1 | 版本钉死 | `python3 src/check_hardcoded_patch.py` → `HARDCODED_PATCH_OK 0` | OPS+DATA |
| T-1 | 预注册 | `python3 src/prereg.py` → `PREREG OK N=7`（或 10）；U5 路线定死 | RES |
| T-1 | 维表只读核对 | `alias_check.py`、`check_xwalk.py`、`validate_schemas.py` 全 0 退出 | DATA |
| T-1 | 公告/客户端原文 | 原始字节 + `sha256` + `source_quote`；T0 四件套齐全 | DATA |
| T-1 | 备份 raw 与 key | `cp raw/matches.json …pre_patch_19.3`；key 0600 且未过期 | OPS |
| T0 | 冻结 19.2 | 最新 `dt=` 的 `max(game_datetime) < T0`；`tar` + `SHA256SUMS` + `chmod a-w` | OPS+RES |
| T0 | 写日历（双源） | `CALENDAR_OK`；`current_patch()` 仍 19.2 直到 T0 | OPS+DATA |
| T0 | 回放发布口径 | `release_check --now <T0-1h>` 旧版 OK / `--now <T0+1h>` 新版才 OK | REL |
| T0 | 采集 | `daily_collect.sh --date <D193>`；`exit 0`、`new>0`；不提前建同日缓存 | OPS |
| T0 | 首个快照 | `filter_raw → store → eval → hypotheses → qbudget → audit` | OPS+DATA+RES |
| T0 | 快照校验 | `validation.status != fail`；C5 可 warn；C1–C4/C6–C12 全过 | DATA |
| T0 | 覆盖字段 | `coverage_start_source` 可证、`coverage_ratio≥0.70`、`n_complete` 与 `G5` 一致 | RES |
| T0 | 判级校验 | `verdict=exploratory_only`；`d=0`；`q_current=0.1000` | RES |
| T0 | G7 accept | `g7_accept.py --by/--note` → `G7_ACCEPT_OK`，`next` 清空，复跑无 warning | OPS |
| T0 | 审计 | `AUDIT_PASS`，`external_in_main_slice 0` | RES+OPS |
| T0 | 发布门 | `manifest.py` → `release_check.py` → `RELEASE_OK` | OPS |
| T0 | 玩家提示 | 四页顶部统一过期模板；24h 内 | REL |
| T0 | 偏差登记 | 从 D61 起，写 `state/deviations.json`，复核 `DEVIATIONS.md` | DATA+REL |
| T+1 | 复核边界 | 19.2 计数不变；19.3 首场 ≥T0；`F_patch_mix` warn 属预期 | DATA |
| T+1 | H2b/H3b | 见 §3.4；runner 未就绪或 patch 不完整则明确写“未运行” | RES |
| 每次改门禁 | 演练回归 | `drill_patch_193.py` 27 PASS / `pytest` 全绿 | OPS |

---

## 附录 A：门禁复核串（可整段粘贴，2027-01-01 实测）

```bash
cd <仓库根>
python3 src/preflight.py
python3 src/patch_calendar_check.py
python3 src/check_hardcoded_patch.py
python3 src/audit.py
python3 src/page_check.py
python3 src/leak_guard.py
python3 src/release_check.py
```

2027-01-01 在 19.2 生产口径下的实测输出（用于判断“工具链没坏”；**不是 19.3 可发布的证明**）：

```text
PREFLIGHT_OK 5 deps
T0_CHECK_OK CALENDAR_OK
HARDCODED_PATCH_OK 0
AUDIT_PASS slice 9286 placement_bad 0 unit_key_dup 0 item_key_dup 0 units_n0 74 time_eliminated missing 0 over 0 board 74288 board_matches 9286 board_pk_dup 0 ...
PAGE_CHECK PASS main_n=9286 pages=4
LEAK_GUARD_PASS leak_guard 29 artifacts clean (predictive+exposure, excluding reports/deviations.html)
RELEASE_OK | calendar sources match; index.html; quick.html; guide.html; set19-stats.html; ...
  manifest 294 files closed; hypotheses slice same source 528c5ab61f07899c;
  qbudget d=0 q_current=0.1000 q_gate=0.0500; leak_guard 29 artifacts clean
```

演练与回归：

```bash
python3 tests/drill_patch_193.py --root /tmp/patch193_drill --json /tmp/patch193_drill/result.json
# 期望：汇总：PASS=27 / 缺口 0 个；S0 证明生产 state/raw/config 未被改
python3 -m pytest tests/test_patch_switch_193.py tests/test_patch_193_gaps_06_09.py \
  tests/test_patch_193_gaps_fix.py tests/test_version_generalization.py -q
```

## 附录 B：阈值与代码位置索引

| 项 | 值 | 来源 |
|---|---|---|
| 单 patch 发布样本门 | 5,600 局 | `config.json` `publish_min_matches` |
| 发布所需完整 patch 数 | 2 | `config.json` `publish_min_patches` |
| 完整 patch 天数 / 采集日 / 覆盖率 | ≥7 / ≥3 / ≥0.70 | `src/eval.py` `MIN_OBSERVED_DAYS`/`MIN_COLLECT_DAYS`/`MIN_COVERAGE_RATIO` |
| 检验数 r | 9 | `config.json` `stats.r` |
| 损失预算 L_v | 20 | `config.json` `stats.loss_budget_lv` |
| q 目标 | 0.05 | `config.json` `stats.q_target` |
| π₀ | 1.0 | `config.json` `stats.pi0` |
| 自助 B / seed | 2000 / 20261216 | `config.json` `bootstrap_B` / `bootstrap_seed` |
| 棋子 / 羁绊最小 n | 60 / 40 | `config.json` `min_n_unit` / `min_n_trait_bp` |
| 请求间隔 | 1.25 s | `config.json` `request_interval_sec` |
| patch 日历 | 19.1 2026-12-02 00:00 CST（left_censored）；19.2 2026-12-16 05:00 CST；19.3 待填 | `config.json` `patch_calendar_ts`、`store/dim_v2/patch_calendar.csv` |
| T0 采集窗口容差 | 24h（窗口，不是判级阈值） | `src/patch_calendar_check.py` `COLLECTION_WINDOW_HOURS` |
| 发布取 patch | `current_patch(at=now)` | `src/patch_util.py` |
| 预注册目录取 patch | `latest_patch()`（仅下一版准备） | `src/patch_util.py` |
| H2b/H3b 阈值 | −0.10 / −0.15；`min_n=5600`；H3b 对照臂 ≥1,680 | `experiments/PREREG.md`、`registry.csv` |
| 19.3 设计门 B / 产能门 C | 5,907 / 13,633（合计 19,540）；语料 ≥19,521 局 | `experiments/PREREG_19.3.md` §4 |
| 硬编码扫描清单 | 12 个发布链路文件；白名单 0 处 | `src/check_hardcoded_patch.py` |
| 官方榜 avg_rank 值域 | [1,8] | `src/official.py`、`DATA_DICT.md` |
| 淘汰时点容差 | `game_length + 0.5s` | `src/store.py` C10 |
| 日更采集默认 | cap 600、budget 1800s、窗口 CST 00:00 | `scripts/daily_collect.sh`、`docs/daily_collect.md` |

## 附录 C：当前前置缺口（2027-01-01 状态）

已闭合（演练后不再列为缺口）：GAP-01 生效时刻发布口径、GAP-02 未上线发布、GAP-03 T0 校验、GAP-04 完整 patch 判定、GAP-05 覆盖字段、GAP-06 G7 accept 入口、GAP-07 日历双源、GAP-08 版本钉死扫描、GAP-09 audit 隔离/错误码。

仍待解决：

1. **19.3 的 `T0` 与完整版本号未取得**。`state/official/recent_versions.json` 最新 `19.2.6144448`；官方无 19.3 页（下一补丁计划 2027-01-06 PT）。没有 T0 就不能写日历，也不能跑首个快照。
2. **dim_v2 TFT 维表没有仓库内生成器**。`store/dim_v2/dim_tft_{unit,trait,item,augment}.csv` 仍是 `tft:19.2`，仓库也没有 `chess.js`/`equip.js` 原始快照；19.3 新实体无法仓内复现更新。
3. **采集停摆**。`state/riot.key` 自 2026-12-23 01:30 未换、连续 401；2026-12-25 13:20 起平台额度 4008 阻断派发，12-26 至 12-31 日更与 0 点分派均无产出，raw 保持 13,261。换 key + 额度恢复前，19.3 无法开始采。
4. **`collect_days` 与 `observed_days` 同源**（`src/eval.py`），"采集日 ≥3"不能自证采集；本手册要求附 `raw/incremental/**/_SUCCESS` 清单作为外部佐证（PREREG_19.3 §6.1）。
5. **门 B / 门 C / `low_power` 不在代码里**。它们是 PREREG_19.3 的报告义务，必须人工按 §3.3 加注，并保留代码原值。
6. **版本监听基线**可能在 T0 前仍是测试数据；`state/last_versions.json` 的 `baseline_at` 若为 `test`，`NEW_VERSION` 不可信（§1.1 重建）。
7. **官方榜过期**。`store/official/_meta.json` 为 `date=2026-12-19`、`version=19.2.6144448`，多张表 `empty`；T0 前要拿到 19.3 完整版本号并验证 `OFFICIAL_GATE` 的 `fresh=true`。
8. **没有 patch 冻结/归档脚本**。本手册用 `tar + sha256 + chmod` 手工完成；没有自动保留策略与恢复演练记录。
9. **回滚未做端到端演练**。演练只覆盖“切换 + 发布门”；§4.2 的“坏快照隔离 → 恢复 eval/日历/基线 → 只读复算 → 停发”建议下一轮补跑。
10. **偏差清单同步靠人**。`state/deviations.json` 现有 60 条（最后一条 D60），`DEVIATIONS.md` 也到 D60，当前一致；但没有自动校验，新增与同步仍必须人工保证（`reports/deviations.html` 由 `src/deviations_page.py` 生成）。
