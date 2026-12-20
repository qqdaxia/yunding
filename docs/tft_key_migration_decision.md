# TFT 维表主键迁移评估（game:etype:sid）

日期：2026-12-20｜范围：仅 TFT（19.2）｜性质：只读评估，未改任何表、未写迁移脚本

## 0. 结论

**推荐：只迁新表（= 维持 `dim_v2` 已在的 `game:etype:sid`，并做收口），`store/dim` 三张 TFT 旧表冻结、不原地迁移。**

一处修正：`docs/naming_standard.md` 里 12-18 的裁定说"迁移要同步改 30+ 脚本"，实测不成立——真正读旧键的脚本是 4 个，发布层 HTML 对键格式的引用是 0 次。结论方向不变，但**反对迁移的理由应换成"旧表不是同实体换键，而是旧口径实体集 + 生成源没有 sid"**，而不是"脚本太多"。

## 1. 现状核实（全部为实测）

### 1.1 `dim_v2` 的 TFT 四表：已 100% 达标

| 表 | 行数 | 键唯一 | 键 = `game:etype:sid` |
|---|---|---|---|
| [dim_tft_unit.csv](../store/dim_v2/dim_tft_unit.csv) | 102 | 102 | 102/102 |
| [dim_tft_trait.csv](../store/dim_v2/dim_tft_trait.csv) | 49 | 49 | 49/49 |
| [dim_tft_item.csv](../store/dim_v2/dim_tft_item.csv) | 172 | 172 | 172/172 |
| [dim_tft_augment.csv](../store/dim_v2/dim_tft_augment.csv) | 355 | 355 | 355/355 |

合计 678 行，`*_key == game + ':' + 字母 + ':' + *_id` 全部成立，`*_id` 全部唯一。`fact_tft_item_recipe.csv` 110 行、父键/子键 110/110 可解析回 `dim_tft_item`。

**结论：目标格式对 TFT 新表已经不是"待迁移"，而是既成事实。**

### 1.2 唯一的键格式例外：不达标的是桥接表，不是维表

[dim_tft_unit_xwalk.csv](../store/dim_v2/dim_tft_unit_xwalk.csv) 103 行 / 102 唯一 sid，其中 1 行键为 `tft:u:100573#akalikda`，不符合 `game:etype:sid`。实测该键**在 `dim_tft_unit` 中不存在**——是死引用。

进一步核对 Akali 两个变体，xwalk 与维表**配对相反**：

| 来源 | sid 100573 | sid 100574 |
|---|---|---|
| `dim_tft_unit.csv` | 阿卡丽 / `DA_AkaliKDA19` | 阿卡丽（真实伤害）/ `DA_Akali_TrueDamage19` |
| `dim_tft_unit_xwalk.csv` | `akalitruedamage`（标 exact） | 标 `in_dim=0, dim_v2_only` |

即：xwalk 把"真实伤害"挂到 100573（实际是 K/DA），把 100574 误标为"不在 dim"。按 xwalk 做旧键→sid 桥接，Akali 会接错一半、并落一个不存在的键。

**这说明阻碍合规的不是格式成本，是一处既有的数据缺陷；缺陷位置在 xwalk，且 xwalk 当前有 0 个代码消费者，所以从未被任何检查发现。**

### 1.3 `store/dim` 三张旧表：不是"同实体、旧键"

| 表 | 行数 | 主键形态 | `unit_id` 形态 |
|---|---|---|---|
| [dim_tft_champion.csv](../store/dim/dim_tft_champion.csv) | 94 | slug `tft:u:elise` | `DA_Elise19`（ddragon） |
| [dim_tft_item.csv](../store/dim/dim_tft_item.csv) | 170 | slug `tft:i:kdaemblem` | — |
| [dim_tft_trait.csv](../store/dim/dim_tft_trait.csv) | 45 | slug `tft:t:ionicspark` | — |

与 `dim_v2` 的实体集差异：

- 棋子：旧 94 / 新 102，`unit_id` 交集 0；新表多 8 个非商店实体（邦戈鼓、砂槌、排箫、雨棍、钢鼓、尤克里里、炼狱偶像、克隆体）。
- 装备：旧 170 / 新 172，按名可对 169。
- 羁绊：旧 45 / 新 49，按名只能对 25——旧表有 20 条存英文名（`Beach Pop`、`Slayer`、`8-Bit`、`Mariachi`…），新表存中文（`海之歌`、`超级巨星`、`8比特音乐`、`马里亚奇`…）。

**即：旧表是早期 wiki 口径的产物，与新表不是"一实体两键"，而是"两套实体集 + 两套命名体系"。原地改主键会把实体集差异伪装成主键变化。**

### 1.4 真正在用键的地方（这才是成本面）

TFT 目前有**三套并行标识**，互不统一：

| 标识 | 载体 | 消费者 |
|---|---|---|
| ddragon api_name（`DA_Ezreal19`） | `eval/metrics.json`（155 羁绊/94 棋子）、`store/official/*`（六榜） | eval、report、lineups_page、item_scores、official |
| slug（`tft:u:ezreal`） | `store/dim` 三表 | `src/dim_tft.py`（写）、`src/report.py`（读，仅羁绊/装备中文名映射） |
| sid（`100572`） | `dim_v2` 四表 + 配方表 | `src/name_resolve.py`、`src/alias_check.py` |

代码消费者实测：

- 读 `store/dim` TFT：`src/report.py`、`src/lineups_page.py`、`src/item_scores.py`（后两者只读 `unit_id`，与主键无关）；写：`src/dim_tft.py`。
- 读 `dim_v2` TFT：`src/name_resolve.py`、`src/alias_check.py`。
- 读 xwalk：**0 个**。
- `reports/*.html` 17 个发布页，`tft:[uti]:` 出现 **0 次**——发布层只落显示名，不落键。

**关键判断：TFT 的跨层连接实际靠"名称归一化字符串"完成（`report.py` 的 `_norm`：`DA_KDA19:5` → `kda`），不靠任何一套主键。所以迁移维表主键不会让分析链路更安全。**

## 2. 迁移收益

若把 `store/dim` 三表主键改成 sid：

1. dim 层单一键空间，跨表 join 不必再避名称。
2. 可删除 xwalk 对棋子的桥接职责（但 xwalk 消费者为 0，删除不减少任何代码）。
3. 与 JJC 当前层（`store/dim` 也在用自增 id）口径接近，便于后续统一规则写法。

收益全部落在**维表层内部**，不触达分析层（ddragon）与发布层（显示名）。按现有链路计，收益约为"文档一致性"级别，**没有一处现存缺陷会因此消失**——包括 Akali 那处，修 xwalk 两行就够，与迁移无关。

## 3. 迁移成本

拆成三档，成本差异极大：

**A. 只改旧表主键值（不动生成源）**
- 309 行换键：可自动桥接 units 94/94（xwalk 已有 `legacy_key`，但需先修 1.2 的 Akali）、items 169/170、traits 25/45；**人工 21 行**（20 条英文羁绊名对中文名 + `安可应援`）。
- 改 4 个脚本（主要风险在 `report.py` 的 `_norm` 映射：键换成纯数字后 `_norm('10513')` 得空串，主报告羁绊/装备中文名会退化为原始串）。
- 重跑 `run_all.sh` 全链路并逐页比对 17 个 HTML。
- 代价：旧表主键指向的实体与旧表内容仍不一致（旧表的 45 条羁绊里有 20 条在新库没有同名实体，改完键会出现"键对、名不对"）。

**B. 连生成源一起改（让旧表真正变成 v2 的视图）**
- `src/dim_tft.py` 现从 `store/wiki/ddragon_tft.json`（纯 slug，无 sid）+ lua 羁绊 + wiki 数值生成，源头没有 sid。
- 要拿 sid 只能接 chess.js / race.js / equip.js（`dim_v2` 的源），或反查 xwalk。前者等于重写旧表口径，后者等于让派生表依赖桥接表——把 xwalk 变成生成链的强依赖，而 xwalk 现在恰恰是最不可靠的一环（1.2）。
- 代价：这不是键迁移，是一次维表重建，回归面覆盖旧表全部字段。

**C. 全库统一到 sid（含分析层/官方榜）**
- 需要把 `eval/metrics.json`、`store/official/*` 六张榜的 `unit_id`（ddragon）一起换成 sid，涉及抓取解析、指标聚合、发布四层。
- 代价最高，且与本次问题（维表主键）不是同一件事。

## 4. 风险

1. **实体集差异被掩盖**：旧表 45/170/94 与 v2 的 49/172/102 不同，改键后两类行混在同一键空间，后续审计无法区分"旧口径残留"和"新口径数据"。
2. **生成链依赖环**：方案 B 下 `dim_tft.py → xwalk → dim_v2`，而 xwalk 目前无校验、有已知错配，环上最弱的一环会被放大。
3. **隐性显示回归**：`report.py` 的中文名映射靠 `_norm` 字符串，改键后的退化不抛错，只出现"显示英文/原串"，自动化检查抓不到，只能靠人眼比对 17 页。
4. **sid 非严格 1:1**：Akali 已出现两个变体抢同一个 sid 的情况；一旦有第二个，就要引入 variant 机制，此时"统一主键"的承诺本身要打折。
5. **回滚靠 git**：本次迁移若做，唯一可靠回滚是文件级 revert + 重跑，`metrics.json` 与 HTML 需要重建，回滚窗口内发布物不可信。

## 5. 是否需要双写

**不需要，明确反对。**

理由：双写的目的是"新旧消费者并存期间保持两套键同步"。当前实测：按旧键消费的下游 0 个（xwalk 0 消费者，发布层 0 键引用），按新键消费的只有 2 个脚本。既然没有并存压力，双写只会新增 309 行的同步义务和"两套真相"风险，收益为负。

若将来确需并存（例如外部对接方要按 slug 取数），限定为**只读双写**：`dim_v2` 为唯一写入源，旧键以视图方式按 xwalk 实时派生，不落第二份存储、不允许反向写回。

## 6. 回滚方案（针对"只迁新表"这一推荐本身）

推荐方案不改表，回滚面为零，仅需在需要时 revert 三处只读修正（见 §7）。若后续真做 §3-A：回滚顺序为
1. `git revert` 表与脚本提交（`store/dim/*3 表` + `src/report.py` + `src/dim_tft.py`）；
2. 重跑 `run_all.sh` 重建 `eval/metrics.json` 与 17 页；
3. 校验 `manifest.json` 哈希一致、`release_check` 返回 `RELEASE_OK`。
因发布层不含键，回滚无外部残留。

## 7. 推荐与执行口径

**推荐：只迁新表。** 具体为四条互不耦合的小步，均不触碰主键值：

| # | 动作 | 范围 | 验证 |
|---|---|---|---|
| A1 | 修 xwalk Akali 三行：100573→`akalikda`、100574→`akalitruedamage`、删除 `#` 复合键、`in_dim` 改 1 | 3 行 | 103 行→102 行；sid 唯一；`entity_key` 全部 ∈ `dim_tft_unit` |
| A2 | 给 xwalk 加一致性检查：`entity_key ∈ dim`、sid 唯一、`legacy_key` 双向可解析 | 新增只读检查 | 对 1.2 的错配必须报 fail |
| A3 | 把键格式检查从 alias 5 行扩到 dim 678 行（现 `alias_check` C1 只覆盖 `dim_alias.csv`） | 只读 | 678/678 通过；Akali 复合键在 A1 前应报 fail |
| A4 | 登记 `name_resolve.py` 的 `('tft','lineup')` 指向 `dim_v2/fact_tft_lineup.csv`，该文件不存在（TFT 阵容解析恒为空索引） | 1 行文档/一处登记 | 现状记录，不在本次修 |

`store/dim` 三表处置：**冻结**——保留供 `report.py`/`lineups_page.py`/`item_scores.py` 现有用途，不再扩、不再改口径、不再新增字段。不迁移、不双写。

### 重新评估的触发条件（任一命中才重开 DEC）

- **T1**：出现按 slug（`tft:u:xxx`）取数的外部或下游消费者（当前 0）。
- **T2**：旧表三个消费者迁移到 `dim_v2` 后降为 0 —— 此时正确处理是**退役**旧表，而不是迁移它。
- **T3**：`dim_v2` 出现第 2 个 sid 冲突 —— 说明缺的是 variant 键机制，先解决 1:N 再谈统一。
- **T4**：产品出现"按 sid 跨 TFT/JJC 联表"的明确需求。
- **T5**：`dim_tft.py` 的生成源拿到 sid（直连 chess/race/equip js）——迁移成本降到 §3-A 以下，可重新评估。

## 8. 证据索引

- 键格式与唯一性：`store/dim_v2/dim_tft_{unit,trait,item,augment}.csv`（678 行全查）
- 歧义：`store/dim_v2/dim_tft_unit_xwalk.csv`（103 行，`100573` 重复，`tft:u:100573#akalikda` 在 dim 中不存在）
- 旧表口径：`store/dim/dim_tft_{champion,item,trait}.csv`（94/170/45）
- 三套标识并存：`eval/metrics.json`（ddragon 键）、`src/report.py:18-44`（`_norm` 名称归一）、`src/name_resolve.py:20-45`（sid 索引）
- 旧键消费者：`src/dim_tft.py:44,66,70`、`src/report.py:28,32`
- 发布层不落键：`reports/*.html`（17 个，`tft:[uti]:` 命中 0）
- 既有裁定：`docs/naming_standard.md` §TFT 主键迁移（commit `71d5fa9`）
