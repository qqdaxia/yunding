# 公告 → 数值 diff → 影响映射 → LLM 复核 schema

骨架版本：`1.0`（2026-12-20）
运行方式：`python3 src/hotfix/run.py --out state/hotfix_diff_example.json`
示例输出：`state/hotfix_diff_example.json`

> 约束：不接大模型 API、不依赖 Riot key；不修改现有 dim；fixture 全部明确标注为自造测试数据。

## 1. 五层目录

| 层 | 文件 | 职责 |
|---|---|---|
| 1 公告入口与版本对齐 | `src/hotfix/sources.py` | 三个 source adapter，统一输出公告对象；热更挂父 patch |
| 2 字段级 diff | `src/hotfix/extract.py` | 抽四类字段；抽不到标 `unparsed` 并保留原句 |
| 3 影响映射 | `src/hotfix/impact.py` | 经 `store/dim/`、`dim_alias.csv`、`dim_tft_unit_xwalk.csv` 映射到 `game:etype:sid` |
| 4 输出与串联 | `docs/hotfix_diff_schema.md`、`state/hotfix_diff_example.json`、`src/hotfix/run.py` | schema 文档、示例 JSON、端到端入口 |
| 5 大模型复核 | `src/hotfix/llm_review.py` | 只做纠错与评估，不直接抽数值；FakeProvider + 真实 provider 留空 |

测试：`tests/test_hotfix_diff.py`；fixture：`tests/fixtures/hotfix/`（`FIXTURE ONLY` 注释开头，自造）。

## 2. 第 1 层：公告对象（`sources.py`）

每个 adapter 统一输出：

```json
{
  "source": "official_en",
  "url": "https://www.leagueoflegends.com/en-us/news/game-updates/teamfight-tactics-patch-19-2-notes/",
  "fetched_at": "2026-12-20T16:00:00+08:00",
  "patch_label": "19.2",
  "parent_patch": null,
  "published_at": "2026-12-15T18:00:00+08:00",
  "raw_text": "...公告原文/本地 fixture 全文...",
  "html_hash": "<sha256 hex of raw bytes>",
  "hotfix": false,
  "game": "tft"
}
```

adapter：

| `source` | 类 | 游戏 | 默认 fixture |
|---|---|---|---|
| `official_en` | `OfficialENAdapter` | tft | `tft_patch_19_2_en.txt` / `tft_hotfix_19_2_en.txt` |
| `official_cn` | `OfficialCNADapter` | tft | `tft_patch_19_2_cn.txt` |
| `zhangmeng_jjc` | `ZhangMengJJCAdapter` | jjc | `jjc_hotfix_19_19_3_zh.txt` |

版本对齐规则：

- 普通公告：从标题/元数据抽版本号（如 `19.2`、`19.19.3`），`patch_label` 即该版本，`parent_patch=null`，`hotfix=false`。
- 热更（标题/元数据含 `Hotfix` / `热更新` 等）且**无版本号**：
  - TFT 按 `published_at` 对照 `config.json.patch_calendar_ts`（CST），取不晚于发布时间的最近 patch 作父 patch；
  - JJC 使用 adapter 配置的当前版本（`19.19.3`）；
  - 输出 `parent_patch=<父版本>`、`patch_label="<父版本>-hotfix"`、`hotfix=true`。
- 默认只读本地 fixture；`allow_network=True` 时才按固定 URL 抓取，URL 只作元数据记录。
- 抓取不要求全自动，不依赖 Riot key。

## 3. 第 2 层：字段级 diff（`extract.py`）

每条 diff 必带：

| 字段 | 说明 |
|---|---|
| `source_quote` | 公告原句（未解析时也原样保留） |
| `patch` | 带前缀 patch，如 `tft:19.2`；热更使用父 patch |
| `entity_key` | `game:etype:sid`；未映射为 `null`（见第 4 层） |
| `field` | 字段名，见下表；无法归类为 `unknown` |
| `before` / `after` | 原句明确出现的值；`unparsed` 时为 `null`，禁止猜数值 |
| `confidence` | `high` / `medium` / `low` |
| `parse_status` | `parsed` / `unparsed` |

辅助字段：`diff_id`、`entity_mention`、`entity_type`、`entity_name`、`mapping_status`、`mapping_rule`、`source`、`source_url`、`game`、`patch_label`、`parent_patch`、`hotfix`、`llm_review`。

四类字段词表：

| 类别 | `field` | 例 |
|---|---|---|
| 技能倍率/蓝耗 | `ability.damage`、`ability.ap_ratio`、`mana.start`、`mana.max`、`mana` | `Elise: Cocoon damage increased from 280/330/400/470 to 300/350/420/500.` |
| 双抗/护盾/回血 | `armor`、`magic_resist`、`shield`、`heal`、`health` | `Zoe: Armor increased from 25 to 30.` |
| 羁绊阈值 | `trait.breakpoint` | `主宰 (Juggernaut): Breakpoint changed from 2/4/6 to 2/4/5.` |
| 装备属性 | `item.ability_power`、`item.attack_damage`、`item.attack_speed`、`item.armor`、`item.magic_resist`、`item.health`、`item.mana`、`item.crit_chance`、`item.shield`、`item.heal` | `Ionic Spark: Ability Power increased from 20 to 25.` |

解析规则：

- 只认显式变更句式：`from X to Y`、`X → Y` / `X -> Y` / `X => Y`、中文 `从/由 X 调整为/改为/提升至/降低至 Y`。
- 蓝耗 `60/120 -> 50/110` 拆成 `mana.start` 与 `mana.max` 两条字段级 diff。
- 找不到显式 before/after 或无法归类字段：`parse_status=unparsed`、`field=unknown`、`before=after=null`、`confidence=low`，原句完整保留在 `source_quote`。
- `confidence=high`：命中实体词表且字段/数值都明确；`medium`：仅靠冒号前缀等启发式识别实体；`low`：`unparsed`。

## 4. 第 3 层：影响映射（`impact.py`）

映射顺序（只读现有维表，不改 dim）：

1. `store/dim_v2/dim_alias.csv`：仅 `status=active` 参与解析；`candidate` 永不解析，不跨游戏合并。
2. TFT 棋子：`store/dim_v2/dim_tft_unit_xwalk.csv` 的 `name_cn/name_en/ddragon_key/legacy_key`；旧 `store/dim/dim_tft_champion.csv` 的旧 key 经 xwalk 桥接到 `tft:u:<sid>`。
3. TFT 实体 canonical 名：`store/dim_v2/dim_tft_{unit,trait,item,augment}.csv`。
4. JJC：`store/dim/dim_jjc_{champion,trait,item}.csv`（当前 19.19.3 层）映射为 `jjc:u/t/i:<sid>`。

输出主键统一 `game:etype:sid`。映射不到或跨 etype 多命中：

- 写入 `unmapped[]`，并在 diff 上标 `entity_key=null`、`mapping_status=unmapped`、`unmapped_reason=not_found|ambiguous|no_mention`；
- 多命中不猜、不强行合并（例如 TFT `离子火花` 同时是羁绊 `tft:t:10532` 与装备 `tft:i:93765`，不给 etype 时进 `ambiguous`）。

顶层 `impact` 汇总受影响清单（仅 `parsed` 且 `mapped` 的 diff）：

```json
{
  "units": [{"entity_key": "tft:u:100590", "entity_type": "unit", "name": "伊莉丝", "fields": ["ability.damage"], "diff_ids": ["d001"]}],
  "traits": [{"entity_key": "tft:t:10535", "entity_type": "trait", "name": "主宰", "fields": ["trait.breakpoint"], "diff_ids": ["d009"]}],
  "items": [{"entity_key": "tft:i:93765", "entity_type": "item", "name": "离子火花", "fields": ["item.ability_power"], "diff_ids": ["d010"]}]
}
```

## 5. 第 4 层：顶层输出 schema

`state/hotfix_diff_example.json` 结构：

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-12-20T16:00:00+08:00",
  "sources": ["<公告对象，见第 2 节>"],
  "diffs": ["<字段 diff，见第 3 节，每条含 llm_review 块>"],
  "unmapped": [
    {"diff_id": "d012", "entity_mention": "Unknown Blade", "entity_type": "item", "reason": "not_found", "source_quote": "..."}
  ],
  "impact": {"units": [], "traits": [], "items": []},
  "llm_review": {
    "provider": "fake",
    "total": 20,
    "status_counts": {"no_change": 20},
    "applied_corrections": 0
  }
}
```

## 6. 第 5 层：LLM 复核（`llm_review.py`）

定位：**只做纠错与评估，不直接抽数值**。输入规则层候选 diff + 公告原句 + 实体键，输出 `llm_review` 块：

```json
{
  "provider": "fake",
  "review_status": "accepted",
  "corrected_fields": {"confidence": "high"},
  "rationale": "原句有明确 from/to",
  "evidence_quote": "Elise: Cocoon damage increased from 280/330/400/470 to 300/350/420/500.",
  "disagreements": [
    {"field": "confidence", "rule_value": "medium", "model_value": "high", "resolution": "accepted", "reason": "model correction with grounded evidence"}
  ],
  "rejected_corrections": [],
  "rule_values": {"entity_key": "tft:u:100590", "field": "ability.damage", "confidence": "medium", "parse_status": "parsed"},
  "validation_errors": []
}
```

provider 输出 schema（必须全部满足）：

- 顶层必填：`review_status`、`corrected_fields`、`rationale`、`evidence_quote`、`disagreements`；不允许多余顶层键。
- `review_status` 枚举：`ok` / `correction` / `no_change` / `not_configured`。
- `corrected_fields` 只允许四个键：`entity_key`、`field`、`confidence`（`high/medium/low`）、`parse_status`（`parsed/unparsed`）。
- 禁止改 `before/after`：越权键直接判非法，`rejected_corrections` 记 `field_not_allowed`；若同时提出数值且原句找不到，记 `evidence_not_found`。

校验与冲突规则：

- 输出先过 JSON schema；`entity_key` 必须能在 dim 命中（`impact.entity_exists`）；`before/after` 必须是 `source_quote` 子串或其中明确数字；`evidence_quote` 非空时必须是原句子串。
- 任一不合法：`llm_review.review_status=invalid`，回退规则值（`reviewed_diff == rule_values`）。
- 模型与规则不一致：写入 `disagreements`，同时保留 `rule_value` 与 `model_value`，不静默覆盖；`rule_values` 永远保留规则层原值。
- 最终 `review_status` 枚举：`accepted` / `partial` / `rejected` / `no_change` / `invalid` / `not_configured`。

provider 接口：

```python
class Provider:
    name: str
    def review(self, payload: dict) -> dict: ...
```

- `FakeProvider(response=...)`：测试用，可传 dict / list / callable；默认返回 `no_change`。
- `ExternalProvider()`：真实 provider 留空实现，不接 API、不依赖 key，统一返回 `review_status="not_configured"`。
- `get_provider('fake'|'external')` 获取实例；`run.py --provider fake|external` 切换。

## 7. 测试

```bash
python3 -m pytest tests/test_hotfix_diff.py -q
python3 tests/test_hotfix_diff.py
```

覆盖：正常解析（四类 + 中文）、原句无法解析、实体映射不到/歧义、热更挂父 patch、LLM 纠正接受且引文命中、模型改数值引文找不到拒收、模型与规则冲突并列保留、端到端结构。测试只读现有 dim，不改任何维表。
