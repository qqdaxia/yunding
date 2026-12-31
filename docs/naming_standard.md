# 命名规范落表（2026-12-18）

## 主键
- 实体主键 `game:etype:sid`，etype 取 unit/trait/item/augment/lineup，字母 u/t/i/a/l。
- patch 带前缀：`tft:19.2` / `jjc:19.19.2`；跨库无共享视图。

## 别名
- `store/dim_v2/dim_alias.csv` 只增不改：`status=active` 参与解析，`candidate` 永不解析。
- 归一函数：NFKC + 去全部空白 + casefold；`alias_norm` 必须等于该函数结果。
- 同 (game,etype) 下 active 别名归一值唯一；不得与同表其他实体 canonical 名撞名。
- 别名只影响显示与输入，不覆盖维表 `name`；数值表零改动。
- 已登记显示别名（2027-01-01，只增不改，主键与数值列零改动）：
  - JJC 强化 `jjc:a:30822`：19.19.3 `raw/jjc_19193/hex_19193.js` 名为 `超级变形重组器`，
    维表（19.19.2）canonical 仍是 `潘朵拉的盒子`；19.19.3 写法按 active 别名登记，两种写法都解析到
    同一 `jjc:a:30822`，显示名仍取维表 canonical。
  - 全半角：跨线唯一 1 组 `阿卡丽（真实伤害）`（TFT 100574，全角）↔ `阿卡丽(真实伤害)`
    （JJC 15551，半角）。归一函数（NFKC + 去空白 + casefold）已把两种写法折成同一比较值，
    因此不新增别名行、不动主键；解析结果仍各自落在 `tft:u:100574` / `jjc:u:15551`，不跨线合并。
    该口径由 `tests/test_naming.py` C2/C6 锁死。

## 1:N
- augment 同名多 id 合法，但必须在 `store/dim_v2/name_1n_whitelist.csv` 登记；
  登记与库内重复名双向一致，新增同名未登记即失败。
- augment 名称不得作连接键，连接一律用 `augment_id`。
- JJC 当前层用 `store/dim`（19.19.3：94 可购/49 羁绊/172 装备/44 阵容），名称唯一；
  旧 `dim_v2` JJC 半边是 19.19.2（487 行/104 canonical/364 强化），已过期，
  仅强化 1:N 白名单沿用并标注，不得用于当前版本解析。

## 在售/商店口径（D59 裁定，2027-01-01）
- 6 个特殊单位 `jjc:u:18568`–`jjc:u:18573`（架子鼓/手风琴/班卓琴/小号/峡谷先锋/科加斯）
  在 19.19.3 官方七源 id/名 0 命中（证据 `state/d35_absence_evidence.json`），
  `is_shop` 又是维表内部字段、非官方字段。
- 处理（方案 B 的「标注 + 排除」版）：**保留行、保留现值**（`is_shop=1`、`cost=1–5` 一行不改，
  不删行），但降级为**「非官方、不可用于任何在售/商店口径」**。
- 代码唯一来源 `src/shop_scope.py`：`EXCLUDED_UNIT_IDS` / `EXCLUDED_UNIT_KEYS` /
  `EXCLUDED_UNIT_NAMES` 三套写法等价，`is_excluded()` / `shop_rows()` / `scoped_count()` /
  `violations()` 供统计与闸门使用。**任何按 `is_shop`、费用或可购集合派生的统计，
  必须先过该表**，不得在别处直接 `WHERE is_shop=1`。
- 口径结果：`primary & is_shop=1` 100 行 − 6 = **94 可购**，与 `store/dim/dim_jjc_champion.csv`
  94 行一致；`is_shop=1` 467 行 → 在售口径 461 行。
- 已在链路上的闸门：`src/build_jjc_dim.py`（94 可购构建零命中）、`src/jjc_source_check.py`
  （94 = 100 − 6 校验）、`src/check_d35_absence.py`（候选集与排除清单逐 id 相等）；
  回归 `tests/test_d59_shop_scope.py`。

## 引用计数口径（D60 裁定）
- 唯一口径 =「git 跟踪的 `*.csv` 文件」，阿卡丽 51 处 / 39 行 / 17 文件；
  历史「60 处」无来源、不再使用。定义、对照表与复算命令见 `docs/naming_checks.md` §7，
  脚本 `src/count_name_citations.py` 输出 `canonical` 块。

## 校验
- `python3 src/alias_check.py --selftest`：C1–C10 十项只读检查 + 8 个解析用例；
  C10 按游戏核 patch：TFT 必须 tft:19.2，JJC 必须 jjc:19.19.3。
  JJC 强化是唯一例外：维表仍为 `jjc:19.19.2`（别名只增不改，1:N 白名单沿用），
  判定改为「19.19.3 源 `raw/jjc_19193/hex_19193.js` 存在 + sha256 与
  `state/jjc_19193_sources.json` 登记一致」；文件缺失或哈希不符 → C10 fail-closed。
  三态回归见 `tests/test_c10_augment_source.py`。
  输出 `state/alias_check.json`，失败退出码 1，已接入 `run_all.sh`。
- 已知限制：跨游戏同名 92 棋子 / 49 羁绊 / 139 装备，主键带 game 所以允许，
  只报告不判失败；JJC 装备无 api_name，`Ionic Spark` 仅单源候选，不合并。

## TFT 主键迁移（2026-12-18 裁定）
- 现状：`store/dim` 用旧 key（如 `tft:u:akalitruedamage`），`store/dim_v2` 用 sid（100573），两者交集 0；
  `dim_tft_unit_xwalk.csv` 103 行 / 102 sid 逐行桥接，1 个 ambiguous（Akali K/DA 与 True Damage 共用 100573）。
- 裁定：**不原地迁移**。迁移要同步改 30+ 脚本与已发布页面，收益只是主键统一，风险高于收益。
- 执行：旧表保持兼容（展示/历史页），新代码一律以 `dim_v2` 的 `game:etype:sid` 为准，需要旧 key 时过 crosswalk。
- 例外：共用 sid 的变体用复合实体键 `tft:u:100573#akalikda`，待 sid 源拆分后消除。
