# 19.3 补丁日切换手册

适用范围：TFT 韩服逐局主口径，从 19.2 切到 19.3。JJC 走独立版本线，不在本手册内。
本手册只写操作步骤、判断条件和责任人；所有阈值沿用现有 `config.json`、`experiments/PREREG.md` 与现有脚本，不新增阈值。

## 0. 角色、时间锚点与硬约束

### 0.1 角色

| 代号 | 角色 | 负责范围 |
|---|---|---|
| OPS | 当班运维 | 采集、汇总、备份、回滚、发布开关 |
| DATA | 数据/维表 | 公告原文、客户端原句、维表与别名、快照校验 |
| RES | 研究负责人 | 预注册、判级、H2b/H3b、G5 口径 |
| REL | 发布审阅 | 对外过期提示、偏差登记复核、报告版本钉死 |

同一个人可以兼多个代号，但每一步必须留下执行人和时间。

### 0.2 时间锚点

| 记号 | 含义 | 确定方式 |
|---|---|---|
| `T0` | 19.3 生效时刻（CST，含时区） | **只认 19.3 官方公告 + 首场 19.3 对局的 `game_datetime`**。不得沿用 19.2 的 05:00，也不得用 PT 日期推算。 |
| `D193` | `T0` 的 CST 日期 | `T0` 换算 |
| `D192` | 19.2 最后一个完整采集日 | 冻结时实际选中的最新 `dt=` 目录日期 |
| `ARCH` | 19.2 冻结归档目录 | `../tft_harness_archive/19.2_<D192>`（仓库外，避免进入 `manifest.json`） |

截至 2026-12-20，仓库内只有 19.1/19.2；`store/official/recent_versions.json` 最新为 `19.2.6144448`，**19.3 的生效时刻与完整版本号尚未取得**。T-1 的第一件事就是把这两个值取到并登记，取不到就不能进入 T0。

### 0.3 本次切换的硬约束

1. 19.2 与 19.3 不混算：主口径只允许单 patch 切片，19.2 的数字冻结后不再改写。
2. patch 归属只按 `config.json.patch_calendar_ts`（CST）+ `game_datetime` 推断，`game_version` 不含版本号，不能当判据。
3. 不改阈值：`publish_min_matches=5600`、`stats.r=9`、`stats.loss_budget_lv=20`、`stats.q_target=0.05`、`bootstrap_B=2000`、`bootstrap_seed=20261216`、`min_n_unit=60`、`min_n_trait_bp=40`、`request_interval_sec=1.25` 全部保持。
4. T0 当天不新增假设、不改 H2b/H3b 阈值、不改 H2/H3 的历史字段。
5. 任何“19.3 更强/更弱”的对外说法，在 G2 与 G5 未满足前都不成立。

---

## 1. T-1 预检

目标：把公告、维表、预注册、运行环境四件事在 `T0` 前固定下来。T-1 不做数据切换。

### 1.1 官方公告与客户端原句采集（DATA）

采集口径（与 `docs/hotfix_diff_schema.md` 一致）：

- 原文按字节保存，记 `sha256`、`fetched_at`（CST）、URL、标题、发布时间；URL 只作元数据，**不作为证据**。
- 每条机制/数值必须附 `source_quote` 原句；抽不到就 `parse_status=unparsed`、`field=unknown`、`before=after=null`，原句保留，禁止猜数值。
- 二手转述只能标【机制·多源】或【待核】，不能写成官方原句。
- 客户端原句单独落盘：国服 `chess.js` / `equip.js` / 技能文本，记录客户端构建版本与抓取时刻；没拿到就标【待核】，不得用攻略站转述顶替。

建议落盘（新增目录，不改现有文件）：

```bash
cd <仓库根>
mkdir -p raw/ann/19.3 raw/client/19.3
# 保存原始字节，不要只存正文
curl -sS -A "<固定 UA>" -o raw/ann/19.3/en.html "<19.3 英文公告 URL>"
curl -sS -A "<固定 UA>" -o raw/ann/19.3/cn.html "<19.3 国服公告 URL>"
sha256sum raw/ann/19.3/*.html | tee raw/ann/19.3/SHA256SUMS
```

再为 hotfix 骨架准备纯文本 fixture。头部 `# Key: value` 是 `sources.py` 的元数据入口：

```text
# Title: Teamfight Tactics Patch 19.3 Notes
# Published: <官方发布时间，CST ISO8601>
# Patch: 19.3
# Url: <公告 URL>
# 以下为公告正文原句，逐字粘贴，不改写
```

跑公告 → 字段 diff → 影响映射（只读现有维表，不写 `state/`）：

```bash
cd <仓库根>
python3 - <<'PY'
import json, sys
sys.path.insert(0, 'src/hotfix')
import sources, extract, impact

anns = [
    sources.OfficialENAdapter(fixture_path='raw/ann/19.3/tft_patch_19_3_en.txt').fetch(),
    sources.OfficialCNADapter(fixture_path='raw/ann/19.3/tft_patch_19_3_cn.txt').fetch(),
]
# 若为无版本号热更，在 fetch() 里显式传 parent_patch='19.3'
cat = impact.build_catalog(game='tft', root='.')
cands = []
for a in anns:
    cands += extract.extract_diffs(a, catalog=cat, root='.')
resolver = impact.get_resolver('.')
diffs, unmapped = impact.map_diffs(cands, resolver=resolver)
out = {'sources': anns, 'diffs': diffs, 'unmapped': unmapped,
       'impact': impact.build_impact(diffs)}
json.dump(out, open('/tmp/hotfix_19_3.json', 'w'), ensure_ascii=False, indent=1)
print('patches', sorted({d['patch'] for d in diffs}),
      'diffs', len(diffs), 'unmapped', len(unmapped))
PY
```

判断条件（任一不满足就不进 T0）：

- 所有 TFT diff 的 `patch` 必须是 `tft:19.3`；出现 `tft:19.2` 说明版本对齐错了。
- `unparsed` 条目必须保留 `source_quote`；`unmapped` 必须逐条人工看过，`ambiguous` 不得自动合并。
- 公告标题/发布时间的版本号与 `T0` 一致；热更必须挂到 19.3 父 patch。
- 同一机制如果只有攻略站转述，标【机制·多源】或【待核】，不得进入 confirmed。

可选核对（现有 19.2 骨架自测，确认工具没坏）：

```bash
python3 src/hotfix/run.py --out /tmp/hotfix_probe.json
python3 -m pytest tests/test_hotfix_diff.py -q
```

### 1.2 维表更新（DATA）

当前事实：`store/dim_v2/dim_tft_{unit,trait,item,augment}.csv` 的 `patch_id` 仍是 `tft:19.2`；仓库内**没有**这些 dim_v2 TFT 表的生成器，也没有 `chess.js`/`equip.js` 原始快照。19.3 的新棋子、新装备、改羁绊必须先从国服客户端重新取数、生成新 patch 层，再谈切换。

T-1 只做只读核对，不写维表：

```bash
cd <仓库根>
python3 src/alias_check.py          # 期望退出码 0；C1–C9 全过
python3 src/check_xwalk.py          # 期望退出码 0；X1–X3 全过
python3 src/validate_schemas.py     # 期望 OK；wiki Set19 表仍为 94 个单位
python3 - <<'PY'
import csv, collections
for name in ('dim_tft_unit', 'dim_tft_trait', 'dim_tft_item', 'dim_tft_augment'):
    rows = list(csv.DictReader(open(f'store/dim_v2/{name}.csv', encoding='utf-8-sig')))
    print(name, len(rows), sorted({r.get('patch_id') for r in rows}))
PY
```

判断条件：

- 新 patch 层的每个实体必须有 `patch_id=tft:19.3`、`src_sha256`、`src_version`、`ingested_at`；缺一项就不能作为 19.3 维表。
- 改名只走别名：`dim_alias.csv` 只增不改；括号只改显示层；主键仍是 `game:etype:sid`。
- 跨线同名/跨 etype 多命中的进 `quarantine`，禁止自动合并；映射不到就保留 `unmapped`。
- 19.3 新实体如果还没进 `dim_tft_unit_xwalk.csv`，`check_xwalk.py` 会失败——这是停线条件，不是可忽略警告。

### 1.3 预注册要不要动（RES）

**不动。** 19.3 切换不是新开假设的时机。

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

- `PREREG OK N=5`；H2b/H3b 均为 `registered`，阈值 `-0.10` / `-0.15`，`min_n=5600`，`unit=player-match`。
- 不得改 H2/H3 的 metric/threshold/min_n 历史字段；H2/H3 的 `unit_invalid` 保持。
- 如果确需新增假设，必须在看到 19.3 数据之前登记，`N` 变为 6，并写明替代关系；T0 当天不许加。
- H2b/H3b 的额外门槛写在 `experiments/PREREG.md`：≥7 个自然日、≥3 个采集日；H3b 对照臂 ≥1,680 玩家-局。这些是预注册门槛，不是 `config.json` 阈值，执行时不得再改。

### 1.4 运行环境与备份（OPS）

```bash
cd <仓库根>
python3 src/preflight.py
git status --short
git log -1 --format='%H %ad %s' --date=iso
df -h .
du -sh raw/matches.json
stat -c '%a %n' state/riot.key
```

判断条件：

- `PREFLIGHT_OK`；缺依赖先 `python3 -m pip install -r requirements.txt`。
- `git status` 里除已知的 `raw/` 未跟踪文件外，不应有代码改动；有就先说明再继续。
- 磁盘至少留 1 GB（`raw/matches.json` 约 234 MB，合并原子重写需要临时空间）。
- `state/riot.key` 权限 0600；development key 约 24 小时过期，T0 前必须换新，过期后采集会 `AUTH_FAIL` 退出码 2。
- 备份合并文件：`cp raw/matches.json raw/matches.json.pre_patch_19.3`，并记 `sha256sum`。
- **重建版本监听基线**：`state/last_versions.json` 当前是测试数据（`baseline_at: "test"`），`NEW_VERSION` 判断不可信。先备份再重建：

```bash
mv state/last_versions.json state/last_versions.json.bak_test
python3 src/watch_version.py    # 首次运行写 BASELINE；之后新版本 exit 2 + NEW_VERSION
```

如果网络不允许，至少人工确认 `state/last_versions.json` 含当前 19.2 版本；否则 T0 当天不能依赖 `NEW_VERSION`。

---

## 2. T0 当天

顺序固定：**先冻结 19.2，再写 19.3 日历，再让 19.3 对局进入评估，最后跑首个快照校验**。顺序颠倒就会出现“19.3 对局被算进 19.2”或“19.2 数字被 19.3 覆盖”。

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

`CLEAN_19_2` 必须为 `True`。若为 `False`，说明该目录已混入 19.3，改用前一个 `dt=`，不要手工删行。

冻结（仓库外，避免进入 `manifest.json`；`store/snapshots/` 本身已被 `.gitignore`，但评估 JSON 不是）：

```bash
BASE=${D##*/}
ARCH="../tft_harness_archive/19.2_${BASE#dt=}"
mkdir -p "$ARCH"
tar -czf "$ARCH/snapshot_eval.tgz" \
  "$D" eval/metrics.json eval/hypotheses.json eval/verdict.json \
  eval/slice.json eval/slice_mixed.json config.json state/qbudget.json reports
sha256sum "$ARCH/snapshot_eval.tgz" > "$ARCH/SHA256SUMS"
cat "$ARCH/SHA256SUMS"
```

同时落一份边界账（纯文本，便于回滚比对）：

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

- 冻结目录里的 19.2 计数必须与 `eval/metrics.json.meta.patch_counts['19.2']` 一致。本手册落笔时 `eval/metrics.json` 为 `dt=2026-12-20`、19.2 `7,489`、19.1 `3,975`、总计 `11,464`；日更会继续增长，**冻结时必须以实际读数为准，不能照抄这三个数字**。
- 冻结后 19.2 的数字只读；后续任何修正走偏差登记，不改归档。新补采到的 19.2 对局不追写冻结归档，只在偏差登记里说明“冻结后新增”。
- `ARCH` 的 `SHA256SUMS` 必须写进 T0 执行记录。

### 2.2 写 19.3 日历并验证隔离（OPS + DATA）

只改 `config.json` 的 `patch_calendar_ts`，加一条 19.3；`publish_min_matches`、`stats`、`bootstrap` 等全部不动。

```json
{
  "patch": "19.3",
  "start_cst": "<T0，CST ISO8601，例 YYYY-MM-DDTHH:MM:SS+08:00>"
}
```

`patch_calendar_pt_reference` 是历史参照，不参与判级；如果要同步，必须用官方 PT 日期，不能自己减 16 小时。不同步也不会影响发布口径。

验证：

```bash
cd <仓库根>
python3 -c "import sys; sys.path.insert(0,'src'); import patch_util; print([(str(s),p) for s,p in patch_util.CAL])"
```

判断条件：

- 最后一项必须是 `('...','19.3')`，且 `T0` 与官方公告完全一致。
- 19.3 的第一场对局必须 `>= T0`；T0 当天 00:00–T0 之间的对局仍算 19.2，这是正确行为，不能为了“整天都算 19.3”把 `start_cst` 改成 00:00。

在写日历之前，如果 `raw/matches.json` 已经可能出现 19.3 对局，先用下面的只读检查确认；有候选但日历还没写，**必须在任何 `eval.py` 之前停下**：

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
- T+1 00:10 的默认任务采 T0 当天，窗口里天然包含 00:00–T0 的 19.2 和 T0 之后的 19.3；**这是预期混合，不要清理**，快照和评估会按 patch 切开。
- 若要在 T0 当晚就拿到部分 19.3 数据，必须在 `T0` 之后手工跑一次；**不要在 T0 之前用 `--date D193` 跑**，否则 `raw/by_puuid/D193/` 的 id 缓存会在换版前定死，之后同日期重跑 `new=0`，19.3 对局会被漏掉。

如果已经误跑，人工确认后换缓存目录再跑（脚本不删任何 raw）：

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

### 2.4 首个 19.3 快照与校验（OPS + DATA + RES）

按依赖顺序单独跑，先不要跑 `manifest.py` / `release_check.py`（原因见 4.2 和附录 B）：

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
| C2 单赛季 | 快照内 `tft_set` 只有 1 个值 | 停；若为 20 见 4.3 |
| C3 单队列 | `queue_id` 只有 1100 | 停 |
| C4 八人 | 每局参与者恰好 8 | 停 |
| C5 强化 | 全空时 `warn`，不是故障（D33：**无合规数据源**） | 不阻断，但不得做强化使用率；换 patch 后按 §C1 复核原始响应 |
| C6 等级 | 全部在 1–11 | 停 |
| C7 单位键 | `(match_id,puuid,unit_seq)` 碰撞 0 | 停 |
| C8 装备键 | `(match_id,puuid,unit_seq,item_slot)` 碰撞 0 | 停 |
| C9 装备自洽 | `item_n` 与 `items` 一致，`items.csv` 行数 = `item_n` 之和 | 停 |
| C10 淘汰时点 | 无缺失、无超过 `game_length+0.5s` | 停 |
| C11 左连接 | `units_n=0` 人数 = 无单位行人数，参与者 = 8×局数 | 停 |
| C12 死字段 | `total_damage_to_players` / `players_eliminated` 未写入快照 | 停 |

同时核对 `filter.json`：`kept` 必须等于快照局数；`dropped` 里的 queue/set/8 人过滤计数要能解释。`check_raw.py` 可以在合并前做抽检，但它看的是 `raw/matches/` 全量（会含未过滤的旧文件），不能拿它的 `sets/queues` 直接当快照口径。

#### 2.4.2 评估层（`eval/metrics.json`、`eval/slice.json`）

| 检查 | 通过条件 | 失败动作 |
|---|---|---|
| `G0_single_patch.patch` | `19.3` | 停；说明没切过去 |
| `G0_single_patch.n_in_slice` | 等于 `slice.json.match_ids` 长度 | 停 |
| `G0_single_patch.excluded_other_patch` | 等于冻结时的 19.2 + 19.1 计数 | 不等就先停发布：区分“冻结后补采的旧 19.2”（可接受，冻结归档不更新，登记偏差）与“重采/污染”（拒绝） |
| `G0_single_patch.attribution` | `inferred_by_game_datetime` | 不是就停 |
| `G2_sample.n_matches` | `<5600` 时 `exploratory_only`；`>=5600` 才 `pass` | 不阻断，但不得写“显著” |
| `G5_patches` | 当前实现固定 `n_patches=1, need=2, exploratory_only` | 见 4.2；不能据此宣称已过 G5 |
| `verdict` | 首个快照应为 `exploratory_only` | 出现 `pass` 立即停，查 qbudget/假设 |
| `meta.patch_counts` | 含 19.1/19.2/19.3；19.2 与冻结值一致（冻结后补采的旧 19.2 只登记，不改归档） | 明显重采/污染就停 |
| `slice_mixed.json` | 只作敏感性，不参与判级 | 不得拿它当主口径 |

#### 2.4.3 假设与 q 预算

```bash
python3 - <<'PY'
import json
h = json.load(open('eval/hypotheses.json'))
print('meta', h['meta'])
for k in ('H1', 'H2', 'H3'):
    v = h[k]
    print(k, v['delta'], v['ci'], v['n_matches_a'], v['n_matches_b'], v['verdict'])
q = json.load(open('state/qbudget.json'))
print('d', q['d'], 'q_current', q['q_current'], 'q_gate', q['q_gate'])
PY
```

判断条件：

- `meta.slice_sha256` 与 `eval/slice.json` 的实际 sha256 一致；`meta.result_hash` 与 `eval/metrics.json.result_hash` 一致。
- H2/H3 仍是 `unit_invalid`；H1 在首个快照只能是 `exploratory_only`。
- `d=0`，`q_current=0.1000`，`q_gate=0.05`（前提是 G2 未过、没有任何假设过门）。若 `d>0`，先逐条核对是哪条假设、样本门是否真的满足；首个快照不允许默认接受 `pass`。

#### 2.4.4 审计与质量页

```bash
python3 src/audit.py
```

通过条件：`AUDIT_PASS slice N placement_bad 0 ...`；重点看 `external_in_main_slice 0`、`placement_closure`、`recompute_mismatch`、`hypotheses_slice_hash_mismatch`、`item_key_collision` 均无。

`reports/quality.html` 里的 `F_patch_mix` 在双 patch 期会是 `warn`，这是预期；`F_patch_mix_PT_参照` 只看不判。`OFFICIAL_STALE` 不是数据故障，但官方榜不能用于当天结论；首个 19.3 快照的官方榜必须等版本号切换，否则只能标过期。刷新官方榜时显式带版本号，否则 `quick_official.py` 的默认值仍是 `19.2.6144448`：

```bash
TFT_VERSION=<19.3 完整版本号> python3 src/quick_official.py
python3 src/official_gate.py
```

---

## 3. 失败与回滚

### 3.1 fail-closed 清单

| 信号 | 判断条件 | 必须停？ | 动作 | 谁 |
|---|---|---|---|---|
| `DAILY_COLLECT_AUTH_FAIL` / 退出 2 | 401/403 | 是 | 换 `state/riot.key`（0600），不自动重试 | OPS |
| `MERGE_GUARD_FAIL` / 退出 4 | 既有语料或回填对局会丢 | 是 | 不绕过；核对 `raw/matches` 与 `raw/matches_riot` | OPS+DATA |
| `RUN_BUSY` / 退出 3 | `.run.lock` 被占用 | 是（等待） | 等对方结束，不并发 | OPS |
| `no valid matches after filter` | `store.py` 过滤后为空 | 是 | 查 raw 与 set/queue/8 人；不要绕过 | DATA |
| `validation.json status=fail` | C1–C4、C6–C12 任一 fail | 是 | 停，逐项定位 | DATA |
| C5 `warn` | 强化全空 | 否 | 继续，但禁止强化指标 | DATA |
| 19.2 计数变化 | 首个 19.3 快照里 19.2 ≠ 冻结值 | 是（先停发布） | 区分冻结后补采（可接受，归档不更新，登记偏差）与重采/污染（拒绝） | DATA |
| `G0.patch != 19.3` | 切片仍是 19.2 | 是 | 不发布；先查日历与采集 | RES |
| `AUDIT_FAIL` | 任一审计项失败 | 是 | 不发布；先查复算/键/覆盖 | RES+OPS |
| `QBUDGET_FAIL` | 缺 unit/verdict、unit 与 registry 不一致 | 是 | 停；查 `hypotheses.json` 与 registry | RES |
| `PREREG FAIL` | 重复 id、非法 status、`min_n<5600` | 是 | 停；只改登记错误，不改阈值 | RES |
| `RELEASE_FAIL` | 报告缺版本、manifest 哈希不闭合、qbudget 不一致 | 是 | 停发布；先修产物 | OPS |
| `OFFICIAL_GATE WARN` / `OFFICIAL_STALE` | 官方榜不是今天或版本不是 19.3 | 否（阻断官方榜结论） | 页面标过期，不用旧榜 | OPS |
| `F_patch_mix warn` | 双 patch 共存 | 否 | 预期；主口径仍按 G0 单 patch | DATA |
| G2 `<5600` | 单 patch 样本不足 | 否（降级） | 只出 exploratory，不写“显著” | RES |
| 快照 `tft_set != 19` | 出现 20 或其他 | 是 | 见 4.3；先停采集与评估 | DATA+RES |

### 3.2 回滚到上一快照

前置：先确认没有管线在写。不要对正在 `finally` 合并的 `expand.py` 直接 `SIGKILL`。

```bash
cd <仓库根>
flock -n .run.lock true && echo LOCK_FREE || echo LOCK_BUSY
pgrep -af 'src/(expand|store|eval|hypotheses|qbudget|audit|release_check)\.py' || true
```

步骤：

1. **隔离坏快照，不删除**：

```bash
BAD="store/snapshots/dt=<坏日期>"
mv "$BAD" "${BAD}_rejected_$(date +%Y%m%dT%H%M%S)"
```

2. **恢复评估 JSON**（从 `ARCH` 解出的副本；T0 冻结时 `tar` 里已有。新开 shell 时先重设 `ARCH`）：

```bash
ARCH="../tft_harness_archive/19.2_<D192>"
mkdir -p /tmp/restore_192
tar -xzf "$ARCH/snapshot_eval.tgz" -C /tmp/restore_192
cp /tmp/restore_192/eval/metrics.json eval/metrics.json
cp /tmp/restore_192/eval/hypotheses.json eval/hypotheses.json
cp /tmp/restore_192/eval/verdict.json eval/verdict.json
cp /tmp/restore_192/eval/slice.json eval/slice.json
cp /tmp/restore_192/eval/slice_mixed.json eval/slice_mixed.json
```

3. **只读复算**：`python3 src/audit.py`，必须重新 `AUDIT_PASS`。这一步只证明回滚后的 19.2 自洽，不产生 19.3 结论。

4. **raw 只有在上一步对不上时才动**。`expand.py` 的合并是原子替换且带只增不减守卫；正常失败不需要还原 `raw/matches.json`。如果确认合并文件损坏：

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
```

回滚后 `manifest.json` 会与报告不一致，`release_check` 必然失败；这是预期。回滚期间禁止发布，等下一轮完整管线重建 manifest 后再恢复。

6. **停止发布**：不运行 `scripts/publish_github.sh`；`run_all.sh` 用 `AUTO_PUSH=0` 或直接不跑尾部。

### 3.3 旧结论如何标过期

19.2 的结论不删除，只标“已过期，见新版本”。要求（沿用 `docs/TFT-HARNESS-V1.md` §7.4 的归档+expired 规则）：

- `reports/index.html`、`reports/decision_guide.html`、`reports/19.2_meta_article.html`、`reports/quick.html` 顶部加同一句过期提示，日期用 `D192`，不写 19.3 的强度判断。
- `docs/decision_guide.md` §7 的“已过期”清单追加 19.3 切换条目；不要改旧条目的历史数字。
- 阵容强度 T0–T3 与证据等级 `exploratory_only` 分开写，禁止“T3=exploratory”这类混用（D9/D15）。
- 过期是“版本状态”，不是新的统计结论；不因为标了过期就改写 19.2 的 Δ/CI。

---

## 4. 预注册与判级

### 4.1 H2b/H3b 什么时候可以开始跑

同时满足才允许出数：

1. 数据只取 19.3 单 patch 切片；禁止在 19.2 上事后宣称 H2b/H3b 通过（PREREG 写死）。
2. 19.3 是“完整 patch”：至少 ≥7 个自然日、≥3 个采集日；H3b 对照臂 ≥1,680 玩家-局；总样本按 G2 的 5,600 局门槛。
3. 已有可执行的 H2b/H3b runner，且口径与 PREREG 一致。
4. `qbudget` 能复算 `d`，`prereg` 仍 `OK N=5`。

**当前阻塞（必须先解决）**：

- `src/hypotheses.py` 只算 H1/H2/H3，没有 H2b/H3b 分支；直接跑不会产出这两条。
- 现有 gate 写成 `min(n_matches_a, n_matches_b) >= min_n`（`src/hypotheses.py:101`），即两臂各 ≥5,600。PREREG 对 H3b 的要求是总切片 ≥5,600、对照臂 ≥1,680；直接复用会把 H3b 错误卡死。H2b/H3b runner 必须按 PREREG 实现，不能照抄 H2/H3 的 gate。
- H2b 的“每玩家-局每臂最多 1 次”、H3b 的暴露定义（最高费=5 且五费数≥2；四费核心=最高费 4 且五费数=0）、等级分层（4–7/8/9/10+，8/9 两层 A 臂合计≥25%）、特殊档排除（`smeech/rakan/sona/baronnashor`，19.2 实测 13.7%、2.8237）都尚未在代码里实现。
- 在这些实现完成前，H2b/H3b 只能标“未运行”，不得用 19.2 的 H2/H3 结果替代，也不得手算后写 `pass`。

判定口径（PREREG 原文，不得改）：

- H2b：`Δ ≤ -0.10` 且 95% CI 上界 <0 且同局配对佐证同号 → `pass`；否则 `inconclusive`，不得记 `pass`。
- H3b：`Δ ≤ -0.15` 且 95% CI 上界 <0 且等级 8/9 层内均不反转 且佐证同号 → `pass`；否则 `inconclusive`。
- 撤回触发：H2b 的 Δ>-0.10 / CI 含 0 / 两口径符号冲突；H3b 另加等级 8 或 9 层内 Δ>0。
- 区间：对局簇自助 `B=2000`、`seed=20261216`（与 `config.json` 一致）；同局配对用 MH 权重作佐证，必须同号。

### 4.2 G5 的 ≥2 完整 patch 在新赛季怎么算

先看事实，再谈口径：

- `src/eval.py:133` 把 G5 **硬编码**为 `n_patches=1, need=2, exploratory_only`，不随数据变化。也就是说，即使 19.2 + 19.3 都在，当前代码仍然只会写 `1/2`。
- `verdict` 的生成规则是：任一 gate 为 `exploratory_only`，整体就是 `exploratory_only`（`src/eval.py:153`）。所以 19.3 单 patch 必然 `exploratory_only`；只有把 G5 改成可复算，才谈得上晋级。
- 校准还有一层：`docs/TFT-HARNESS-V1.md` §5.3/§5.4 规定 `calibration.status=frozen` 时发布级最高“观察”；σ_ξ 要 ≥3 个完整 patch 才可能 `calibrated`。G5 过 2 个 patch 不等于可以写“推荐”。

“新赛季”分两种情况，必须用数据判定，不能假设：

| 情况 | 判定 | G5 怎么算 | 动作 |
|---|---|---|---|
| 19.3 仍是 Set 19 | 快照 `unique(tft_set) == {19}` | 19.2 与 19.3 同季；19.2 是第 1 个完整 patch，19.3 是第 2 个。G5 具备“2 个 patch”的数据条件，但当前代码仍写 1/2，需先修 G5 复算并审计 | 继续；修代码前不得宣称 G5 已过 |
| 19.3 换到 Set 20 | 快照出现 `tft_set=20`；`store.py`/`filter_raw.py` 硬编码 `set==19`，会把 20 全部丢掉，最终 `no valid matches after filter` | 19.2 属于上一季，**不计入**新季；新季从 19.3 起算，至少还要 19.4 才是 2 个完整 patch | 立即停采集/评估；先改 set 过滤与维表，再重新定义新季基线 |

“完整 patch”的文档定义在 `docs/TFT-HARNESS-V1.md` §5.4：每个 patch `coverage_ratio ≥ 0.70` 且 ≥7 天。这个定义目前**不在** `config.json`，也**没有**进 `eval.py`，所以只能作为人工核对说明，不能当自动闸门。人工核对命令（只作核对，不作判级）：

```bash
cd <仓库根>
python3 - <<'PY'
import collections, csv, datetime, glob, os, sys
sys.path.insert(0, 'src')
import patch_util
CST = datetime.timezone(datetime.timedelta(hours=8))
snap = sorted(glob.glob('store/snapshots/dt=*'))[-1]
c = collections.Counter(); days = collections.defaultdict(set)
for r in csv.DictReader(open(os.path.join(snap, 'matches.csv'))):
    d = datetime.datetime.fromtimestamp(int(r['game_datetime']) / 1000, CST)
    p = patch_util.patch_of(int(r['game_datetime']))
    c[p] += 1; days[p].add(d.strftime('%Y-%m-%d'))
print('snapshot', snap)
for p in sorted(c):
    print(p, 'matches', c[p], 'days', len(days[p]), 'first', min(days[p]), 'last', max(days[p]))
PY
```

结论写法：在 G5 未被脚本复算并通过审计前，一律写“证据等级上限 `exploratory_only`”；不得把“有 2 个 patch 的数据”写成“G5 已过”。

### 4.3 首个 19.3 快照的判级下限

- `G2` 未到 5,600：只出 exploratory；H1/H2b/H3b 都不判 `pass`。
- `G2` 到了但 G5 仍 1/2：整体仍 `exploratory_only`。
- 首个快照若 G2 未过，`d` 应为 0、`q_current=0.1000`；若 G2 已过且 `d>0`，逐条核对假设是否真的过门，不得默认接受。
- H2b/H3b 未运行前不要把它们的键写进 `eval/hypotheses.json`，否则 `qbudget` 会因为缺 `unit/verdict` 直接 `QBUDGET_FAIL`。

---

## 5. 沟通

### 5.1 给玩家看的过期提示（REL 起草，RES 核事实，OPS 发布）

触发：`T0` 生效后 24 小时内（`docs/TFT-HARNESS-V1.md` P3-2 的演练目标）。位置：入口页、决策攻略页、19.2 元文章、快报页顶部；不要在正文中间混排。

模板（固定句，日期与版本替换）：

```text
【版本提示】本页数据为 19.2，数据截至 <D192>。19.3 已于 <T0>（北京时间）上线。
19.2 的强度与名次结论已过期，仅供对照，不代表 19.3。
19.3 的统计要等单 patch 样本达到 5,600 局后才会更新；在此之前，任何“19.3 更强/更弱”的说法都不成立。
```

要求：

- 必须写清“数据截止日 / 生效版本 / 结论状态”，不能只写“已更新”。
- 不得把旧结论删掉假装没有；旧结论保留并标过期，便于对照。
- 不得使用“T3/探索级”混写；证据等级与阵容强度分开（D9/D15）。
- 不展示 Legends 及其强化胜率（Riot 政策）。
- 官方榜如果还是 19.2 或不是当天，页面必须单独标“官方榜过期”，不能和逐局主口径混在一起。

### 5.2 给内部看的偏差登记（DATA 记录，REL 复核）

登记位置：`state/deviations.json` 是权威清单（当前 D1–D49）；`reports/deviations.html` 由 `python3 src/deviations_page.py` 从它生成。`DEVIATIONS.md` 目前只到 D20，**不是完整清单**，不能拿它判断下一个编号；新增从 **D50** 起。

每条必须包含：

| 字段 | 要求 |
|---|---|
| `id` | `D50` 起连续编号，不跳号 |
| `scope` | 具体到层，如“patch 切换·19.3 边界”“维表·19.3 新装备” |
| `title` | 一句话说清偏差，不写结论 |
| `evidence` | 文件路径+行号，或命令+时间戳+`sha256`；不能只写“据观察” |
| `fix` | 已做的处置或“未修，禁止使用” |
| `status` | 沿用现有枚举：`已修` / `观察中` / `限制` / `已登记` |

T0 当天至少要登记：

1. 19.3 生效时刻的证据（公告 URL + 原文 sha256 + 首场对局 `game_datetime`）。
2. 19.2 冻结归档路径与 `SHA256SUMS`。
3. 任何边界不确定（例如公告只给日期没给时刻、首场对局落在维护空窗）。
4. 维表/客户端原句缺口（哪些实体没拿到 `tft:19.3` 层）。
5. G5 硬编码 `n_patches=1` 导致无法复算。
6. `release_check.py` 硬编码 `19.2`、报告生成器硬编码 19.2 的现状。
7. 官方榜版本与日期不匹配（`OFFICIAL_STALE`）。
8. 任何被排除的样本（外源、非 1100 队列、非 8 人、非 Set 19）。

纪律：

- 阈值不许为了读数好看而调整；要改就新开预注册条目并注明替代关系，偏差登记不能替代预注册。
- 已冻结的 19.2 数字不改；发现错误时登记新偏差 + 出新版本说明。
- `state/deviations.json` 与 `DEVIATIONS.md` 必须同步；当前不同步本身就是一条待修偏差。

示例：

```json
{
  "id": "D50",
  "scope": "patch 切换·19.3",
  "title": "19.3 生效时刻仅有公告日期，首场对局尚未出现",
  "evidence": "raw/ann/19.3/en.html sha256=<...>；2026-XX-XX 抓取；首场候选 0 条",
  "fix": "T0 暂按公告时刻写入 config；首场对局出现后复核，若不一致立即停 eval 并重写日历",
  "status": "观察中"
}
```

---

## 6. 一页执行清单

| 时点 | 动作 | 命令/判断 | 谁 |
|---|---|---|---|
| T-1 | 依赖与环境 | `python3 src/preflight.py` → `PREFLIGHT_OK` | OPS |
| T-1 | 预注册不动 | `python3 src/prereg.py` → `PREREG OK N=5` | RES |
| T-1 | 维表只读核对 | `alias_check.py`、`check_xwalk.py`、`validate_schemas.py` 全 0 退出 | DATA |
| T-1 | 公告/客户端原文 | 原始字节 + `sha256` + `source_quote`；TFT diff 全为 `tft:19.3` | DATA |
| T-1 | 备份 raw 与 key | `cp raw/matches.json raw/matches.json.pre_patch_19.3`；key 0600 且未过期 | OPS |
| T-1 | 版本监听基线 | `state/last_versions.json` 重建，不再用 `baseline_at=test` | OPS |
| T0 | 冻结 19.2 | 最新 `dt=` 的 `max(game_datetime) < T0`；`tar` + `SHA256SUMS` + `chmod a-w` | OPS+RES |
| T0 | 写 19.3 日历 | `patch_util.CAL` 末项为 19.3，`start_cst=T0` | OPS+DATA |
| T0 | 采集 | `daily_collect.sh --date <D193>`；`exit 0`、`new>0`；不提前建同日缓存 | OPS |
| T0 | 首个快照 | `filter_raw → store → eval → hypotheses → qbudget → audit` | OPS+DATA+RES |
| T0 | 快照校验 | `validation.status != fail`；C5 可 warn；C1–C4/C6–C12 全过 | DATA |
| T0 | 切片校验 | `G0.patch=19.3`；`excluded_other_patch=19.1+19.2`；19.2 计数不漂移 | RES |
| T0 | 判级校验 | `verdict=exploratory_only`；`d=0`；`q_current=0.1000` | RES |
| T0 | 审计 | `AUDIT_PASS`，`external_in_main_slice 0` | RES+OPS |
| T0 | 发布开关 | 不跑 `release_check` 作为 19.3 版本证明；先修硬编码再发布 | OPS |
| T0 | 玩家提示 | 四页顶部统一过期模板；24h 内 | REL |
| T0 | 偏差登记 | 从 D50 起，写 `state/deviations.json`，复核 `DEVIATIONS.md` | DATA+REL |
| T+1 | 复核边界 | 19.2 计数不变；19.3 首场 ≥T0；`F_patch_mix` warn 属预期 | DATA |
| T+1 | 决定是否跑 H2b/H3b | 见 4.1；runner 未就绪则明确写“未运行” | RES |

---

## 附录 A：阈值与代码位置索引

| 项 | 值 | 来源 |
|---|---|---|
| 单 patch 发布样本门 | 5,600 局 | `config.json` `publish_min_matches` |
| 检验数 r | 9 | `config.json` `stats.r` |
| 损失预算 L_v | 20 | `config.json` `stats.loss_budget_lv` |
| q 目标 | 0.05 | `config.json` `stats.q_target` |
| π₀ | 1.0 | `config.json` `stats.pi0` |
| 自助 B / seed | 2000 / 20261216 | `config.json` `bootstrap_B` / `bootstrap_seed` |
| 棋子最小 n | 60 | `config.json` `min_n_unit` |
| 羁绊最小 n | 40 | `config.json` `min_n_trait_bp` |
| 请求间隔 | 1.25 s | `config.json` `request_interval_sec` |
| patch 日历 | 19.1 2026-12-02 00:00 CST；19.2 2026-12-16 05:00 CST | `config.json` `patch_calendar_ts` |
| H2b 阈值 / 最小样本 | -0.10 / 5,600 | `experiments/PREREG.md`、`experiments/registry.csv` |
| H3b 阈值 / 最小样本 | -0.15 / 5,600；对照臂 ≥1,680 | `experiments/PREREG.md`、`experiments/registry.csv` |
| H2b/H3b 附加门槛 | ≥7 自然日、≥3 采集日 | `experiments/PREREG.md` |
| G5 | `n_patches=1, need=2`（硬编码） | `src/eval.py:133` |
| 官方榜 avg_rank 值域 | [1,8] | `src/official.py`、`DATA_DICT.md` |
| 淘汰时点容差 | `game_length + 0.5s` | `src/store.py` C10 |
| 日更采集默认 | cap 600、budget 1800s、窗口 CST 00:00 | `scripts/daily_collect.sh`、`docs/daily_collect.md` |

## 附录 B：本手册依赖但当前缺失的前置条件

1. **19.3 的 `T0` 与完整版本号未取得**。`state/official/recent_versions.json` 目前最新只有 `19.2.6144448`；没有 `T0` 就不能写日历，也不能跑首个快照。
2. **dim_v2 TFT 维表没有仓库内生成器**。`store/dim_v2/dim_tft_{unit,trait,item,augment}.csv` 仍是 `tft:19.2`，仓库也没有 `chess.js`/`equip.js` 原始快照；19.3 新实体无法在本仓库内复现更新。
3. **G5 无法复算**。`src/eval.py:133` 硬编码 `n_patches=1`，即使有 2 个完整 patch 也永远写 `1/2`；要晋级必须先改代码并过 `audit.py`。
4. **发布检查硬编码 19.2**。`src/release_check.py:23` 只检查报告里有没有 `19.2`；`src/portal.py`、`src/collect_report.py`、`src/quick_report.py`、多个页面生成器也硬编码 19.2。19.3 报告切换前，`RELEASE_OK` 不能证明版本正确。
5. **H2b/H3b 没有 runner**。`src/hypotheses.py` 只算 H1/H2/H3；且现有 gate（两臂各 ≥5,600）与 PREREG 的 H3b 对照臂 ≥1,680 冲突，需要先定实现。
6. **版本监听基线是测试数据**。`state/last_versions.json` 的 `baseline_at` 为 `test`，`NEW_VERSION` 不可信。
7. **set 硬编码为 19**。`src/store.py`、`src/filter_raw.py`、`src/expand.py` 都只收 `tft_set_number=19`；19.3 若换 Set，会在过滤阶段全丢，必须先改代码。
8. **偏差清单不同步**。`state/deviations.json` 已有 D1–D49，`DEVIATIONS.md` 只到 D20；编号与同步机制需要先修。
9. **过期标记没有自动化**。`docs/TFT-HARNESS-V1.md` §7.4 要求归档旧 patch 并标 `expired`，当前只能人工改页面；没有脚本。
10. **官方榜当前为过期状态**。`store/official/_meta.json` 的 `date=2026-12-19`、`version=19.2.6144448`，多张表 `empty`；T0 前要拿到 19.3 的完整版本号并验证 `OFFICIAL_GATE` 的 `fresh=true`。
11. **没有 patch 冻结/归档脚本**。本手册用 `tar + sha256 + chmod` 手工完成；没有自动保留策略与恢复演练记录。
12. **`name_resolve.CURRENT`、`lineup_model_check.PATCH`、`model_v2.PATCH_LABELS` 仍钉在 19.2**。这些是报告/模型链路的版本钉死点，19.3 发布前必须逐项核对，否则会出现“数据是 19.3、报告写 19.2”的错配。
