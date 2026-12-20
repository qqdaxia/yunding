# 日更采集调度说明（TFT 19.2）

脚本：[scripts/daily_collect.sh](../scripts/daily_collect.sh)　调度示例：[cron.example](../cron.example)

本脚本只负责**采集**：读 `state/riot.key`，调用 `src/expand.py` 把新对局逐局落到 `raw/matches/`，
再由 `expand.py` 做 `raw/matches/` + `raw/matches_riot/` 的显式并集，合入 `raw/matches.json`。
**不重建快照**：不调用 `store.py` / `eval.py` / `audit.py` / `release_check.py`，这些属于 `run_all.sh`。

## 1. 前置条件

| 项 | 要求 |
| --- | --- |
| 工作区 | 完整工作区（含 `raw/`、`state/`、`config.json`），公开快照跑不了 |
| Python | `python3`（3.8+，当前 3.13.5），无需额外依赖 |
| 密钥 | `state/riot.key`，0600，单行 RGAPI key；**development key 约 24 小时过期** |
| 限速 | `config.json` 的 `request_interval_sec=1.25`，单线程约 0.8 请求/秒，远低于 Riot 20 请求/秒上限 |
| 互斥 | 与 `run_all.sh` 共用 `.run.lock`，同一时刻只允许一个任务 |
| 磁盘 | `raw/matches.json` 约 234 MB，每次合并原子重写一份，需预留 ≥1 GB |

时长估算：`(选手数 + cap) × 1.25s`。`expand.py` 默认取 580 名选手（`TAKE_JSON` 60/120/400），
默认 `--cap 600` 对应约 1,475 秒，落在 `--budget-sec 1800` 内。

## 2. 命令

```bash
cd /path/to/tft_harness

# 先干跑：只解析参数、检查密钥、打印将执行命令，不联网、不写文件
./scripts/daily_collect.sh --dry-run

# 正式采集（默认窗口=昨天 00:00 CST，cap=600，预算=1800 秒）
./scripts/daily_collect.sh

# 指定窗口/上限/预算
./scripts/daily_collect.sh --date 2026-12-20 --cap 800 --budget-sec 2400
```

| 参数 | 默认 | 含义 |
| --- | --- | --- |
| `--date YYYY-MM-DD` | 昨天（CST） | 采集窗口起点（该日 00:00 CST）。00:10 运行时默认即前一天；同时作为 `RUN_TAG` 决定 by-puuid 缓存目录 |
| `--cap N` | 600 | 本次最多新增对局数，换算为 `TARGET_MATCHES = 现有 raw/matches 文件数 + N` |
| `--budget-sec N` | 1800 | 时间预算；到点向 `expand.py` 发 SIGINT，其 `finally` 仍会执行合并，已抓部分不丢 |
| `--dry-run` | 关 | 只检查+打印，不联网、不建日志/锁/汇总 |

输出与留痕：

- 日志 `logs/daily_collect_<date>.log`（追加）
- 汇总 `state/daily_collect/<date>.json`（参数、before/after/new、退出码、原因、key mtime）
- 采集记录 `state/collect_runs.jsonl`（`expand.py` 自己追加 `RUN_LOG` 一行）

退出码：`0` 成功或预算内正常结束（PARTIAL）；`1` 运行错误；`2` 密钥 401/403；`3` 锁被占用；`4` 合并守卫失败。

## 3. 幂等：同一天重复运行新增 0

- by-puuid id 缓存按 `raw/by_puuid/<date>/` 隔离（`expand.py` 的 `RUN_TAG`），**缓存命中不回源**；
- 详情以 `raw/matches/<matchId>.json` 判重，已有文件直接跳过；
- 因此同一天用同一 `--date` 重跑：id 请求 0 次、详情抓取 0 次，`new=0`，但末尾仍会重写一次 `raw/matches.json`（原子替换）。

**已知例外**：第一次跑完之后当天新产生的对局不会再被同一 `--date` 抓到（缓存里的 id 列表已定）。
需要补抓时换下一个 `--date`（次日任务自动覆盖），或在人工确认后清空当天缓存目录再跑——脚本本身不删任何 raw 数据。

## 4. 失败处理

| 现象 | 退出码 | 处理 |
| --- | --- | --- |
| `401` / `403`（日志 `AUTH_FAIL`） | 2 | 密钥过期或无权限。**立即停止、不重试**，轮换 `state/riot.key`（0600）后重跑；其余 raw 不受影响 |
| `429` | — | `expand.py` 按 `Retry-After`（缺省 15 秒）退避，最多 4 次；仍失败则 `retry exhausted`（退出 1）。持续 429 时下调 `--cap` 或调大 `config.request_interval_sec` |
| `MERGE_GUARD_FAIL` | 4 | 并集守卫拦下（既有语料或 `raw/matches_riot/` 回填对局会丢），`raw/matches.json` **未被替换**。不要用 `MERGE_ALLOW_SHRINK=1` 绕过，先核对两个目录是否被误删 |
| `RUN_BUSY` | 3 | 与 `run_all.sh` 或另一次采集并发，等对方结束 |
| 预算到点 | 0（PARTIAL） | 已抓部分已合并；次日续采或加大 `--budget-sec` |
| 网络抖动 | 1 | 日志里的 `NET_RETRY` 会自动退避重试；连续失败看 `OSError`/磁盘余量 |

告警建议（未实现，需人工确认是否接通知）：cron 退出码非 0，或日志出现 `AUTH_FAIL` / `MERGE_GUARD_FAIL` / `DAILY_COLLECT_ERROR` 即告警。
401/403 不要做自动重试循环，否则只会浪费请求配额。

## 5. 与 run_all.sh 的先后顺序

```
00:10  scripts/daily_collect.sh   # 采集：只写 raw/
02:00  ./run_all.sh               # 汇总：store -> eval -> audit -> release_check（AUTO_PUSH 默认 1）
```

- **必须先采集，后汇总**：`run_all.sh` 的 `store.py` 读 `raw/matches.json`，采集未合并就汇总只会得到旧语料。
- 两者共用 `.run.lock`，不会真正并发；但若采集超过 02:00 仍未结束，`run_all.sh` 会 `RUN_BUSY` 退出，需下一轮再跑，所以 `--cap/--budget-sec` 要留出余量。
- 跑 `run_all.sh` 时**不要导出 `RGAPI_KEY`**：`run_all.sh` 里的 `src/fetch.py` 在无 key 时直接跳过抓取（有 key 会走旧版平铺缓存逻辑），采集只由本脚本负责。
- `run_all.sh` 末尾默认自动推公开仓库（`AUTO_PUSH=1`）；不需要时用 `AUTO_PUSH=0 ./run_all.sh`。

## 6. 调度

`cron.example` 已给出 00:10 采集 / 02:00 汇总两行，含 `CRON_TZ=Asia/Shanghai` 与绝对路径，**仅为示例，未安装、未执行**。
安装 cron 属于资源与费用相关变更（免费 key 也在 Riot 配额内，但涉及无人值守抓取），需先人工确认再上线；本任务未创建任何真实 cron。

## 7. 验收与核对

```bash
# 采集结果
grep -E 'DAILY_COLLECT_|MERGED|RUN_LOG' logs/daily_collect_<date>.log | tail
cat state/daily_collect/<date>.json
# 语料规模（应与日志 MERGED total 一致）
find raw/matches -maxdepth 1 -name '*.json' | wc -l
find raw/matches_riot -maxdepth 1 -name '*.json' | wc -l
```

## 8. 仍需人工确认

1. **密钥轮换**：当前 `state/riot.key` 于 **2026-12-21 15:20 CST** 过期。12-21 00:10 可正常跑；12-22 00:10 起会 401（退出码 2）。需在此之前换新 key，脚本只读文件、不刷新凭据，也不解析过期时间（RGAPI key 非 JWT，无法本地判断）。
2. **选手池刷新**：`expand.py` 对 `raw/league_<tier>.json` 是「存在即复用」，现有名单仍是 12-16 抓的。要换池需人工确认后移走旧文件再跑（脚本不删改既有 raw）。
3. **cap/预算定值**：默认 600 局/1800 秒是按 0.8 请求/秒估的，需按前 1–2 天实际 `new` 与耗时再定。
4. **是否允许无人值守自动抓取**与 `AUTO_PUSH` 开关。
