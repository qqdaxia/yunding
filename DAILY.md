# 日常运行手册

## 每次全链路都会做的事
`run_all.sh` 已包含：国服榜抓取（quick_official）→ 字段闸门（official_gate）→ 快报渲染（quick_report）→ 逐局评估 → 白话稿验收（guide_check）→ 审计 → 发布检查。
国服榜不是今天的数据会打印 `OFFICIAL_STALE`，页面标过期，不要拿旧榜当当天结论。

## 每天一次（建议 09:10）
```bash
cd /workspace/tft_harness
./quickline.sh          # 版本监听 + 官方榜 + 日归档 + 日环比 + 快报
```
看三处：
1. 输出里有没有 `NEW_VERSION`。有就说明换版本了，当天的快报要重读。
2. `reports/quick.html` 顶部版本号和分母是否变化。
3. 质量页 `reports/quality.html` 的 `F_patch_mix`（CST 口径）是否出现新版本；同页 `F_patch_mix_PT_参照` 行只作历史对照，不可用于口径。

## 每天一次（建议 03:30，或手动）
```bash
export RGAPI_KEY=<development key>
CUR=$(ls raw/matches | wc -l)
TARGET_MATCHES=$((CUR+800)) python3 -u src/expand.py   # 增量 800 局，可断点续跑
./run_all.sh                                            # 过滤 -> 入库 -> 评估 -> 报告
```
`expand.py` 结束时会合并并做硬过滤（queue=1100 / set=19 / 8 人）。`run_all.sh` 开头还有一道同样的过滤，双保险。

## 判断这批数据能不能用
- `RUN_OK` 且 `AUDIT_PASS` 且 `RELEASE_OK` 三条都过，才算可发布。
- `validation.json` 的 `status=warn` 只在 C5 强化字段为空时出现，是数据源断供，不是故障。
- 单 patch 局数低于 5,600：判级必然是 `exploratory_only`，报告里不得写「显著」。
- 强度分级 T0–T3 与证据等级是两套东西：T0 只表示成型无敌，不代表结论有统计支持。

## 密钥
- development key 每 24 小时过期，过期后 fetch 会打印 `AUTH_FAIL` 并跳过抓取，其余步骤照常。
- 想要长期运行，需要在 Riot 门户为 TFT 单独注册产品拿 personal key；目前没有。

## 常见故障
- 429：脚本自动退避 10 秒重试，不用管。
- `no valid matches after filter`：raw 被污染或为空，检查 raw/matches.json，不要绕过。
- `AUDIT_FAIL recompute_mismatch`：评估逻辑和独立复算不一致，先停下查，不要直接发布。
