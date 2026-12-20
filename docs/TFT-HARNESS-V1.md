# TFT-HARNESS-V1：云顶之弈攻略研究 harness 规范

- 文档基准日：2026-12-16（Asia/Shanghai）
- 状态：**v1.2** 设计稿，**未经过实测校准**（见 §0.3、§5.4 校准冻结）
- 版本变更：v1 → v1.1 改三处（§4 主指标、§5 闸门 q 与样本量、新增 §5.4 校准冻结）；v1.1 → v1.2 只改 §7-P1 检出力验收目标。差异清单见 §10
- 适用范围：LOL 云顶之弈（TFT）排位环境下的阵容/棋子/装备/强化结论生产
- 前身：A 股 RSI 量化 harness（数据 PIT、100% 预注册、manifest+哈希、独立审计、风控准入、日更发布、试验登记），本文件做逐层映射，保留可审计性，去掉不适用项

---

## 0. 硬约束与推论

### 0.1 环境约束（本次更新）

| 编号 | 约束 | 对 harness 的直接后果 |
|---|---|---|
| C1 | 无任何官方/第三方 API | 全部数据靠页面抓取；无稳定 schema 契约，必须自建解析契约与结构变更检测 |
| C2 | 历史只能从采集首日（下称 **t0**，小写，时间原点）前向累积 | **不存在"回测"**，只有前向评估（walk-forward）。t0 之前的任何 patch 都不可重建 |
| C3 | 禁止回填 | 源站若返回窗口起始早于 t0 的聚合值，一律标 `left_censored=true`，只可探索、不可发布 |
| C4 | 数据源为二手聚合，抽样口径不可控 | 每条事实必须带 `source_id` + `source_grain`；跨源不一致要显式标记，不允许静默取一个 |
| C5 | 页面结构会被源站改版 | 解析器必须有字段契约校验，失败即隔离，不得写入 store |

### 0.2 关键推论（决定后面所有设计）

1. **t0 不可预填**。t0 = P0 阶段首次成功入库的抓取日，由 `store/catalog.db` 记录，写死在 `config/patches.yaml` 的 `t0` 字段。本文件不预设 t0 日期。
2. **首个观测 patch 必然残缺**。因 C2/C3，t0 所在 patch 只覆盖其存活期的一部分，记为 `left_censored`，**永远不能作为"完整 patch 表现"引用**，也不能参与跨 patch 稳定性计数。
3. **结论是"暂停可复现"而非"可回测"**。评估引擎每次运行产出 run_id + 输入哈希快照；同一 as_of 重跑必须逐位一致，换 as_of 允许结果变化（这是前向系统的正常行为，必须显式记录差异）。
4. **热度即风险**。量化里"资金容量"约束在 TFT 对应"被抢风险"：`presence_rate` 高意味着结论可执行性下降，进闸门 G8。
5. **热修是 PIT 陷阱**。patch_id 不变但数值被热修，会让"同 patch 内"样本非同质。必须建 `hotfix` 事件表，跨 patch 稳定性检验按热修切段。

### 0.3 本文件中的数值性质

- §4–§5 的所有阈值是**设计参数（默认值）**，不是实测结论。
- `config/gates.yaml` 的 `calibration.status` 初始为 `frozen`，满足 §5.4 三项冻结条件后才可转 `calibrated`。冻结期内**只允许产出 exploratory 结论**，不得发布推荐级/可用级结论（发布级见 §5.3；它与阵容强度 T0–T3、证据等级是两套符号）。
- v1.1 起主指标为 **`avg_placement`（平均名次）**，`top4_rate` 仅作同号佐证（§4.1）。所有"主指标"字样的判据一律指 `avg_placement`。
- v1.1 起发布级 FDR 阈值为 **q = 0.05**（按 §4.5 公式随发现预算动态收紧，见 §5.2 `q_gate`）。
- 任何阈值调整需在 `research/registry.sqlite` 的 `decisions` 表留 DEC 记录（改前值、改后值、理由、依据数据 run_id）。

---

## 1. 组件映射表

### 1.1 保留层（一一对应）

| # | 量化 harness 层 | TFT 对应层 | 核心机制 | 主要变化 |
|---|---|---|---|---|
| 1 | 数据层 + PIT | **ingest + store**（raw 不可变 + 按日快照） | 双时间轴（事件时间/知识时间）、as-of 视图、raw 重放 | 无 API、无复权、无停牌；改为 patch/热修事件 + 页面契约 |
| 2 | 研究预注册 | **research/prereg**（PR 卡 + 哈希锁） | 假设、比较对象、主指标、样本量、停止规则、分析计划哈希 | 从"因子假设"改为"阵容假设"，增加阵容定义归一化哈希 |
| 3 | 回测与评估 | **eval**（前向评估，非回测） | 指标唯一实现、分层、CI、FDR | 不能回测；只有 walk-forward 与既累积窗口 |
| 4 | 独立审计 | **audit**（复算 + 完整性 + 清单） | 哈希链校验、指标复算、未登记检验检查 | 增加"源站口径声明归档"与"跨源一致性" |
| 5 | 风控准入 | **发布闸门 G0–G9** | 样本/显著/稳定/可执行 | 删除资金类风控，改为可执行性（装备/经济/争抢） |
| 6 | 发布与 manifest | **publish/releases** | manifest.json + sha256 + 来源清单 + 不确定项 | 报告增加"版本钉死块"与"过期标记" |
| 7 | 运维日更 | **ops**（cron + 健康 + 告警） | 日更、断源告警、结构变更隔离、patch 切换 | 增加 robots/ToS 与限频；无 API 配额，改为自我限速 |
| 8 | 试验登记（N/DSR） | **registry**（PR + tests + decisions） | 累计检验数 N、家族 m、BH-FDR、选择性报告检查 | DSR 的"试验数惩罚"→ FDR + 家族披露；不做夏普校正 |

### 1.2 不适用项与替代指标

| 量化概念 | 为何不适用 | TFT 替代指标 | 落点 |
|---|---|---|---|
| 资金容量 / Capacity | 无资金、无仓位，结论不被容量削减 | **样本量与段位覆盖广度**（结论适用人群宽度）+ **presence_rate 争抢度** | G2、G8 |
| 交易成本 / 滑点 / 冲击成本 | 无成交环节 | **执行成本代理**：成型所需核心装备数、关键等级/搜牌节点、是否依赖 5 费卡；`econ_feasible` 布尔 | G8 |
| 组合权重 / 杠杆 / 再平衡 | 攻略是"打这套"，不是配比 | 多路线**并列**给出（主路线 + 转型路线），不做权重 | publish 模板 |
| 停牌 / 退市 / 复权 | 无证券生命周期 | **实体生命周期**：棋子/装备/强化在 patch 内被移除、被热修改动 | `lifecycle` + `hotfix` 表 |
| 财报公告 PIT | 无公告 | **patch 生效日 + 热修生效时刻**（双事件）；版本漂移 | `patch`、`hotfix` 表、§4.6 |
| 基准指数 | 无指数 | **同 patch / 同段位 / 同队列的全阵容池加权基线**（非简单平均） | §4.2 `pool_baseline` |
| 夏普 / DSR | 无收益序列，仅名次 | 平均名次与前后四率的**效应量 + CI**；多重检验用 BH-FDR | §4.4、§4.5 |
| 因子暴露 / 行业中性 | 无因子模型 | **段位分层一致性 + 跨 patch 一致性**（异质性检验） | G5、G6 |

---

## 2. 系统架构与目录布局

### 2.1 数据流（单向，禁止逆向写入）

```
[源站页面]
   │  抓取（限频/重试/UA）
   ▼
ingest/raw/            原文不可变，按 sha256 命名，只增不改
   │  解析（纯函数）+ 契约校验
   ▼
ingest/extract → store/staging（校验通过）
   │  合表、去重、打双时间戳
   ▼
store/snapshots/       按 dt 分区的每日快照（immutable）
   │  as-of 视图（唯一取数入口）
   ▼
eval/runs/{run_id}     指标 + 中间产物 + run_manifest.json
   │  预注册比对（PR 卡）
   ▼
audit/reports/         独立复算 + 完整性 + 清单
   │  闸门判定（gates.yaml）
   ▼
publish/releases/{release_id}/   报告 + manifest + sources + uncertainty
   ▲
ops/                   调度、健康、告警、patch 切换、过期标记
```

### 2.2 目录树（可执行创建）

```bash
mkdir -p tft-harness/{config,docs} \
  ingest/{crawlers,scheduler,extract,raw/{sources,quarantine},meta} \
  store/{schema,staging,snapshots,entities,facts} \
  eval/{runs,lib} \
  research/{prereg,registry} \
  audit/{verify,reports,integrity} \
  publish/{drafts,releases} \
  ops/{cron,health,alerts,logs}
```

```
tft-harness/
├── config/
│   ├── sources.yaml          # 源清单：url 模板、选择器版本、限频、ToS 结论
│   ├── patches.yaml          # t0、patch 表（人工确认生效日）、热修登记
│   ├── tiers.yaml            # 段位分桶定义、队列白名单、区域白名单
│   ├── gates.yaml            # 闸门阈值唯一真源（§5.2 示例）
│   └── comps.yaml            # 阵容定义（归一化后算 comp_key）
├── ingest/
│   ├── crawlers/{source_id}.py     # 只负责取页面，不解析
│   ├── scheduler/tick.py           # 生成抓取任务（日更/patch 探测）
│   ├── extract/{source_id}.py      # 纯函数：raw -> records，可离线重放
│   ├── raw/{source_id}/YYYY/MM/DD/{crawl_ts}_{sha8}.html|json
│   ├── raw/quarantine/YYYY-MM-DD/{reason}/{file}
│   └── meta/{fetch_log.jsonl, selector_versions.yaml, contract.json}
├── store/
│   ├── schema/{patch.sql,entity.sql,fact.sql,registry.sql}
│   ├── staging/YYYY-MM-DD/{source_id}.parquet
│   ├── snapshots/dt=YYYY-MM-DD/{source_id}.parquet      # 只增不改
│   ├── entities/{patch,hotfix,unit,trait,item,augment,comp_def}.parquet
│   ├── facts/{comp_stats,match,unit_stats,augment_stats}/
│   └── catalog.db                # 文件→sha256→行数→时间窗→supersedes
├── eval/
│   ├── lib/{metrics.py,stats.py,stratify.py,asof.py}    # 指标唯一实现
│   └── runs/{run_id}/{metrics.parquet,report_fragment.json,run_manifest.json,log.txt}
├── research/
│   ├── prereg/{PR-0001.md,PR-0001.json}
│   └── registry/registry.sqlite   # prereg / tests / decisions 三表
├── audit/
│   ├── verify/recompute.py        # 独立复算（不调用 eval/lib）
│   ├── integrity/chain.jsonl      # 哈希链：每次发布追加上一环 hash
│   └── reports/AUD-YYYY-MM-DD-NN.md
├── publish/
│   ├── drafts/
│   └── releases/{release_id}/{report.html,manifest.json,sources.json,uncertainty.md}
└── ops/
    ├── cron/{daily.yaml,patch_watch.yaml}
    ├── health/check.py
    ├── alerts/YYYY-MM-DD.jsonl
    └── logs/
```

### 2.3 各层职责与 I/O 契约

| 层 | 输入 | 输出 | 不允许做的事 |
|---|---|---|---|
| ingest | URL 模板、限频配置 | `raw/**`（不可变）、`meta/fetch_log.jsonl` | 不改 raw；不解析；不因解析失败而删 raw |
| extract | 单个 raw 文件 | records（JSONL/parquet）+ 契约校验结果 | 不发网络请求；不读 staging 以外的状态 |
| store | staging 记录 | `snapshots/dt=*/`、entities、facts、catalog | 不做统计；不写 raw；不覆盖历史快照 |
| eval | as-of 视图 + `comps.yaml` + PR 卡 | `eval/runs/{run_id}/` | 不直接读 raw；不读未登记实体 |
| research | PR 卡、run 结果 | registry 记录、PR 状态迁移 | 不允许登记后修改主指标/样本量（只能新开 PR） |
| audit | run 产物 + store 快照 + raw | 审计报告、通过/否决 | 不复用 eval 代码路径；必须独立实现复算 |
| publish | 通过闸门的 run | release 目录 + manifest + 哈希链 | 不发布未过 G7 的结论；不静默改旧 release |
| ops | cron、health 指标 | 告警、过期标记、quarantine | 不自动改阈值；patch 生效日只能人工确认 |

---

## 3. 数据模型

### 3.1 双时间轴（PIT 口径）

每个事实行必须同时具备两条时间：

| 轴 | 字段 | 含义 | 用途 |
|---|---|---|---|
| 事件时间 | `patch_id` / `window_start` `window_end` / `match_ts` | 样本**何时发生**（游戏时间） | 决定归属哪个 patch、是否跨热修 |
| 知识时间 | `captured_at`（首次抓取时刻，UTC）、`captured_at_max`（窗口内最后一次抓取） | 我们**何时才知道** | as-of 查询，防止用未来数据 |

PIT 三条硬规则（写入 `eval/lib/asof.py`，所有取数必须走此函数）：

- **R1 as-of 上界**：`captured_at <= as_of_knowledge`，且 `window_end <= as_of_event`。报告 as_of 之后才抓到的数据，禁止进入该报告。
- **R2 patch 归属**：`patch.effective_at <= window_start` 且 `window_end <= patch.retired_at`。禁止把 P+1 的数据回填给 P（热修/新卡会改变环境，回填等于用未来信息）。
- **R3 左删失**：`window_start < t0` 或 `captured_at` 落在 t0 当日的行，标 `left_censored=true`，只进 exploratory 视图，不进发布视图。

```sql
-- 唯一取数入口（示意，DuckDB）
CREATE VIEW v_publish_comp_stats AS
SELECT * FROM fact_comp_stats
WHERE NOT left_censored
  AND games >= (SELECT value FROM cfg WHERE key='n_min_cell')          -- 由 eval 注入
  AND window_end <= (SELECT retired_at FROM patch WHERE patch_id = fact_comp_stats.patch_id);
```

**不可变性与修订**：同一 `(patch_id, comp_key, tier_bucket, window)` 在后续抓取中数值变化 → 写入新行（新 `captured_at`），旧行保留；`catalog.db.supersedes` 记录指向。若 `top4` 差值 > **1.5pp**，触发 audit 复核（源站口径可能变更）。

### 3.2 维度表

```sql
-- store/entities/patch.parquet
CREATE TABLE patch (
  patch_id      VARCHAR PRIMARY KEY,   -- 形如 '<major>.<minor>'；值由源站标题解析 + 人工确认，禁止手填猜测
  season_id     VARCHAR NOT NULL,
  patch_label   VARCHAR,               -- 源站原文标题，留档
  announced_at  DATE,
  effective_at  DATE NOT NULL,         -- 事件时间起点（本地时区当日 00:00）
  retired_at    DATE,                  -- 下一 patch 生效日前一天；未知则 NULL 且禁止发布该 patch
  source_url    VARCHAR NOT NULL,
  captured_at   TIMESTAMPTZ NOT NULL,
  confirmed_by  VARCHAR NOT NULL,      -- 人工确认人（生效日必须人审）
  status        VARCHAR NOT NULL CHECK (status IN ('scheduled','active','retired','unknown')),
  UNIQUE (effective_at)
);

-- store/entities/hotfix.parquet —— 无 patch_id 变化但数值被改的事件
CREATE TABLE hotfix (
  hotfix_id     VARCHAR PRIMARY KEY,
  patch_id      VARCHAR NOT NULL REFERENCES patch(patch_id),
  effective_at  TIMESTAMPTZ NOT NULL,
  scope         VARCHAR,               -- 'unit' | 'trait' | 'item' | 'augment' | 'system'
  affected_keys VARCHAR,               -- JSON 数组
  description   VARCHAR,
  source_url    VARCHAR NOT NULL,
  captured_at   TIMESTAMPTZ NOT NULL
);

-- 版本化维度：主键统一为 (patch_id, <entity>_key)
CREATE TABLE unit   (patch_id, unit_key, name_zh, name_en, cost SMALLINT,
                     traits VARCHAR /*JSON*/, is_removed BOOLEAN, raw_ref VARCHAR,
                     PRIMARY KEY (patch_id, unit_key));
CREATE TABLE trait  (patch_id, trait_key, name_zh, breakpoints VARCHAR /*JSON: [2,4,6]*/,
                     style VARCHAR, PRIMARY KEY (patch_id, trait_key));
CREATE TABLE item   (patch_id, item_key, name_zh, category VARCHAR, components VARCHAR /*JSON*/,
                     PRIMARY KEY (patch_id, item_key));
CREATE TABLE augment(patch_id, augment_key, name_zh, tier VARCHAR, stage_pool VARCHAR,
                     PRIMARY KEY (patch_id, augment_key));
-- category ∈ component|completed|artifact|emblem；tier ∈ silver|gold|prismatic
-- is_removed 支撑"退市"替代：实体生命周期在 patch 内可见

-- 阵容定义（研究单元）：comp_key 为归一化哈希，保证可复现
CREATE TABLE comp_def (
  comp_key      CHAR(64) PRIMARY KEY,  -- sha256(排序后的 units + core_items + trait_breakpoints)
  comp_id       VARCHAR NOT NULL,      -- 人类可读短名，如 'A1'
  patch_id      VARCHAR NOT NULL,
  units         VARCHAR NOT NULL,      -- JSON 数组，排序后参与哈希
  core_units    VARCHAR NOT NULL,
  traits_req    VARCHAR NOT NULL,      -- JSON: {"trait_key": breakpoint}
  carry         VARCHAR,
  item_priority VARCHAR,               -- JSON，长度 ≤3
  level_curve   VARCHAR,               -- JSON: {"7": "4-1", "8": "4-5"} 等节点
  status        VARCHAR NOT NULL CHECK (status IN ('preregistered','exploratory','retired')),
  defined_at    TIMESTAMPTZ NOT NULL
);
```

> 阵容归类以**本站 `comp_def` 为准**；源站的阵容标签通过 `config/comps.yaml` 的 `mapping` 映射。未映射率 > **10%** 的 patch 不得发布（G2 附加条）。

### 3.3 事实表：阵容统计（最小字段集，核心）

```sql
-- store/facts/comp_stats/  —— 分区：patch_id / tier_bucket
CREATE TABLE fact_comp_stats (
  patch_id       VARCHAR NOT NULL,
  comp_key       CHAR(64) NOT NULL,
  tier_bucket    VARCHAR NOT NULL,     -- config/tiers.yaml 定义
  queue          VARCHAR NOT NULL,     -- 仅 'ranked_standard'
  region         VARCHAR NOT NULL,
  window_start   DATE NOT NULL,
  window_end     DATE NOT NULL,
  games          INTEGER NOT NULL,     -- 该单元样本对局数（分母）
  pool_games     INTEGER,              -- 同单元全部阵容对局数；缺失则 pick_rate 置 NULL
  top4           INTEGER,              -- 名次 1–4 次数
  wins           INTEGER,              -- 名次 = 1 次数
  bottom4        INTEGER,              -- 名次 5–8 次数
  placement_hist VARCHAR,              -- JSON: [c1..c8]，用于对账（§3.5）
  avg_placement  DECIMAL(4,3),
  pick_rate      DECIMAL(6,5),         -- games / pool_games；NULL 表示源站无分母
  source_id      VARCHAR NOT NULL,
  source_grain   VARCHAR NOT NULL,     -- 源站聚合粒度自述，如 'comp×tier×patch'
  captured_at    TIMESTAMPTZ NOT NULL, -- 知识时间（首次）
  captured_at_max TIMESTAMPTZ NOT NULL,
  coverage_ratio DECIMAL(4,3),         -- 观测天数 / patch 存活天数
  left_censored  BOOLEAN NOT NULL,
  quality_flags  VARCHAR,              -- JSON: ['no_denominator','hist_mismatch','source_conflict']
  PRIMARY KEY (patch_id, comp_key, tier_bucket, queue, region,
               window_start, window_end, source_id)
);
```

**主键设计理由**：`source_id` 进主键 → 同单元多源并存、不互相覆盖，便于跨源一致性检查（两源 `top4` 差 > **3.0pp** → `source_conflict`，禁止发布该单元）。

### 3.4 事实表：对局级（可选但强烈优先）

对局级数据是"聚类自助法"和"对局分布"替代指标的前提。若 P0 只能拿到聚合表，则 §4.3 的 CI 退化为按日 block bootstrap，并在报告中声明。

```sql
CREATE TABLE fact_match (
  match_id     VARCHAR PRIMARY KEY,    -- 源站 id；无 id 时用 sha256(participants 序列) 且标 synthetic
  patch_id     VARCHAR NOT NULL,
  queue        VARCHAR NOT NULL,
  region       VARCHAR NOT NULL,
  tier_bucket  VARCHAR NOT NULL,
  match_ts     TIMESTAMPTZ NOT NULL,
  game_version VARCHAR,                -- 源站给出的客户端版本，用于校验 patch 归属
  captured_at  TIMESTAMPTZ NOT NULL,
  left_censored BOOLEAN NOT NULL
);

CREATE TABLE fact_participant (
  match_id     VARCHAR NOT NULL REFERENCES fact_match(match_id),
  slot         TINYINT NOT NULL,       -- 1..8
  placement    TINYINT NOT NULL CHECK (placement BETWEEN 1 AND 8),
  level        TINYINT,
  gold_left    SMALLINT,
  comp_key     CHAR(64),
  units        VARCHAR,                -- JSON
  items        VARCHAR,                -- JSON
  augments     VARCHAR,                -- JSON，长度 ≤3
  PRIMARY KEY (match_id, slot)
);
```

### 3.5 一致性校验（store 写入前必过）

| 校验 | 规则 | 失败处置 |
|---|---|---|
| 计数闭合 | `top4 + bottom4 = games` 且 `top4 ≥ wins` | 拒收该行，`quality_flags=['count_mismatch']` |
| 分布闭合 | `sum(placement_hist) = games`，且各名次占比之和 ∈ [0.995, 1.005] | `hist_mismatch`，降级为"仅展示" |
| 名次值域 | `1.0 ≤ avg_placement ≤ 8.0`，且与 hist 计算值差 ≤ 0.02 | 同上 |
| 分母一致 | `pick_rate` 存在时 `games/pool_games` 与源站值差 ≤ 0.001 | `no_denominator` |
| 时间归属 | `window_end ≥ window_start`；`patch.effective_at ≤ window_start` | 拒收 |
| 实体存在 | `comp_key` 的所有 unit 在 `unit(patch_id)` 中存在 | 拒收（防止编造棋子） |

---

## 4. 评估指标与统计口径

### 4.1 指标定义（唯一实现：`eval/lib/metrics.py`）

| 指标 | 定义 | 值域 | 角色（v1.1） |
|---|---|---|---|
| 平均名次 `avg_placement` | `mean(placement_i)`，i=1..n | 1.000–8.000 | **主指标（唯一）**：G3/G4/G5 全部按它判定 |
| 前四率 `top4_rate` | `top4 / games` | 0–1 | **同号佐证**：方向必须与 `Δavg` 一致（`Δavg<0 ⇔ Δtop4>0`）；不一致即标"指标冲突"，不得发布 |
| 吃鸡率 `win_rate` | `wins / games` | 0–1 | 辅助，禁止单独作为发布依据 |
| 后四率 `bottom4_rate` | `bottom4 / games` ≡ `1 − top4_rate` | 0–1 | 仅作展示，不单独检验（避免同一信息重复检验） |
| 选取率 `pick_rate` | `games / pool_games`（同 patch·段位·队列·区域） | 0–1 | 分母缺失即 NULL，**不得用 games/总对局估算** |
| 登场率 `presence_rate` | 含该实体（单卡/装备/强化）的对局数 / 总对局数 | 0–1 | 实体维度用此，阵容维度用 pick_rate，两者不混用 |

> v1.1 变更：主指标由"二选一"固定为 `avg_placement`。理由：闸门效应量 `−0.10 名次` 与 `+1.5pp 前四率` 不是同一尺度，top4 做大样本检验时对尾部（第 5–8 名排列）不敏感，容易把"稳定 3–6 名"误判为强。top4 保留为**同号佐证**，用于拦截方向矛盾（例如均名次变好但前四率下降 = 吃鸡/垫底双极化，属高风险形态）。

**基线（替代基准指数）**：

```
pool_baseline_top4 = Σ(games_c × top4_rate_c) / Σ(games_c)      # 对局数加权，不是简单平均
Δtop4 = top4_rate_comp − pool_baseline_top4
Δavg  = avg_placement_comp − pool_baseline_avg
```

简单平均会把冷门阵容权重放大，属口径错误，代码里禁止出现 `np.mean(top4_rates)` 形式。

### 4.2 样本量下限

| 用途 | 下限 | 依据 |
|---|---|---|
| 仅展示（图表/观察栏） | `n ≥ 200` | 平均名次 SE ≈ 0.162（σ≈2.29），只够看趋势 |
| **允许发布（单 patch 单元）** | **`n ≥ 5,600`** | 见下方推导：`Δavg = −0.10` 的 95% CI 排除 0，且计入 8 人同局聚类 |
| 分层后子单元 | `n ≥ 1,680` | `⌈5,600 × 0.30⌉`；不足则合并段位桶（钻石+大师），并在报告披露合并 |
| 时间覆盖 | `≥ 7` 个自然日 且 `≥ 3` 个不同采集日 | 避免单日/单次快照偏 |
| patch 覆盖 | `coverage_ratio ≥ 0.70` | 否则标"部分覆盖" |

**n = 5,600 的推导（可复算，不得凭感觉改）**

```
n_min = ⌈(z · σ / |Δ|)² × (1 + (k−1)·ρ)⌉
     z = 1.96（95% 双侧）, σ = 2.29（名次 1–8 均匀分布的理论 SD ≈ sqrt(63/12)）
     |Δ| = 0.10, k = 8（每局 8 人）, ρ = 同局簇内相关
基础项 (1.96 × 2.29 / 0.10)² = 2,014
ρ 未校准时取保守上界 0.25 → 设计效应 1 + 7×0.25 = 2.75
n_min = 2,014 × 2.75 = 5,538 → 向上取整到百位 = 5,600
```

- ρ 一旦按 §5.4 完成校准（需 ≥600 局），门槛必须按上式重算：`ρ̂ < 0.25` 则下调、`> 0.25` 则上调，改则留 DEC。
- 不允许用"样本不够但趋势明显"降门槛；不够就是 exploratory。
- **已知后果**：单 patch 内按 `(patch, tier, comp)` 切单元后，多数阵容在 5,600 门槛下不达标 → 本季（仅 19.2 一个完整 patch）能进推荐级/可用级的结论预计很少，其余按 §5.3 落观察级。这是有意为之，不是缺陷。

### 4.3 置信区间

| 指标 | 方法 | 参数 |
|---|---|---|
| 比例类（top4 / win / bottom4） | **Wilson score interval** | `z=1.96`（95%） |
| 连续类（avg_placement） | **聚类自助法** | `B=2000`，percentile 95% |
| 聚类单元 | 有 `fact_match` → 按 `match_id` 重抽（同局 8 人相关）；否则 **按采集日做 block bootstrap** | 聚类单元必须在报告声明 |

Wilson（避免小样本正态近似失效）：

```
center = (p̂ + z²/(2n)) / (1 + z²/n)
half   = z / (1 + z²/n) × sqrt(p̂(1−p̂)/n + z²/(4n²))
```

**独立性说明**：同一对局的 8 名玩家不是独立样本，同一日的环境也不独立。因此比例类指标在 n > 5000 时仍以聚类自助法复核一次；两法 CI 宽度差异 > 20% 时以聚类法为准并记录。

### 4.4 效应量门槛（显著之外还要有用）

v1.1 起，效应量判定只看主指标 `avg_placement`；`top4` 退为**方向佐证**，不设独立效应量门槛。

| 项 | 判据 | 说明 |
|---|---|---|
| **主判据（唯一）** | `Δavg ≤ −0.10` **且** 95% CI 不含 0（上界 `< 0`） | 负号表示名次更好；"CI 不含 0"与"效应量"必须同时满足，缺一即不过 G4 |
| `top4` 同号佐证 | `Δavg < 0` 时要求 `Δtop4 > 0`；方向相反即 `metric_conflict` | 不一致通常意味着吃鸡率/垫底率同时升高（双极化），可执行性差，直接拒发 |
| `win_rate` | 不设门槛 | 仅披露，禁止用于"强/弱"结论 |
| `pick_rate` 反证 | `pick_rate < 1%` 且 n 达标时，`Δavg` 门槛收紧到 `≤ −0.15` | 极低选取率常伴随阵容定义偏差（§3.2 未映射），噪声更大 |
| 效应量换算参考 | `Δavg = −0.10` ≈ `Δtop4 ≈ +1.5pp` 量级，二者非严格等价，仅作量级对照，不得互换替代 | — |

### 4.5 多重检验与选择性报告

采用 **Benjamini–Hochberg 过程 + 损失比阈值 q（目标 0.05）**。BH 负责排序与逐步判定，q 由下式随"发现预算消耗"动态收紧：

```
q_current = (1 − d/L_v) / (r + 1 − d/L_v)          r = c_FP / c_FN = 9
q_gate    = min(0.05, q_current)                    # 发布硬阈值
```

| 符号 | 含义 | 取值 / 来源 |
|---|---|---|
| `r` | 误纳成本 / 误弃成本（假阳性 / 假阴性代价比） | **9**（写死；改则留 DEC） |
| `d` | 该版本内**已通过**的发现数（`registry.tests.decision='pass'` 累计，含本报告） | 由 registry 实时计算 |
| `L_v` | 该版本的**发现预算**（预注册声明本版本最多认多少条结论） | PR 卡 `loss_budget_lv` 字段；默认 `20`（`publish/L_v_max: 20`） |
| `q_i` | 第 i 个检验的 BH 调整后 q 值 | 由 p 值按 BH 公式算出 |
| `q_gate` | 实际发布阈值 | `min(0.05, q_current)`，逐次记录 |

**取值校验（可直接核对）**

```
d = 0   → q_current = 1/(9+1)          = 0.100
d/L_v = 0.526 → q_current = 0.474/9.474 = 0.050   ← 0.05 对应的预算消耗点
d/L_v = 0.8   → q_current = 0.200/9.200 = 0.0217
d → L_v       → q_current → 0（预算用尽，停止新增结论）
```

即：`q = 0.05` 是**当前执行点**（等价于 `d/L_v ≈ 0.526`，`L_v=20` 时即第 11 个发现起），公式保证发现越多越严，不允许"先松后紧再放回去"。`q_gate` 在任何时点不得上调；上调只能开新版本并留 DEC。

- **家族定义（预先固定）**：同一 PR、同一 patch、同一主指标（`avg_placement`）下的全部阵容比较 = 一个家族，家族大小 `m` 必须在 PR 卡中声明。
- **π₀ 处理**：π₀ 未校准前（§5.4）一律取 `π₀ = 1`，即退化为标准 BH，不做自适应加权。
- **登记强制**：每次检验写 `registry.tests` 一行（含 `q_i`、`m_family`、`d`、`L_v`、`q_gate`）；`N_total = count(tests)`。
- **披露强制**：报告必须写明 `N_total`、`m_report`、`d`、`L_v`、`q_current`、`q_gate`、被否决假设数。`N_total` 与 `m_report` 比值异常（例如长期只报 1 个检验）触发 audit。
- **序贯看数据**：允许，但必须用 alpha-spending（O'Brien–Fleming 近似）预注册，且中间看数次数 ≤ 3；否则按固定样本执行。看数次数计入 π₀ 的"检验周期"计数（§5.4）。
- **禁止**：看完数据再改主指标、再改段位范围、再把不显著的重命名为"观察"来凑结论 —— 这些一律记为 `p-hacking`，PR 关闭且不可复用。

### 4.6 分层与版本漂移

分层维度（每个结论都必须给出，缺一不发布）：

| 维度 | 取值来源 | 报告要求 |
|---|---|---|
| `patch_id` | `patch` 表 | 主结论只在**完整 patch** 上给 |
| `tier_bucket` | `config/tiers.yaml`（如 钻石 / 大师 / 宗师+王者） | 主段位 + 相邻段位对照 |
| `queue` | 仅 `ranked_standard` | 双人模式等不混入 |
| `region` | 白名单 | 跨区差异作为不确定项 |
| 时间窗 | `window_start/end` | 必须给出样本天数 |
| 热修分段 | `hotfix` 表 | 跨热修的样本必须切段或标注 |

**版本漂移判据**（进 G5，v1.1 起按主指标 `Δavg` 判定）：

```
对每个完整 patch p_i：Δavg(p_i)，95% CI_i（聚类自助法）
稳定性通过 ⇔ ① 符号一致（全部 < 0）
           ② 随机效应合并后 I² < 0.50（Cochran Q 的 p > 0.05）；σ_ξ 见 §5.4
           ③ 完整 patch 数 ≥ 2
           （Δtop4 只需同号，不参与 G5 判定）
```

**漂移监控指标**（ops 每日计算，超阈值告警）：

| 指标 | 计算 | 告警阈值 |
|---|---|---|
| 阵容池 JS 散度 | 相邻两日 pick_rate 分布的 Jensen–Shannon 距离 | `> 0.15` |
| 名次均值日漂移 | `|avg_placement_t − avg_placement_{t−1}|`（同 patch） | `> 0.08` |
| 热修后跳变 | 热修生效日前后 48h 的 Δtop4 差 | `> 2.0pp` |

---

## 5. 发布闸门与判据

### 5.1 闸门（全部为 AND，任一失败即不得进入推荐级/可用级）

| 闸门 | 判据 | 失败后果 |
|---|---|---|
| **G0 版本钉死** | 赛季、patch_id、patch 生效日、数据 as_of、每个来源 URL + 访问日期全部存在且非空 | 拒发 |
| **G1 预注册** | `prereg.created_at < 首次看到该假设数据的时间`；分析计划哈希未被修改；主指标唯一 | 降级为 exploratory，只能进"观察"栏 |
| **G2 样本** | 单 patch 单元 `n ≥ 5,600`；分层子单元 `≥ 1,680`；`≥7` 天且 `≥3` 采集日；`coverage_ratio ≥ 0.70`；未映射率 `≤ 10%` | 拒发（可展示） |
| **G3 显著性** | 主指标 `avg_placement`：聚类 bootstrap 95% CI **上界 < 0**；且 BH 调整后 `q_i ≤ q_gate`（`q_gate = min(0.05, q_current)`，§4.5）；`top4` 须同号，否则 `metric_conflict` 拒发 | 拒发 |
| **G4 效应量** | `Δavg ≤ −0.10` **且** 95% CI 不含 0；`pick_rate < 1%` 时收紧到 `≤ −0.15`；`top4` 仅作同号佐证、不设独立门槛 | 拒发 |
| **G5 跨 patch 稳定** | 完整 patch ≥ 2；符号一致；`I² < 0.50` | 标"单版本观察"，不作推荐 |
| **G6 段位一致** | 主段位与相邻段位不出现"符号反转且 CI 不重叠" | 标"分段位分歧"，实际口径改为双段位并列 |
| **G7 独立审计** | 复算差异 `≤ 1e-6`；输入/输出哈希全链可校验；未登记检验数 `= 0`；raw 可重放到同哈希 | 拒发，回 P1 |
| **G8 可执行性** | 核心装备 ≤ 2 件；关键等级/搜牌节点明确；`econ_feasible = true`；`presence_rate > 25%` 必须给替代路线 | 降级为"条件推荐" |
| **G9 时效** | patch 变更或热修后 24h 内旧结论标 `expired` | 静默沿用视为发布事故 |

### 5.2 `config/gates.yaml`（可执行默认值）

```yaml
version: 1.1
calibration:
  status: frozen              # frozen | calibrated；解锁条件见 §5.4
  baseline_as_of: null
  inputs:
    rho:   {required_matches: 600,  current_matches: 0}   # 同局簇内相关
    pi0:   {required_cycles: 100,   current_cycles: 0}    # 真实无效应占比
    sigma_xi: {required_patches: 3, current_patches: 0}   # patch 随机效应 SD
  on_uncalibrated:
    pi0_fixed: 1.0            # 未校准 → 取 π₀=1，退化为标准 BH
    max_level: observe        # 最高只能发到观察级（发布级，不是强度 T3）
    forbid_q_relax: true      # 禁止放宽 q_gate

gates:
  G0_version_pinned:
    require: [season_id, patch_id, patch_effective_at, data_as_of,
              source_url, accessed_at]
  G1_prereg:
    preregistered_before_first_data: true
    analysis_plan_hash_locked: true
    exploratory_landing: ["观察"]
  G2_sample:
    n_min_publish: 5600       # ⌈2014 × (1+7×0.25)⌉ 取整百，见 §4.2
    n_min_cell: 1680          # ⌈5600 × 0.30⌉
    days_min: 7
    distinct_capture_days_min: 3
    coverage_ratio_min: 0.70
    unmapped_ratio_max: 0.10
  G3_significance:
    alpha: 0.05
    primary_metric: avg_placement
    ci: {placement: cluster_bootstrap, proportion: wilson}
    bootstrap_B: 2000
    cluster_unit: match_id      # 无对局级 → capture_date
    multiple_testing:
      method: BH
      q_target: 0.05
      q_formula: "(1 - d/L_v) / (r + 1 - d/L_v)"
      q_gate_rule: "min(q_target, q_current)"
      r_cost_ratio: 9           # c_FP / c_FN
      loss_budget_lv_default: 20
      pi0: 1.0                  # 未校准固定
  G4_effect:
    metric: avg_placement
    delta_avg_placement_max: -0.10
    delta_avg_placement_max_lowpick: -0.15
    lowpick_threshold: 0.01
    ci_excludes_zero: true
    top4_role: same_sign_only     # 佐证，不设门槛
  G5_cross_patch:
    complete_patches_min: 2
    metric: avg_placement
    sign_consistency: true
    i2_max: 0.50
  G6_tier_consistency:
    sign_flip_with_nonoverlap_ci_max: 0
  G7_audit:
    recompute_abs_tol: 1e-6
    unregistered_tests_max: 0
    raw_replay_hash_equal: true
  G8_executability:
    core_items_max: 2
    presence_rate_warn: 0.25
    econ_feasible_required: true
  G9_expiry:
    expire_within_hours: 24

sources:
  default_rate_limit: {per_domain_qps: 0.5, concurrency: 1, daily_cap: 400}
  retry: {max_attempts: 3, backoff_s: [2, 8, 30], jitter: true,
           retry_on: [500, 502, 503, 504, timeout], no_retry_on: [400, 401, 404]}
  block_on: [403, 429]        # 命中即退避 3600s 并告警
```

### 5.3 发布分级（报告里必须标注）

**本节只定义发布级**：一条结论能不能对外说、该用什么措辞。发布级用中文词面（推荐/可用/观察），**不占用 T 符号**。

**三套符号互不换算，禁止写等号：**

| 符号/词面 | 只表示什么 | 不表示什么 |
|---|---|---|
| **T0–T3** | **阵容强度**（T0 成型无敌、T1 很强、T2 能用、T3 勉强能玩），只在攻略页使用 | 不表示证据等级，不表示能否发布 |
| **推荐 / 可用 / 观察** | **发布级**（本节下表），由 G0–G9 闸门决定 | 不表示阵容强弱 |
| **`exploratory_only` / `confirmatory` 等** | **证据等级**（统计口径与样本是否够） | 不表示阵容强弱，不与发布级逐级对应 |

> 禁止写法示例：`T3 = exploratory_only`、`结论强度上限 T3（探索级）`、`冻结在 T3`。正确写法：`证据等级上限 exploratory_only`、`发布级最高为观察`、`阵容强度 T3（勉强能玩）`。

| 发布级 | 条件 | 允许的措辞 |
|---|---|---|
| **推荐** | G0–G9 全过，`calibration.status = calibrated` | "数据强，可按此打" |
| **可用** | G0–G4、G6–G8 过，G5 仅 1 个完整 patch | "单版本偏强，待下一版本确认" |
| **观察** | G1–G2 过，G3 或 G4 未过 | "样本内看着不错，不构成推荐" |
| **经验** | 无数据支撑（高分段共识、主播思路） | 必须单列，标"经验"，不得与数据混排 |
| **过期** | 触发 G9 | "已过期，见新版本" |

> 冻结期内推荐级不可达：`calibration.status = frozen` 时最高只到可用级；`frozen` 且仅 1 个完整 patch 时最高观察级。这里的"可用级/观察级"是发布级，不是阵容强度 T1/T3。

### 5.4 校准冻结条件（v1.1 新增）

三个校准参数各自有**数据门槛**，任一未达即 `calibration.status = frozen`，且冻结期内的行为按 §5.2 `on_uncalibrated` 执行。

| 参数 | 含义 | 影响什么 | 解锁门槛 | 未达时的替代做法 |
|---|---|---|---|---|
| **ρ**（rho） | 同局 8 名玩家的**簇内相关系数**，决定聚类自助法的设计效应 | G2 的 `n_min`（§4.2 公式）、CI 宽度 | **≥ 600 局**（8 人/局 → ≥ 4,800 participant 行，含 `fact_match`） | 取保守上界 `ρ = 0.25`，`n_min = 5,600` 不降 |
| **π₀**（pi0） | 真实**无效应假设占比**，决定 FDR 的自适应程度 | G3 的 `q_gate`（π₀ 加权 BH） | **≥ 100 个检验周期**（`registry` 中已关闭的 family 计数；一次看数 = 一个周期） | 固定 `π₀ = 1`，退化为标准 BH（更保守） |
| **σ_ξ**（sigma_xi） | patch 间**随机效应标准差**，决定跨 patch 合并与 I² | G5 的稳定性判定、漂移模型 | **≥ 3 个完整 patch**（每 patch `coverage_ratio ≥ 0.70` 且 ≥7 天） | 不做随机效应合并，G5 只判"符号一致"，不输出合并估计 |

**冻结判定（必须可被脚本复算）**

```
frozen ⇔ (rho_matches < 600) OR (pi0_cycles < 100) OR (sigma_xi_patches < 3)
calibrated ⇔ 三者同时达标
每次 eval 运行在 run_manifest.json 写：
  {"calibration_status": "...", "rho": {...}, "pi0": {...}, "sigma_xi": {...},
   "blocking": ["rho", "pi0", "sigma_xi"]}   # 列出未达项
```

**冻结期硬约束**

1. 不得下调 `n_min_publish`、不得放宽 `q_gate`、不得把 FDR 换成更松的方法。
2. 不得用"临时 ρ"或"经验 π₀"顶替；只能用上表"未达时的替代做法"的保守取值。
3. 报告首页必须打印一行：`校准状态：frozen（ρ 0/600 局，π₀ 0/100 周期，σ_ξ 0/3 patch）`，实时填数。
4. 解锁是**单参数独立**的：ρ 达标即可按真实 ρ 重算 `n_min`（留 DEC），不必等 π₀/σ_ξ。但 `calibration.status` 转 `calibrated` 需三项全达。
5. 本季（仅 19.2 一个完整 patch）**必然卡在 σ_ξ**：`sigma_xi_patches = 1 < 3`，故 `status` 本季只能是 `frozen`，`max_level = observe`（发布级=观察；与阵容强度 T3 无关）。这不是流程问题，是数据事实，写入报告不确定项。

---

## 6. 抓取工程约束

### 6.1 合规与限频（硬性）

| 项 | 规则 |
|---|---|
| robots.txt | 每次抓取前 24h 内校验一次，`Disallow` 命中即停该路径，记录到 `sources.yaml.robots_checked_at` |
| ToS | 首次接入必须人工阅读并写结论到 `sources.yaml.terms_note`（允许/禁止/仅限非商业）；结论为"禁止"则该源不接入 |
| 限频 | 单域名 `≤ 0.5 req/s`，并发 `1`；单源日抓取 `≤ 400` 次；抓取窗口避开源站高峰（本地 02:00–06:00 为主批量） |
| UA | 固定可识别 UA，含项目标识与联系方式；不伪造浏览器指纹 |
| 红线 | 不绕验证码、不破登录墙、不使用他人账号 Cookie、不对源站做压力测试 |
| 留存 | 原文 + 响应头 + 抓取时刻全存；不因"数据已入库"删除 raw |

### 6.2 重试与失败处理

```
attempt 1 → 失败(5xx/timeout) → sleep 2s ± jitter
attempt 2 → 失败 → sleep 8s ± jitter
attempt 3 → 失败 → 记 fetch_log(status=failed)，加入 ops/alerts
403/429 → 不重试，退避 3600s，告警 level 2
404 → 不重试，检查 selector/URL 模板版本，告警 level 2
```

`ingest/meta/fetch_log.jsonl` 每行：`{ts, source_id, url, status, bytes, sha256, attempt, duration_ms, selector_version, error}`。

### 6.3 断源告警分级

| 级别 | 触发 | 动作 |
|---|---|---|
| L1 | 单次抓取失败 | 只记日志 |
| L2 | 连续 3 次失败，或该源 24h 无新增数据 | 告警；日更报告标"数据滞后" |
| L3 | 单源 > 48h 无数据，或 robots/ToS 判定为禁止 | **停止基于该源的一切发布**；已有结论标 `stale` |
| L4 | 全部源同时断 > 72h | 冻结发布；只允许发布"数据不可用"说明 |

### 6.4 页面结构变更检测（三层）

| 层 | 检测项 | 阈值 | 动作 |
|---|---|---|---|
| HTTP | content-type、响应大小 | 大小变化 > 50% | 标记 suspect |
| 结构 | 必需字段非空率；字段集合指纹（键名排序后 sha256） | 非空率 < 99%；指纹变化 | **quarantine** |
| 数值 | 当日行数、段位构成 | 行数变化 > ±30%；JS 散度 > 0.15 | 人工复核后再放行 |

quarantine 路径：`ingest/raw/quarantine/YYYY-MM-DD/{reason}/{原文件}`。隔离数据**不写 store**，raw 永久保留供事后重放与解析器修复。

### 6.5 raw 留存与重放（审计基础）

- 命名：`raw/{source_id}/YYYY/MM/DD/{crawl_ts}_{sha256[:8]}.{ext}`，文件名含哈希 → 内容可校验。
- 幂等：同 `sha256` 不重复入库，`fetch_log` 记 `dedup=true`。
- 重放：`python -m ingest.extract --source <id> --date 2026-12-16 --out <replay_dir>`。
- **重放必须等价**：重放产物的 `sha256` 必须等于当日 store 快照 `sha256`；不等则 G7 失败，直到定位到解析器或代码版本差异（`git_commit` 记录在 `run_manifest.json`）。

### 6.6 调度

| 任务 | 频率 | 说明 |
|---|---|---|
| patch 探测 | 每 6h | 抓版本公告页，解析 `patch_id` 与生效日 → 人工确认后写 `patch` 表 |
| 日更抓取 | 每日 1 次（02:00–06:00 窗口） | 全源；失败按 §6.2 重试 |
| 补采 | 每日 1 次（14:00） | 仅补失败任务，不重复全量 |
| 健康检查 | 每小时 | 检查 L1–L4、磁盘、catalog 完整性 |
| 漂移监控 | 每日 | §4.6 三项指标 |

---

## 7. 分阶段路线（P0 → P3）

> 所有阶段以"判据可验证"为结束条件；判据未达即不得进下一阶段。每阶段结束产出 `docs/P{N}-report.md` + 一次性 commit。

### P0 数据可行性（t0 起点，前向累积）

**任务**
1. 选定 2–3 个候选源，人工读 robots/ToS，写结论。
2. 实现 `ingest/crawlers` + `ingest/extract`（先只做"能取到 + 能解析出 §3.3 字段"）。
3. 建 `patch` 表、`t0` 记录、`catalog.db`。
4. 输出**字段矩阵**：每个源提供哪些字段（是否有 games 分母、是否有段位/区域切片、历史深度、更新频率）。

**完成判据（全部满足）**
| # | 判据 | 验证方式 |
|---|---|---|
| P0-1 | 连续 **7 天**抓取成功率 ≥ **95%**，零人工干预 | `fetch_log.jsonl` 统计 |
| P0-2 | 至少 **1 个源**提供 `(patch, comp, tier)` 粒度的 `games`（分母存在） | 字段矩阵中有实测样本 |
| P0-3 | 字段契约校验通过率 **100%**，§3.5 六项校验全过 | `store/catalog.db` 校验记录 |
| P0-4 | raw 重放产物哈希与 store 快照一致 | `audit/verify/replay_check.py` |
| P0-5 | 已观测 patch 的生效日全部人工确认，无 `unknown` | `patch` 表查询 |
| P0-6 | 出 `docs/P0-report.md`：字段矩阵 + 缺失项 + 合规结论 + 估算可达样本量/天 | 文档评审 |

**失败处置**：若 7 天后无任何源提供分母或段位切片 → P0 判定**不通过**，主线降级为"仅经验攻略，不做数据级结论"，并明确写入报告。不允许用"估算分母"绕过。

### P1 评估引擎

**任务**
1. 实现 `eval/lib/{stats,metrics,stratify,asof}.py` + 单测。
2. 合成数据校准：已知 p 的伯努利数据上验证 Wilson 覆盖率；已知分布上验证聚类 bootstrap 覆盖率。
3. 对已累积的第一个完整 patch 跑全量 `comp_stats` + 排名表。

**完成判据**
| # | 判据 | 验证方式 |
|---|---|---|
| P1-1 | Wilson 与聚类 bootstrap 的 95% CI 覆盖率 ≥ **93%**（1000 次模拟，名义 95%） | 单测报告 |
| P1-2 | 同一 run 重跑两次，`metrics.parquet` 哈希一致 | 自动对比 |
| P1-3 | 合成数据注入已知效应（`Δavg = −0.16`），在 `n = 5,600` 下检出率 ≥ **80%**（检验统计量：聚类 bootstrap 95% CI 上界 `< 0`，`q_i ≤ q_gate`） | 仿真脚本 |
| P1-4 | 对真实数据产出 1 份完整 patch 排名表，主指标 `avg_placement` 无 NaN | `eval/runs/*/report_fragment.json` |
| P1-5 | 报告全部指标可追溯到 `source_id + raw sha256` | 抽查 5 个单元 |
| P1-6 | `q_current` / `q_gate` 计算表（d=0…L_v）与 §4.5 校验值逐行一致，误差 `≤ 1e-9` | 单测 |

> **P1-3 的口径说明（v1.2）**：`Δavg = −0.10` 是**材料性下限**（G4 的发布门槛），**不是可稳定检出的效应**。任何阈值在边界点上按构造都只有约 **50%** 的上限检出力（95% CI 恰好排除 0 时，`z≈1.96`，功效≈0.5）；叠加 `q_gate = 0.05` 的多重检验收紧与聚类自助法的保守性，边界处实测 **38.5%** 属**结构性结果**，不是引擎缺陷，也不允许据此下调 `n_min` 或放宽 G4。
>
> 换算依据（ρ=0.25、`n=5,600`、设计效应 2.75 → 有效样本 2,036，`SE(Δavg) ≈ 0.0508`）：`Δavg = −0.16` 时 `z ≈ 3.15`，理论功效 ≈ 88%，扣除实现损耗后 ≥80% 可期。因此验收目标锁定 `−0.16`，与 `−0.10` 之间是**已知的低功率区间**：落在 `−0.10 ~ −0.16` 的结论必须标 `low_power`，只能作 exploratory／待累积，不得因"CI 刚好排除 0"就升到可用级。

### P2 预注册研究

**任务**
1. `registry.sqlite` 三表（`prereg` / `tests` / `decisions`）落地。
2. 登记 **≥10** 条 PR 卡，其中 **≥5** 条必须在看到对应数据前登记。
3. 走完"登记 → 评估 → 审计"闭环。

**PR 卡最小字段**：`prereg_id, created_at, author, hypothesis(一句话), comp_key, patch_scope, tier_scope, metric_primary(avg_placement|top4_rate 二选一), direction, n_required, stopping_rule(fixed|OBF), family_m, analysis_plan_hash, data_first_seen_at, status, outcome, closed_at`。

**完成判据**
| # | 判据 | 验证方式 |
|---|---|---|
| P2-1 | ≥3 条 PR 走完闭环，每个都有 run_id + audit_id | registry 查询 |
| P2-2 | **≥1 条 PR 被闸门否决**（证明闸门会拦） | registry `status=closed_fail` |
| P2-3 | 报告披露 `N_total` 与 BH-FDR 调整结果，且可复算 | 审计复算 |
| P2-4 | 未登记检验数 = 0 | `audit/verify` 扫描 |
| P2-5 | 至少 1 份 `AUD-*` 审计报告通过 G7 全项 | 审计报告 |

### P3 日更与发布

**任务**
1. `ops/cron` 日更 + 断源告警 + 结构变更 quarantine + patch 切换自动过期。
2. 发布流水线：eval → 闸门 → audit → `publish/releases/{release_id}/`。
3. 哈希链：每次发布在 `audit/integrity/chain.jsonl` 追加 `{release_id, prev_hash, manifest_hash}`。

**完成判据**
| # | 判据 | 验证方式 |
|---|---|---|
| P3-1 | 连续 **14 天**自动日更，无人工介入 | cron 日志 |
| P3-2 | 演练 1 次 patch 切换：旧结论在 24h 内自动标 `expired` | 演练记录 |
| P3-3 | 演练 1 次断源（改 selector / 断网）：L2 告警在 1h 内触发并定位到具体 source | 告警日志 |
| P3-4 | 发布 2 份报告，`manifest.json` 哈希可独立校验，链首尾闭合 | `audit/verify/chain_check.py` |
| P3-5 | 每份报告含：版本钉死块、来源清单、`N_total`、检验数、不确定项 | 模板检查脚本 |

### 7.4 阶段闸门之外的固定动作

- 每次 patch 变更：`panels/` 归档旧 patch 结论 → 新 patch 从零累计 → 旧结论标 `expired`（不删，便于对照）。
- 每周一次：核对 `catalog.db` 与磁盘文件一致性，清理未引用 staging。
- 每月一次：复核 `gates.yaml` 阈值是否需要校准（改则留 DEC）。

---

## 8. manifest 与登记表结构（可直接落地）

### 8.1 `publish/releases/{release_id}/manifest.json`

```json
{
  "report_id": "TFT-RPT-2026-12-16-01",
  "release_id": "2026-12-16-v1",
  "harness_version": "1.2.0",
  "git_commit": "<sha>",
  "patch_id": "<major>.<minor>",
  "season_id": "<season>",
  "patch_effective_at": "YYYY-MM-DD",
  "data_as_of": "YYYY-MM-DD",
  "generated_at": "YYYY-MM-DDTHH:MM:SS+08:00",
  "calibration": {
    "status": "frozen",
    "rho": {"matches": 0, "required": 600, "value": null},
    "pi0": {"cycles": 0, "required": 100, "value": 1.0},
    "sigma_xi": {"patches": 1, "required": 3, "value": null},
    "blocking": ["rho", "pi0", "sigma_xi"]
  },
  "prereg": ["PR-0001", "PR-0007"],
  "registry": {"n_total": 0, "tests_in_report": 0,
               "primary_metric": "avg_placement",
               "d": 0, "L_v": 20, "r": 9,
               "q_current": 0.100, "q_gate": 0.05, "rejected": 0},
  "inputs": [
    {"path": "store/snapshots/dt=YYYY-MM-DD/<source>.parquet",
     "sha256": "<hex>", "rows": 0, "window": ["YYYY-MM-DD", "YYYY-MM-DD"]}
  ],
  "config": [
    {"path": "config/gates.yaml", "sha256": "<hex>"},
    {"path": "config/comps.yaml", "sha256": "<hex>"}
  ],
  "gate_results": [
    {"comp_id": "A1", "G2": true, "G3": true, "G4": false, "G5": null,
     "G6": true, "G7": true, "G8": true, "level": "observe"}
  ],
  "audit_id": "AUD-YYYY-MM-DD-NN",
  "outputs": [{"path": "report.html", "sha256": "<hex>"}],
  "sources": [
    {"url": "<url>", "accessed_at": "YYYY-MM-DDTHH:MM:SS+08:00",
     "terms_note": "<允许/禁止/仅非商业>", "robots_checked_at": "YYYY-MM-DD"}
  ],
  "uncertainties": ["<缺分母/单源覆盖/跨区差异/…>"],
  "prev_manifest_hash": "<hex or null>"
}
```

### 8.2 `registry.sqlite`

```sql
CREATE TABLE prereg (
  prereg_id      TEXT PRIMARY KEY,
  created_at     TEXT NOT NULL,
  author         TEXT NOT NULL,
  hypothesis     TEXT NOT NULL,
  comp_key       TEXT NOT NULL,
  patch_scope    TEXT NOT NULL,
  tier_scope     TEXT NOT NULL,
  metric_primary TEXT NOT NULL DEFAULT 'avg_placement'
                 CHECK (metric_primary = 'avg_placement'),   -- v1.1 起固定
  direction      TEXT NOT NULL CHECK (direction IN ('better','worse')),
  n_required     INTEGER NOT NULL DEFAULT 5600,
  stopping_rule  TEXT NOT NULL CHECK (stopping_rule IN ('fixed','obf')),
  family_m       INTEGER NOT NULL,
  loss_budget_lv INTEGER NOT NULL DEFAULT 20,          -- L_v（§4.5）
  analysis_plan_hash TEXT NOT NULL,
  data_first_seen_at TEXT,                -- 为空 = 尚未看数（G1 通过前提）
  status         TEXT NOT NULL CHECK (status IN
                 ('registered','running','closed_pass','closed_fail',
                  'closed_inconclusive','withdrawn')),
  outcome        TEXT,
  closed_at      TEXT
);

CREATE TABLE tests (
  test_id     TEXT PRIMARY KEY,
  prereg_id   TEXT NOT NULL REFERENCES prereg(prereg_id),
  run_id      TEXT NOT NULL,
  comp_key    TEXT NOT NULL,
  patch_id    TEXT NOT NULL,
  tier_bucket TEXT NOT NULL,
  metric      TEXT NOT NULL DEFAULT 'avg_placement',
  estimate    REAL, ci_low REAL, ci_high REAL,
  p_value     REAL, method TEXT,
  family_id   TEXT, m_family INTEGER, q_value REAL,
  d_at_test   INTEGER,      -- 检验时的已通过发现数 d
  loss_budget_lv INTEGER,   -- 检验时的 L_v
  q_current   REAL,         -- (1 − d/L_v)/(r+1−d/L_v)
  q_gate      REAL,         -- min(0.05, q_current)
  decision    TEXT CHECK (decision IN ('pass','fail','inconclusive'))
);

CREATE TABLE decisions (
  dec_id     TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  subject    TEXT NOT NULL,     -- 如 'gates.G2.n_min_publish'
  old_value  TEXT, new_value TEXT,
  reason     TEXT NOT NULL,
  evidence_run_id TEXT
);
```

`N_total = SELECT count(*) FROM tests;` —— 报告必须打印。

---

## 9. 不确定项与已知局限（随报告一起发布）

1. **不存在 t0 前历史**。所有"历史胜率"不可得；所以本 harness 的第一批结论必然只有 1 个 patch，按 §5.3 发布级最多到可用级，不能称推荐级。
2. **样本代表性由源站决定**。段位/区域构成、是否含挂机/重开局、是否去重，均以源站自述为准，我们只能标注不能校正。
3. **阵容定义是人工的**。`comp_key` 由 `comps.yaml` 定义，别人定义的"同一套"可能不同；未映射率与定义分歧是系统性误差来源。
4. **名次 ≠ 强度**。名次受环境（同局对手）影响，pool baseline 只做加权对照，不做因果推断。
5. **阈值未校准**。§4–§5 全部为设计默认值；P0/P1 之后必须用实测分布校准并留 DEC。
6. **热修可能未被及时捕获**。patch 探测频率 6h，若热修公告延迟发布，跨热修样本会被短暂混同，报告须标注"热修捕获时间"。
7. **校准冻结期覆盖整个本季**。σ_ξ 需 ≥3 个完整 patch，而 19.2 是当前唯一完整 patch（19.3 在明年），故 `calibration.status` 全季为 `frozen`，`max_level = observe`（发布级=观察）；`ρ` 未达 600 局前 `n_min` 沿用保守值 5,600。
8. **5,600/单元 是硬门槛**。多数 `(patch, tier, comp)` 单元在单 patch 内达不到，本季能发布的数据级结论预计极少；这是设计选择（宁可少发也不发不可复现的），不是数据失败。

---

## 10. 变更记录

### 10.1 版本表

| 版本 | 日期 | 变更摘要 | 影响条款 | 作者 |
|---|---|---|---|---|
| v1 | 2026-12-16 | 首版；按"无 API / 无回填 / 前向累积"约束成稿 | — | 架构师 |
| **v1.1** | 2026-12-16 | 主指标改平均名次；FDR 改 q=0.05 + 损失比公式；单 patch 门槛提到 5,600；新增校准冻结（ρ / π₀ / σ_ξ） | §0.3、§4.1、§4.2、§4.4、§4.5、§4.6、§5.1、§5.2、§5.4、§7-P1、§8、§9 | 架构师 |
| **v1.2** | 2026-12-16 | P1 检出力验收目标由 `−0.10` 改为 `−0.16`；补功率口径说明（边界≈50% 上限、实测 38.5% 属结构性结果） | §7-P1（仅 P1-3 + 说明） | 架构师 |

### 10.2 v1.1 差异清单（逐条，可直接对照实现）

| # | 位置 | v1.0 | v1.1 | 性质 |
|---|---|---|---|---|
| D1 | §4.1 | 主指标"avg_placement / top4_rate 二选一" | 主指标**固定 `avg_placement`**；`top4_rate` 降为**同号佐证**（方向矛盾即 `metric_conflict` 拒发） | 用户指定 |
| D2 | §4.4 / §5.1-G4 | `Δtop4 ≥ +1.5pp` **或** `Δavg ≤ −0.10`，任一即可 | 只认 `Δavg ≤ −0.10` **且 95% CI 不含 0**；top4 不设门槛，仅同号；低选取率收紧到 `−0.15` | 用户指定（连带 D1） |
| D3 | §4.5 / §5.1-G3 | BH-FDR `q = 0.10` 固定 | `q_current = (1 − d/L_v)/(r + 1 − d/L_v)`，`r = c_FP/c_FN = 9`；`q_gate = min(0.05, q_current)`；`L_v` 默认 20，π₀ 固定 1 | 用户指定 |
| D4 | §4.2 / §5.1-G2 | 单 patch 单元 `n ≥ 1000`；子单元 `≥ 300` | **单 patch 单元 `n ≥ 5,600`**；子单元 `≥ 1,680`（=30%） | 用户指定（附推导） |
| D5 | §5.4 | 无（仅 §0.3 一句"P0 前 uncalibrated"） | **新增校准冻结**：ρ 需 600 局、π₀ 需 100 周期、σ_ξ 需 ≥3 patch；任一未达 `status=frozen` | 用户指定 |
| D6 | §4.6 | G5 稳定性按 `Δtop4` 符号一致 | 按主指标 `Δavg` 符号一致；引入 `σ_ξ` 引用 | 连带 D1 |
| D7 | §5.2 | `version: 1`，`fdr_q: 0.10`，`n_min_publish: 1000` | `version: 1.1`，新增 `calibration.inputs`、`multiple_testing`、`on_uncalibrated`；`n_min_publish: 5600` | 配置落地 |
| D8 | §7-P1 | P1-3 注入 `Δtop4=+2pp @ n=1000` | 注入 `Δavg=−0.10 @ n=5,600`；新增 P1-6（q 公式逐行校验） | 连带 D1/D3/D4 |
| D9 | §8.1 / §8.2 | `fdr_q: 0.10`、`calibration_status`、`metric_primary` 二选一 | manifest 增 `calibration{status,rho,pi0,sigma_xi,blocking}`、`registry{d,L_v,r,q_current,q_gate}`；`tests` 增 `d_at_test/loss_budget_lv/q_current/q_gate`；`prereg` 增 `loss_budget_lv`，`metric_primary` 锁定 `avg_placement` | 连带 |
| D10 | §9 / §0.3 | 阈值未校准（泛述） | 明确"全季 frozen、发布级上限观察、n=5,600 硬门槛"两条事实性局限 | 连带 D4/D5 |

### 10.3 v1.1 口径说明（避免实现歧义）

1. **`q` 的两层含义**：`q_current` 是公式算出的当前值（`d=0` 时为 0.100），`q_gate` 是实际发布阈值（取 `min(0.05, q_current)`）。报告必须同时打印两者与 `d/L_v`，不允许只写"q=0.05"而不给上下文。
2. **0.05 的来源可核**：`r=9` 时 `d/L_v = 0.526 → q_current = 0.050`；`L_v=20` 对应第 11 个发现。若父级认为 `L_v` 默认值应改，只改 `gates.yaml.publish.L_v_max` 并留 DEC，不动公式。
3. **`n=5,600` 不是拍脑袋**：按 §4.2 公式以 `ρ=0.25` 保守上界算出 5,538 后向上取整到百位；ρ 校准完成后必须重算，重算结果低于 5,600 才可下调。
4. **主线不变**：v1.1 只收紧判定，不放开任何一处；`G0/G1/G6/G7/G8/G9`、§3 数据模型、§6 抓取约束、§7 P0/P2/P3 判据均未改动。

### 10.4 v1.2 差异清单

| # | 位置 | v1.1 | v1.2 | 性质 |
|---|---|---|---|---|
| D11 | §7-P1-3 | 注入 `Δavg = −0.10 @ n=5,600`，检出率 ≥80% | 注入 **`Δavg = −0.16 @ n=5,600`**，检出率 ≥80%（统计量为聚类自助 CI 上界 `<0` 且 `q_i ≤ q_gate`） | 用户指定 |
| D12 | §7-P1（表下说明） | 无 | 新增：`−0.10` 是**材料性下限**非可稳定检出效应；边界处按构造只有约 **50%** 上限检出力；叠加 `q_gate=0.05` 与自助法保守性，实测 **38.5%** 属**结构性结果**，不得据此下调 `n_min` 或放宽 G4 | 用户指定 |

**未改动**（v1.2）：P1-1、P1-2、P1-4、P1-5、P1-6 全部保持原样；§4 指标与 §5 闸门（含 `n≥5,600`、`q_gate`、校准冻结）一字未动。

**v1.2 的推论（已写入 §7-P1 说明，实施时按此处理）**

- `−0.10` 与 `−0.16` 之间是**已知低功率区**：落在 `−0.10 ~ −0.16` 的结论标 `low_power`，最高 exploratory，不得因"CI 刚好排除 0"升到可用级。
- P1 验收看 `−0.16`，G4 发布门槛仍看 `−0.10` —— 两者**不是一个数**，不得互相替代，报告需分别披露。
- 若后续 ρ 校准使 `n_min` 重算，P1-3 的注入效应量按 §4.2 公式同比缩放（保持 `z ≈ 3.15`），缩放后值须留 DEC。
