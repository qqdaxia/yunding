# 命名规范核实（2026-12-18）

结论：别名与解析层已闭合，JJC 推荐层 v1.1 数值链不受影响，**不升 v1.2**。
遗留 2 项具名缺口：dim_v2 无构建脚本（D34）、6 个 JJC 特殊单位无 cid（D35）。

## 1. 维表名称重复率
- TFT 当前层 dim_v2：unit 102 / trait 49 / item 172，名称重复 0。
- JJC 当前层 store/dim（19.19.3）：94 可购 / 49 羁绊 / 172 装备 / 44 阵容，名称重复 0。
- JJC 旧层 dim_v2（19.19.2）：487 行 = 104 canonical + 383 variant，重复名 97 个、
  最多 24 个（伊莉丝 12），variant 名 100% 有 primary 对应。该层已过期，仅强化白名单沿用。
- **版本更正（12-18）**：此前把 487/104 当当前层有误；当前 JJC 一律以 store/dim 19.19.3 为准（D36）。

## 2. cid / 棋子映射缺口
- 19.19.3 cid 表 115 行，可购棋子 94 行全部命中；cid 独有 21 行为非可购形态，无孤儿。
- 官方 cid 口径 = `chess.js` 的 `tftHeroId mod 10000`；6 个特殊单位
  （架子鼓/手风琴/班卓琴/小号/峡谷先锋/科加斯）在公开官方层无独立实体，
  两个版本的 cid 表都没有记录（cost 1–5、无 race/job），958 条成员行引用 0 次。
- 旧层 canonical 104 = 当前 94 + 4 召唤 + 6 特殊；公开 19.19.3 canonical 96
  只纳入其中 2 个，差 8 个是版本层差异（D36），不是数据缺陷。
- 6 个单位不分配 cid、不猜 is_shop → D35。
- **D35 取证（2027-01-01，只读不改数）**：`src/check_d35_absence.py` 对 19.19.3 七源
  （chess/race/job/trait/equip/hex/lineup，sha256 7/7 与登记一致）逐个做「字典键 + 字符串值」精确匹配，
  6 个 id（18568–18573）与 6 个中文名命中均为 0；`dim_jjc_champion_cid.csv` 115 行 0 命中；
  958 条阵容成员行引用 0 次。证据见 `docs/d35_absence_evidence.md` +
  `state/d35_absence_evidence.json`。
  另记：`dim_jjc_unit.csv` 的 `match_n/match_total` 在 487/487 行恒为 `104/104`，
  是全局分母复制，不能读成该单位出场次数。
- **D59 裁定（方案 B「标注 + 排除」版，2027-01-01）**：这 6 行**保留行、保留现值**
  （`is_shop=1`、`cost=1–5`、`unit_class=shop` 不动，不删行），但降级为
  **「非官方、不可用于任何在售/商店口径」**。代码侧唯一来源 `src/shop_scope.py`
  给出显式排除清单（id / unit_key / 名称三种写法），任何按 `is_shop`、费用或可购集合
  派生的统计必须先过该表；`build_jjc_dim.py` 与 `jjc_source_check.py` 已接闸门，
  口径为 `primary & is_shop=1` 100 行 − 6 = **94 可购**，与 `store/dim/dim_jjc_champion.csv` 一致。
  回归：`tests/test_d59_shop_scope.py`。

## 3. 跨线 P1 异名
- 阿卡丽 / 阿卡莉、塔莉垭 / 塔莉娅 属跨游戏差异，不合并；主键带 game 即可。
- 外部引用面：阿卡丽 **51 处 / 39 行 / 17 文件**、阿卡莉 0 处（口径见 §7，D60 裁定）；
  塔莉垭 4 处、塔莉娅 7 处，均为各游戏自身写法。
  **旧写法「60 处」无来源，已废弃、不再使用。**
- 线内同名不同实体：TFT 阿卡丽 K/DA 与真实伤害客户端同名，显示层改为
  `阿卡丽（真实伤害）`（`src/dim_tft.py` NAME_DISAMBIG），数值列零改动；
  item_scores 页面两行现在可区分（K/DA 物理、真实伤害魔法）。

## 4. 装备别名
- TFT 3 条 active：Ionic Spark→离子火花、Item Remover→装备拆卸器、Reforger→装备重铸器，
  均命中实体、与 canonical 名不撞。
- JJC Ionic Spark 仍为 candidate（无 api_name、单源），不参与解析，不跨库合并。

## 5. 强化别名隔离
- TFT 355 条 352 名，JJC 364 条 351 名；同名 13 个（TFT 2、JJC 11），涉及 29 个实体。
- `store/dim_v2/name_1n_whitelist.csv` 逐名登记 allowed_sids；与库内重复名双向一致，
  新增未登记即失败；强化名不得作连接键。
- **19.19.3 强化改名（2027-01-01）**：`raw/jjc_19193/hex_19193.js` 364 条与维表 364 条
  **364/364 同 id**，名称差异仅 1 条：`30822` 维表 `潘朵拉的盒子` ↔ 19.19.3 源 `超级变形重组器`。
  按「别名只增不改」把 19.19.3 写法登记为 active 显示别名（`dim_alias.csv`），
  主键 `jjc:a:30822` 与数值列零改动；因此 C10 不再把「强化表仍是 19.19.2」当缺表告警
  （判定改为源文件存在 + sha256，见 §6）。

## 6. 外部引用面
- 校验器 `src/alias_check.py` C1–C10 + 8 个解析用例全过，已接入 `run_all.sh`。
  C10 的 JJC 强化判定不再硬编码「19.19.3 未出强化表」，改为
  「`raw/jjc_19193/hex_19193.js` 存在 + sha256 与 `state/jjc_19193_sources.json` 登记一致」，
  缺失/哈希不符 fail-closed；三态回归 `tests/test_c10_augment_source.py`。
- 跨游戏同名只报告不判失败：棋子 92、羁绊 49、装备 139。

## 7. 引用计数口径（D60 裁定，canonical）

**唯一口径：`csv_only` =「git 跟踪的 `*.csv` 文件」，指标 = 出现次数 / 命中行数 / 命中文件数。**
实测：阿卡丽 **51 处 / 39 行 / 17 文件**，阿卡莉 **0 处 / 0 行 / 0 文件**。
历史写法「阿卡丽 60 处」**无来源、已废弃，不得再引用**（在任何已定义口径下都复现不出 60）。

- 复算（任何人可重跑）：`python3 src/count_name_citations.py 阿卡丽 阿卡莉`
  → 打印 `CANONICAL git 跟踪的 *.csv 文件 = csv_only | ...`，并写入 `state/citation_count.json`
  的 `canonical` 块；脚本常量 `CANONICAL_SCOPE` / `CANONICAL_DEFINITION` 是口径定义处，
  改口径必须同步改本节与 D60 登记。
- 口径边界：只取 `git ls-files` 里 `*.csv` 的已跟踪文件，因此**不含** `state/`、`logs/`
  生成物，也不含任何 `.md`/`.py`/`.html`；文档增补不会改变 canonical 值。
- 回归：`tests/test_d60_citation_canonical.py`（临时 git 仓复算 + 文档口径一致性 + live 实测值）。

以下为登记时点（2027-01-01）各口径对照，**只作参考，不是计数口径**。
`docs/` 及其合集口径包含本段自身，改动文档后会漂移；canonical 只取 `*.csv`，不随文档变化，
以 `python3 src/count_name_citations.py` 的 `CANONICAL` 行与 `state/citation_count.json` 为准。

| 口径（git ls-files） | 阿卡丽 出现/行/文件 | 阿卡莉 出现/行/文件 |
|---|---|---|
| 全部跟踪文件 | 154 / 108 / 45 | 15 / 14 / 3 |
| 排除 `raw/` | 132 / 104 / 41 | 15 / 14 / 3 |
| 仅 `*.html` | 34 / 24 / 10 | 0 / 0 / 0 |
| `reports/` | 28 / 19 / 9 | 0 / 0 / 0 |
| `reports/` + `store/rules/deliverables/` | 41 / 31 / 13 | 0 / 0 / 0 |
| `docs/` | 18 / 16 / 5 | 5 / 5 / 1 |
| `store/` | 68 / 55 / 23 | 0 / 0 / 0 |
| `store/dim/` + `store/dim_v2/` | 40 / 30 / 11 | 0 / 0 / 0 |
| **仅 `*.csv`（canonical）** | **51 / 39 / 17** | **0 / 0 / 0** |
| `docs/`+`src/`+`tests/`+`reports/` | 58 / 47 / 17 | 15 / 14 / 3 |

- 读表注意：`docs/` 与含 `docs/` 的口径把**本段自身**也算进去，数字会随文档增长而上升，不可作口径。
- 历史锚点：`git grep -o '阿卡丽' <rev> -- <scope> | wc -l` 在 `82b5fa0` / `83babc7` / `728aeae`
  三个提交上为 全部 94、排除 raw 94、`reports/` 18、`store/` 64、`docs/` 10、`*.csv` 47、`*.html` 26；
  当时的 CSV 口径是 47，同样没有 60。60 与 51 的差额 9 已随「60 无来源」一并作废，不再追因。
