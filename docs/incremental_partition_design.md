# 小时采集 × 日重建：增量分区与并行合并设计

日期：2026-12-20｜范围：TFT 19.2 采集链路（`raw/` 与 `raw/matches.json`）
性质：**设计稿**。本轮只新增本文件，不实现代码、不改 `raw/` 与 `store/`、不运行 `manifest` / `audit` / `release_check`。

## 0. 结论

把「写新对局」和「更新主语料」拆成两个互斥范围不同的动作：

1. **小时采集只写分区**：`raw/incremental/dt=<YYYY-MM-DD>/hour=<HH>/`，单局文件不可变，分区封口后不再改写单局文件；小时采集**不再持有** `.run.lock`，不再触碰 `raw/matches/`、`raw/matches_riot/`、`raw/matches.json`。
2. **日重建是主 raw 的唯一写者**：在合并锁保护下，以 `raw/matches.json` 为基线，读取所有已封口分区，按规范化 `match_id` 去重，经校验、只增不减守卫、临时文件复核与基线哈希 CAS 复核后，原子替换 `raw/matches.json`。
3. **并发边界**：同一时刻只允许一个合并者；小时采集之间按小时分区各自加分区写锁，可与合并者并行；`store.py` 等读者不读分区，只读原子替换后的 `raw/matches.json`，无需加锁。
4. **失败一律 fail-closed**：分区写一半不封口、不被合并；合并写一半不替换主 raw；校验不过、守卫不过、哈希冲突、CAS 失败都中止且保持旧主 raw 不动；不静默丢数据、不自动覆盖冲突。

## 1. 现状与冲突点（只读核实）

设计时点只读观测值会随并行写入变化，仅用于确认事实：

| 项 | 现状 | 与本设计的关系 |
| --- | --- | --- |
| `raw/matches.json` | 约 234 MB，约 1.19 万局，规范化 `match_id` 唯一，全部 `KR_` 官方记录 | 作为**主 raw**，唯一权威语料；`store.py` 唯一输入 |
| `raw/matches/` | 8,840 个文件（8,690 个 `KR_*` + 150 个 UUID 命名）；其中 150 个文件名与记录内 `match_id` 不一致；404 条记录未进主 raw，原因全部是 `queue_id != 1100` | 旧路径冻结只读；分区文件名必须用**记录内规范化 id**，不能依赖文件名 |
| `raw/matches_riot/` | 3,601 个 `KR_*.json` 回填文件 | 旧路径冻结只读；继续由回填脚本维护 |
| [scripts/daily_collect.sh](../scripts/daily_collect.sh) | 第 90 行 `LOCK="$ROOT/.run.lock"` + `flock -n 9`；第 92、146 行用 `raw/matches` 文件数算 `BEFORE/AFTER`、`TARGET_MATCHES` | 整段持有 `.run.lock`，与 `run_all.sh` 串行，导致小时采集只能暂停 |
| [src/expand.py](../src/expand.py) | 第 158 行直接 `json.dump` 落单局；第 88–132 行 `merge()` 扫描 `raw/matches/` + `raw/matches_riot/` 并原子替换 `raw/matches.json`；第 235 行 `have` 只看 `raw/matches/`；第 253、257 行中段和 `finally` 都会 `merge()` | 小时模式必须改为分区写入、跳过 `merge()`；旧 `merge()` 保留给旧模式和既有测试 |
| [src/store.py](../src/store.py) | 第 37 行只读 `raw/matches.json`；第 136–159 行计算 C1–C12；第 165 行即使 `status=fail` 仍返回 0 | 保持单输入、不改 schema；建议补 fail-closed 非零退出 |
| [run_all.sh](../run_all.sh) | 第 4 行持有 `.run.lock`；第 8 行 `filter_raw.py`；第 9 行 `store.py` | 日重建入口；在第 8 行前插入合并步骤；`filter_raw.py` 第 17 行当前原地重写，需改原子替换 |
| 其他主 raw 写入者 | `src/merge_riot_backfill.py` 第 76–78 行、`src/import_dakgg.py` 第 74–76 行、`src/filter_raw.py` 第 17 行、`src/fetch.py` 第 59–63 行（仅主 raw 不存在时）、`src/expand.py` 旧 `merge()` | 必须纳入统一写者清单；否则任何一处绕过合并锁都可能覆盖已合并分区 |

现有 `expand.merge()` 的「只增不减」守卫已能阻止旧合并路径丢掉主 raw 中已有的分区对局（基线 id 不在旧目录并集时会报 `MERGE_GUARD_FAIL`），但仍必须在迁移时停用旧调度，并给其他写者补锁/守卫。

## 2. 分区写入（小时采集）

### 2.1 目录、分区键与文件命名

- 根目录：`raw/incremental/`
- 分区路径：`raw/incremental/dt=<YYYY-MM-DD>/hour=<HH>/`
- `dt` / `hour` 取**采集开始时**的 CST（Asia/Shanghai）日期与两位小时（00–23）。同一小时任务跨整点不换分区：运行开始取一次时钟，整批写入该分区；下一小时任务自然写下一分区。**不按 `game_datetime` 分区**：迟到对局、补抓对局仍写当前采集分区，`game_datetime` 原样保留在 payload 内，patch 仍由既有规则推断。
- 单局文件：`<canonical_match_id>.json`。`canonical_match_id` 与 `expand.canon` / `store.canon` 一致：取 `metadata.match_id` 或 `info.matchId`，去空白并去掉 `KR_` 前缀。文件名与记录内 canonical id 必须一致；空 id、含路径分隔符/`..`、以 `_` 或 `.` 开头的 id 直接拒绝写入。
- 控制文件（同分区目录内，不视为对局文件）：`_manifest.json`（分区清单，原子更新）、`_SUCCESS`（封口标记，含 manifest 的 sha256）、`_FAILED`（失败原因）。扫描器只认非 `_`、非 `.` 开头的 `*.json`，且只认 manifest 列出的文件。
- 临时文件：同目录内 `.tmp.<canonical_id>.<pid>.<rand>`，点号开头，扫描器忽略。崩溃残留由下一次同分区任务在分区锁内清理。

### 2.2 单文件不可变（write-once）

写入流程（概念步骤，非实现代码）：

1. 校验通过后，以独占方式创建同目录临时文件；
2. 完整写入 JSON，`flush` + `fsync` 文件，关闭；
3. 通过「不覆盖」链接/重命名方式发布为最终文件名（目标已存在则失败，不覆盖）；
4. `fsync` 分区目录；
5. 将最终文件权限设为只读（0444），此后不再打开写入、不再截断、不再替换。

若最终文件已存在：比对记录 canonical id 与内容摘要。内容一致则计为 `skipped_existing` 幂等跳过；内容不一致则为重复冲突，**不覆盖**，计入冲突并使本次封口失败（或记录冲突后由合并 fail-closed 拦下）。

### 2.3 写入前校验（collector fail-closed）

只把校验通过的对局发布为分区文件：

- JSON 可解析，含 `metadata` / `info`；
- canonical `match_id` 非空且与文件名一致；
- `info.queue_id == 1100`、`info.tft_set_number == 19`；
- `len(info.participants) == 8`，且 `placement` 集合恰为 1..8（名次闭合）；
- `info.game_datetime` 存在且为正整数。

不满足的记录不进入分区对局文件；在 manifest 的 `rejected` 中按原因计数（可选将原始响应只读留存到分区 `_rejected/` 供追查，合并器不读取该目录）。禁止把不合格记录混入主 raw。

### 2.4 分区清单与封口

`_manifest.json` 至少包含：

| 字段 | 含义 |
| --- | --- |
| `schema_version` | 分区格式版本，合并器不认未知版本（fail-closed） |
| `partition` | `dt=YYYY-MM-DD`、`hour=HH`、`tz=Asia/Shanghai` |
| `run_id` / `started_at` / `finished_at` | 本次小时任务标识与时间 |
| `files` | 按文件名排序的数组：`name`、`canonical_match_id`、`bytes`、`sha256` |
| `counts` | `written`、`skipped_existing`、`rejected`（按原因）、`conflicts` |
| `status` | `sealed` 或 `partial_sealed`（预算到点/收到 SIGINT 时，已发布文件都完整，可封口） |

封口步骤：先原子写好 `_manifest.json`，再原子写 `_SUCCESS`（内容含 manifest sha256）。没有 `_SUCCESS` 或 manifest 不完整的分区视为**未封口/写入中**，合并器跳过且不读其中任何文件。

同一小时任务重跑时，在分区写锁内复用该小时目录：已有单局文件只读不覆盖，只追加新的 canonical id，然后原子替换 manifest 与 `_SUCCESS`；manifest 是某个一致快照，合并器只按 manifest 列表读取。预算到点或 SIGINT 属于正常部分完成：把已发布文件封口（`partial_sealed`），不要把整分区标失败；无法完成 manifest/封口、或出现同 id 不同内容冲突时，才写 `_FAILED` 并让合并 fail-closed。

### 2.5 by-puuid 缓存与限速

- 小时任务的 by-puuid 缓存使用独立标签，如 `raw/by_puuid/<YYYYMMDD-HH>/`，不写旧 `raw/by_puuid/<date>/`、不改 `raw/by_puuid_done/`、不改旧 `raw/league_*.json`。
- 已抓对局判重集合来自：主 raw 的 canonical id 集合 + 所有已封口分区 manifest 的 id 集合；避免小时任务反复抓同一局。
- 单请求限速与 401/403 停采语义沿用现有配置；401/403 仍立即停止、退出码 2、不重试。

## 3. 日重建合并（分区原子并入主 raw）

### 3.1 主 raw 与输入边界

- **主 raw**：`raw/matches.json`，保持现有「JSON 对局数组」格式与路径，`store.py`、`collect_report.py` 等旧消费者零改动可读。
- 合并默认输入：
  1. 现有 `raw/matches.json`（基线）；
  2. `raw/incremental/dt=*/hour=*/` 下所有**已封口且校验通过**的分区。
- 过渡期可选 `--include-legacy` 一次性只读并集 `raw/matches/` + `raw/matches_riot/`，仅用于迁移核对；默认关闭，避免把历史非排位/被过滤文件重新带入。设计时点核实：`raw/matches/` 未进主 raw 的 404 条全部是 `queue_id != 1100`，因此「基线 + 分区」与旧行为的硬过滤口径一致。
- `raw/matches/`、`raw/matches_riot/` 不删除、不改写；旧路径继续只读兼容。不双写新分区对局到 `raw/matches/`，避免两套真相（`collect_report` / `check_raw` 的统计改读主 raw + 分区 manifest）。

### 3.2 幂等键、去重与冲突策略

- **幂等键**：`(game=tft 固定, canonical_match_id)`；落盘仍用规范化 `match_id`。同一 canonical id 在主 raw、不同分区、同一分区重复出现时只保留一条。
- 记录优先级沿用现有 `is_official`：`metadata.match_id` 以 `KR_` 开头且 `metadata.source` 不含 `dakgg` 的记录优先于外站记录；同优先级时保留基线记录（或先按确定性顺序处理的记录）。
- 内容相等判定用解析后的规范化记录摘要（至少包含 canonical id、完整 `info` 与 `metadata` 的确定性序列化摘要），不依赖文件名或原始空白；同 id 同内容视为幂等重复跳过。
- **同 id 不同内容且优先级无法裁决（尤其两条都是官方记录）**：判为冲突，整次合并 fail-closed 中止，主 raw 不动，把冲突 id/来源/摘要写入 `state/merge_conflicts.json`（原子写），人工处理后重跑。禁止后写覆盖先写、禁止自动择一。
- 输出顺序确定：保留基线原有顺序；新 id 按 canonical id 排序后追加；官方替换非官方时原位替换。相同输入重跑输出字节一致。

### 3.3 合并步骤

1. 取得合并租约（§4），记录持锁者信息。
2. 读取基线 `raw/matches.json`，解析为 id → 记录；校验基线可解析、canonical id 唯一非空、每条通过硬过滤；记录基线 id 集合 `S0` 与文件摘要 `H0`。基线损坏则立即中止（不尝试重建）。
3. 枚举已封口分区：按 `(dt, hour, manifest 顺序)` 确定性排序。
   - 无 `_SUCCESS` 或无完整 manifest：视为写入中/未封口，跳过并记录 `open_partitions`，不读取其任何文件；
   - 有 `_FAILED`：整次合并中止（fail-closed）；
   - manifest 版本未知、列出的文件缺失、`bytes`/`sha256` 不符、文件 JSON 不可解析或记录不合法：整次合并中止（fail-closed）。
4. 逐分区逐文件合并：按 canonical id 去重；执行 §3.2 优先级与冲突规则。任何一条校验不通过都整次中止，不做部分并入。
5. 只增不减守卫：`S0 - S1` 必须为空（`baseline_missing=0`）；输出总数不得小于基线；所有输出 id 唯一；输出中不存在非法记录。不满足即 `MERGE_GUARD_FAIL`，主 raw 不动。
6. 写临时文件 `raw/matches.json.tmp.<pid>`（同目录）：写入、flush、fsync、关闭；重新完整解析临时文件，复核条数、id 唯一、基线子集、JSON 可解析、记录校验。
7. **写入前 CAS 复核**：再次读取当前 `raw/matches.json` 的摘要，必须等于步骤 2 的 `H0`；不等说明有未受锁保护的其他写者改过主 raw，中止并保留现场，不覆盖。
8. 原子替换：`os.replace(tmp, raw/matches.json)`；`fsync` `raw/` 目录。替换后不再改写该文件。
9. 原子更新 `state/merge_state.json`（当前 generation、主 raw sha256、条数、基线 sha256、已见分区 manifest 摘要、开始/结束时间、持锁者），追加 `state/merge_runs.jsonl` 一行，日志打印 `MERGED total=... baseline=... added=... skipped=... conflicts=0 missing=0`。
10. 释放合并租约。随后 `run_all.sh` 才执行 `filter_raw.py` → `store.py` 及后续。

### 3.4 合并中断怎么续

不需要持久化「半合并检查点」，因为输入全部只读且确定：

- 在步骤 8 之前任意点中断：旧 `raw/matches.json` 完整未变；残留 `.tmp` 被忽略，重跑会重新生成并清理旧临时文件（只清理符合 `matches.json.tmp.*` 命名且超过保留时长的自己的临时文件）。
- 步骤 8 完成后、步骤 9 前中断：新主 raw 已完整有效；分区未删除未修改；重跑会从同一基线/分区算出相同结果（幂等），发现摘要一致后不重复追加，并补齐 `merge_state.json`。
- 重跑幂等保证：基线顺序保留 + 新 id 排序追加 + 固定 JSON 序列化，同一输入两次合并得到**字节相同**的 `raw/matches.json`，第二次 `added=0`。
- 分区永远不被合并器删除或移动；状态文件只用于观测与告警，不作为正确性依据（否则状态丢了会误判）。

可选增强：替换前为旧主 raw 保留一代只读备份（硬链接或复制，放 `raw/backup/`，并纳入 `.gitignore`），用于人工回滚；默认按磁盘策略决定是否开启。

### 3.5 与旧 `expand.merge()` 的关系

- 保留 `expand.merge(matches_dir, riot_dir, out_path)` 的函数签名与语义，`tests/test_expand_merge.py` 四条回归必须继续通过。
- 新合并逻辑放在独立模块；旧 `merge()` 仅服务旧目录兼容与历史测试，定时任务停用后不再触碰主 raw。若人工仍运行旧入口，其写主 raw 前必须遵循 §4 的合并锁与 CAS（至少保留现有只增不减守卫）。

## 4. 并发控制

### 4.1 锁的分工

| 锁 | 路径 | 持有者 | 保护范围 | 并发含义 |
| --- | --- | --- | --- | --- |
| 运行锁（沿用） | `.run.lock` | `run_all.sh` 整条管线；旧 `daily_collect.sh` 旧模式 | 串行化「store → eval → reports → publish」与旧采集 | 小时采集**不再获取**此锁 |
| 合并租约 | `state/locks/merge.lock` | 唯一的合并者（`merge_incremental`；可由 `run_all.sh` 调用） | 读取基线 → 读分区 → 校验 → 写临时 → CAS → 原子替换 → 写状态 | 同一时刻只允许一个合并者；所有主 raw 写入者都必须先拿此锁 |
| 分区写锁 | `state/locks/partition.<dt>.<HH>.lock` | 对应小时分区的小时采集进程 | 该小时分区内写文件、重建 manifest、封口 | 同分区单写者；不同小时分区可并行 |
| 读者 | 无锁 | `store.py`、报告、审计 | 只读 `raw/matches.json` | 依赖原子替换：读到旧 inode 或新 inode，不会读到半截 |

- 取锁顺序固定：若在 `run_all.sh` 中运行，先持有 `.run.lock`，再取 `merge.lock`；合并完成、主 raw 替换落状态后释放 `merge.lock`，`store/eval` 阶段不持合并锁，小时采集全程不等合并锁。不存在环。
- 旧模式 `daily_collect.sh` 仍可与 `run_all.sh` 通过 `.run.lock` 互斥；迁移切换后停用旧调度，避免旧采集写 `raw/matches/` 造成数据落错位置。
- 其他主 raw 写入者（`filter_raw.py`、`merge_riot_backfill.py`、`import_dakgg.py`、`fetch.py` 首次生成、旧 `expand.merge()` 入口）在执行写主 raw 前后都必须遵守合并租约与基线 CAS，或在增量模式下被显式禁用；不得存在无锁写主 raw 的定时/人工路径。

### 4.2 锁实现与共享盘可靠性

- 首选沿用仓库已在用的 `flock`：对 `state/locks/merge.lock` 以独占、非阻塞方式加锁；锁文件内容写 JSON 元数据（锁名、pid、host、角色/命令、token、获取时间、最近心跳、过期时间）。**不要 unlink 锁文件**（unlink 会造成 inode 竞争），只释放锁。进程崩溃时内核自动释放 `flock`，不会留下永久死锁。
- 判锁只看 `flock` 是否可取，锁文件内 `pid`/`host`/`acquired_at` 等仅为诊断元数据、不参与判锁：持锁进程被 kill -9 后，内核自动释放 `flock`，但文件里的旧 owner JSON 会保留到下一次取锁时才被覆盖。该残留文件是**无害痕迹**，不得因“pid 已不存在但文件还在”而判定 `MERGE_BUSY`，也无需手工删锁；新进程直接按上述 `flock` 流程取锁并覆盖元数据即可。对应回归测试：`tests/test_incremental_partition.py` 的 `test_sigkill_releases_flock_and_stale_metadata_does_not_block_new_holder` 与 `test_stale_merge_lock_from_dead_pid_does_not_block_merge`。
- 失败兜底：若共享盘文件系统不支持 `flock`（返回不支持错误或实测跨进程不可靠），改用原子 `mkdir` 目录租约 `state/locks/merge.lease.d/`（或 `partition.<dt>.<HH>.lease.d/`）：目录内写 `owner.json`，持有者每 60 秒写心跳，租约 TTL 600 秒；只有 TTL 已过且（同主机 pid 不存在或主机不可达）才允许接管，旧租约移到 `state/locks/stale/` 留证；接管前必须复核 token。两种机制都不可用/无法确认时**拒绝合并且退出非 0**（fail-closed），不得裸跑。
- 第二道防线：即使锁失效，合并步骤 7 的「基线摘要 CAS 复核」会在替换前发现主 raw 被其他写者改过并中止；被覆盖的窗口被压缩到极小但仍存在，所以共享盘锁实测是上线前必做项（见 §7）。

### 4.3 抢不到锁的退避

- 合并锁：
  - 先非阻塞尝试一次；失败读取锁文件元数据并打印 `MERGE_LOCK_BUSY owner=<pid/host/token> since=<ts>`；
  - 指数退避 + 抖动：初始 5 秒，每次 ×2，上限 60 秒，±20% 随机抖动；总等待上限默认 900 秒（可由 `MERGE_LOCK_WAIT_SEC` 配置，`run_all.sh` 可按 cron 窗口调小）；
  - 超时退出码 3（`MERGE_BUSY`），不写任何文件；`run_all.sh` 因 `set -e` 中止，后续 `store/eval/report/release` 一律不跑，避免用旧语料冒充已重建。由调度下一轮重试或人工处理。
- 分区写锁：
  - 非阻塞尝试；失败退避 2→4→8…上限 60 秒，总等待默认 120 秒；超时退出码 3（`PARTITION_BUSY`），不写主 raw。小时粒度任务可直接放弃本小时，下一小时新分区继续。
- 所有等待均记录日志，不使用忙等；等待期间不得预先创建临时/最终对局文件。

## 5. 失败恢复（全部 fail-closed）

| 场景 | 检测 | 处理 | 主 raw |
| --- | --- | --- | --- |
| 分区写一半崩溃/断电 | 只有临时文件或部分单局文件；无 `_SUCCESS` 或 manifest 缺失/不完整 | 合并视为未封口分区，整体跳过不读；下次同小时任务在分区锁内清临时文件、按已完整文件重建 manifest 并封口；已发布的完整文件不丢 | 不动 |
| 分区磁盘满/写失败 | 临时写失败/fsync 失败；最终文件未发布 | 不发布半截文件；分区保持未封口或写 `_FAILED`；本次退出非 0；告警 | 不动 |
| 分区校验不过 | manifest 版本未知、文件缺失、`bytes`/`sha256` 不符、JSON 损坏、记录不满足 §2.3、`_FAILED` 存在 | 整次合并中止，退出码 5；保留现场并输出首个坏文件/id；人工把分区移入 `raw/incremental_quarantine/` 或修复后再合并；**不自动跳过坏分区**（避免静默丢局） | 不动 |
| 同 id 不同内容冲突 | 合并阶段内容摘要不一致且官方优先级不能裁决 | 整次合并中止，退出码 6；冲突写入 `state/merge_conflicts.json`；人工裁定 | 不动 |
| 只增不减守卫失败 | 基线 id 有缺失/总数缩水 | 退出码 4（`MERGE_GUARD_FAIL`），不写临时替换；日志给缺失样例 | 不动 |
| 合并写一半被杀（替换前） | 进程异常；`raw/matches.json.tmp.*` 残留 | 旧主 raw 完整；残留临时文件被忽略/后续清理；重跑合并即可续上 | 不动 |
| 合并替换后、写状态前被杀 | 主 raw 已是新版本；`merge_state.json` 陈旧 | 重跑合并：输入相同、输出幂等，补齐状态与日志；不重复添加 | 已是完整新版本 |
| 临时文件复核不过 | 临时文件 JSON/条数/守卫/记录复核失败 | 删除临时文件，退出码 5；旧主 raw 不动 | 不动 |
| 替换前 CAS 复核失败 | 当前主 raw 摘要 ≠ 开始时 `H0` | 中止，退出码 7（`MERGE_CAS_FAIL`），保留现场；说明有未受锁保护的写者，查清后再合并 | 不动（或被外部写者改过） |
| 租约丢失/心跳过期（兜底租约） | 替换前复核 token/租约失败 | 中止，不替换；重取锁后重跑 | 不动 |
| `store.py` 校验 `status=fail` | C1–C12 任一 fail | `store.py` 非零退出，`run_all.sh` 停止，不进入报告/发布；定位原始记录或分区 | 主 raw 保留（已通过合并校验） |
| 读者并发读 | 合并原子替换 | 读者看到旧/新完整 JSON；不会读到半截；若读到旧语料，下一轮重建后刷新 | 原子可见 |

退出码约定（实施时落到脚本/模块说明）：

- 小时采集：`0` 成功/正常部分完成；`1` 运行错误；`2` 401/403 密钥失效；`3` 分区锁忙；`4` 分区校验/封口失败。
- 合并：`0` 成功（含无新增幂等）；`1` 运行/IO 错误；`3` 合并锁等待超时；`4` `MERGE_GUARD_FAIL`；`5` 分区/临时文件校验失败；`6` 幂等键内容冲突；`7` `MERGE_CAS_FAIL`。

人工处置原则：不删分区、不删旧主 raw 求快；坏分区移入隔离目录、冲突记录留存、修复后重跑；任何绕过守卫/锁/校验的开关都不应存在（现有 `MERGE_ALLOW_SHRINK` 不用于本流程）。

## 6. 与现有脚本/模块的接缝与改动清单

### 6.1 `scripts/daily_collect.sh`

现状：第 90 行取 `.run.lock`；第 92、146 行统计 `raw/matches` 文件数；第 140–141 行以 `TARGET_MATCHES=$((BEFORE+CAP))` 调 `expand.py`；第 163–183 行写 `state/daily_collect/<date>.json`。

改造：

- 新增 `--mode legacy|hourly`（迁移第一阶段默认 `legacy`，旧行为完全不变；cron 显式切 `--mode hourly`）。
- `hourly` 模式：
  - 不取 `.run.lock`，改取 `state/locks/partition.<dt>.<HH>.lock`（§4.1）；分区时间在任务开始取 CST；
  - 不再用 `raw/matches` 文件数算目标；`--cap` 表示本小时最多新增局数；向 `expand.py` 传分区模式与 `PARTITION_DT` / `PARTITION_HOUR`、独立 `RUN_TAG`（如 `YYYYMMDD-HH`）、`SKIP_MERGE=1`；
  - 不写 `raw/matches/`、`raw/matches_riot/`、`raw/matches.json`；只写 `raw/incremental/...` 与 `raw/by_puuid/<YYYYMMDD-HH>/`；
  - 汇总写 `state/daily_collect/<date>.json` 时保留原有字段，新增 `mode`、`partition`、`partition_written`、`partition_skipped`、`partition_rejected`（数据来自 manifest）；日志保留 `DAILY_COLLECT_*` 关键字并增加 `HOURLY_COLLECT_*` 便于检索；退出码按 §5。
- `legacy` 模式保持现状，仅作为回滚和旧测试兼容路径；切换完成后调度停用 `legacy`。

### 6.2 `src/expand.py`

- 保留 `canon`、`rec_id`、`is_official`、`_ok`、`merge`、`collect_ids`、`cache_root` 的现有行为与测试兼容；`tests/test_expand_merge.py` 不改语义。
- 新增分区模式（由 `daily_collect.sh --mode hourly` 通过环境/参数开启）：
  - 详情写入走分区写模块：校验 → 临时文件 → 不可变发布到 `raw/incremental/dt=.../hour=.../`；`get()` 的第 158 行直接写改为原子写（旧模式也受益，避免半截文件）；
  - `have` 判重集合不再只看 `raw/matches/`（第 235 行），改为「主 raw canonical id ∪ 已封口分区 manifest id」；
  - 分区模式下**删除/跳过**第 253 行中段 `merge()` 与第 257 行 `finally` 的 `merge()`，改为在 `finally` 封口当前分区（预算/SIGINT 封口已发布文件；异常按 §2.4 写 `_FAILED` 或保持未封口）；
  - 旧模式仍走原路径与 `merge()`。
- 主 raw 不写于分区模式；旧模式入口调用 `merge()` 前应获取合并租约（纯函数 `merge()` 本身不加锁，保证单测可在临时目录运行）。

### 6.3 `src/store.py`

- 不改变输入路径与 schema：仍只读 `raw/matches.json`（第 37 行），不读分区、不读旧 `raw/matches/`；因此分区与合并并行时 `store.py` 不会与小时采集争锁。
- 原子替换保证读到完整旧/新版本；无需加锁。
- 建议最小 fail-closed 改造：第 165 行前若 `status == 'fail'` 返回非零（退出码 1），让 `run_all.sh` 停在校验处，不生成/发布报告；可选支持 `RAW_MATCHES` 环境变量或参数在临时目录做验收测试。不改 CSV 字段与校验阈值。

### 6.4 其他入口与文件

| 文件 | 动作 | 改动要点 |
| --- | --- | --- |
| `src/raw_partition.py` | **新增** | 分区路径/规范化 id/记录校验、write-once 原子写、manifest 与封口、分区扫描、锁与租约工具（可复用 `flock` + 兜底目录租约）、摘要函数 |
| `src/merge_incremental.py` | **新增** | 日合并主体：基线读取、已封口分区发现与校验、match_id 去重/冲突、只增不减守卫、临时复核、CAS、原子替换、状态/日志、退出码；CLI 提供 `--dry-run` 用于验收 |
| `src/expand.py` | 改 | 分区模式、判重集合、跳过旧 merge、封口；旧模式兼容 |
| `scripts/daily_collect.sh` | 改 | `--mode hourly`、分区锁、分区路径/汇总、退出码；默认 legacy 兼容 |
| `run_all.sh` | 改 | 在第 6 行 `preflight` 后、第 8 行 `filter_raw` 前插入合并命令；失败即中止；`.run.lock` 保留整条管线，合并租约只在合并步持有 |
| `src/filter_raw.py` | 改 | 第 17 行原地写改为临时文件 + fsync + 原子替换 + fsync 目录；过滤逻辑不变 |
| `src/store.py` | 改（极小） | `status=fail` 非零退出；可选输入路径覆盖；其余不变 |
| `src/merge_riot_backfill.py` | 改 | 写主 raw 前取合并租约并做基线 CAS/守卫；避免无锁覆盖分区成果 |
| `src/import_dakgg.py` | 改 | 同上；写主 raw 前取合并租约，保留现有合并口径 |
| `src/fetch.py` | 改（极小） | 主 raw 存在的跳过逻辑不变；若增量模式下主 raw 缺失，禁止静默生成陌生主 raw（应报错或走合并初始化） |
| `src/collect_report.py` | 改 | 第 73 行「玩家池 / 已抓对局」不再只数 `raw/matches`；改为主 raw 条数 + 分区/旧目录分列展示，避免小时采集后页面数字不涨 |
| `src/check_raw.py` | 改（可选） | 支持扫描分区目录做同样的 merge 前抽检；旧目录抽检保留 |
| `tests/test_incremental_partition.py` | **新增** | 分区原子写/不可变、manifest 与封口、未封口跳过、幂等合并、冲突/守卫/CAS/坏分区 fail-closed、锁互斥、崩溃续合并 |
| `tests/test_expand_merge.py` | 不改 | 作为旧 `merge` / 缓存隔离回归保护网，必须继续通过 |
| `.gitignore` | 改 | 增加 `raw/incremental/`、`state/locks/`、`raw/matches.json.tmp.*`、`raw/backup/`（如启用备份） |
| `cron.example`、`docs/daily_collect.md`、`DATA_DICT.md`、`README.md` | 改（实施后） | 切换小时调度示例、说明分区/合并/锁/退出码及旧路径兼容 |

可选配置：`config.json` 增加 `incremental` 段（分区根、合并锁等待秒数、租约 TTL、小时默认 cap），或先以环境变量/脚本默认值实现；不改变现有采集/统计阈值。

### 6.5 旧路径兼容矩阵

| 旧路径/行为 | 改造后状态 |
| --- | --- |
| `raw/matches.json` 路径与 JSON 数组格式 | 不变，`store.py` / 报告 / 审计零改动可读 |
| `raw/matches/` 逐局文件 | 保留、只读、不删不改；旧 `expand.py` legacy 模式仍可读 |
| `raw/matches_riot/` 回填目录 | 保留；回填脚本继续写该目录；合并默认不重扫（过渡期可选一次性并集） |
| `raw/by_puuid/<date>/`、`raw/by_puuid_done/`、`raw/league_*.json` | 不删不改；小时任务用新的 `by_puuid/<YYYYMMDD-HH>/`，旧缓存只读兼容 |
| `.run.lock` | 语义保留给 `run_all.sh` 与旧 `daily_collect.sh`；小时模式明确不取此锁 |
| `state/daily_collect/<date>.json`、`state/collect_runs.jsonl`、日志 token | 旧字段保留，新增字段附加；旧日志检索关键字尽量保留 |
| 旧 `expand.merge()` / `tests/test_expand_merge.py` | 行为与测试不变 |

## 7. 迁移步骤与验收

### 7.1 迁移步骤（实施轮执行；本轮不执行）

1. **P0 基线冻结与只读核对**：记录 `raw/matches.json` 的 sha256、条数、canonical id 集合；记录 `raw/matches/`、`raw/matches_riot/` 文件数与摘要清单；确认无旧采集/`run_all.sh` 在跑、`.run.lock` 无持有者；确认磁盘余量（主 raw 约 234 MB，合并至少需 1 GB 临时空间）；确认共享盘上 `flock` 跨进程互斥实测有效（否则启用目录租约兜底）。不动 raw。
2. **P1 落代码但默认关闭**：新增 `raw_partition.py`、`merge_incremental.py` 与测试；`daily_collect.sh` 默认仍 `legacy`；`run_all.sh` 默认不调用新合并（由开关显式启用）。跑旧测试 `tests/test_expand_merge.py` 与新测试，均须通过。
3. **P2 临时目录演练**：用临时根目录/隔离副本演练「写 3 个分区 + 并发合并 + 并发第二合并者 + 注入坏分区/重复冲突/中断」，确认所有断言（§7.2）后再碰生产目录；`merge_incremental --dry-run` 应输出计划新增/重复/守卫结果且不写主 raw。
4. **P3 单分区灰度**：启用 `daily_collect.sh --mode hourly`（cron 或手动一次小 cap），确认只产生 `raw/incremental/dt=.../hour=.../`，manifest/`_SUCCESS` 完整，主 raw 与旧目录未变；随后运行一次合并（可先 `--dry-run` 再正式），确认主 raw 新增条数等于分区有效去重数、守卫 `missing=0`。
5. **P4 切换日重建**：停用旧 `daily_collect.sh` 旧模式调度与任何手工直跑旧 `expand.py` 合并；在 `run_all.sh` 启用合并步骤（失败即中止）；观察一个完整日周期日志 `MERGED ...`、`state/merge_state.json`、`filter_raw` 零丢弃、`store` 校验非 fail。旧 `raw/matches/`、`raw/matches_riot/` 保持只读不再增长。
6. **P5 三日并不丢局验收**（§7.2）。
7. **P6 收尾**：更新 `cron.example`、`docs/daily_collect.md`、`DATA_DICT.md`、`README.md`；旧路径保留为兼容只读，不安排自动清理。

回滚：切换各阶段均有开关。若 P3/P4 失败，停用小时 cron → 关闭 `run_all.sh` 合并开关 → 用 P0 记录核验主 raw 仍为基线（合并失败按设计不替换）；若已发生成功替换，主 raw 只增加了分区中合法去重对局，可用 P0 备份恢复旧主 raw（`raw/incremental/` 保留不删，待修复后重放）。

### 7.2 验收：并行采集 3 小时 + 同时跑一次重建

验收环境优先用隔离副本（复制必要 raw 或使用测试路径覆盖），通过后再在生产盘观察一个真实周期。协议：

**准备**

- 记录基线：主 raw 摘要 `H0`、条数 `N0`、canonical id 集合 `S0`；旧目录文件清单与摘要 `L0`。
- 准备 3 个分区数据（H、H+1、H+2，可用 `--hour` 模拟小时或真实挂钟）：每分区至少包含新增对局；人为安排至少 1 个 `match_id` 跨两个分区重复（内容一致），用于验证去重；可另备一组冲突夹具在隔离测试中验证 fail-closed。

**执行**

1. 启动 3 小时采集（可顺序错开模拟并发，也可同时启动不同小时分区；分区锁与合并锁互不影响）。
2. 在采集进行中启动一次日重建合并（`run_all.sh` 或 `merge_incremental`），让其与至少一个仍在写的分区重叠；同时在合并持锁期间启动第二个合并者，验证其退避/退出码 3，不得双写。
3. 采集结束后补跑一次合并，验证幂等（第二次 `added=0`）。
4. 再注入故障场景（在隔离副本）：分区写临时文件后杀进程、合并替换前杀进程、替换后写状态前杀进程、损坏一个已封口分区文件、构造同 id 不同内容冲突、删一个基线 id 测守卫失败。

**断言（全部通过才算验收）**

| 类别 | 断言 |
| --- | --- |
| 不丢局 | `S0 ⊆ S1`；`baseline_missing=0`；`S1 == S0 ∪（所有已封口合法分区 id）`；未封口/坏分区未被读、其已完整文件仍在盘上可恢复；旧目录摘要仍为 `L0` |
| 不重复 | 最终主 raw canonical id 数量 == 去重后集合大小（唯一键 0 重复）；跨分区重复只保留 1 条；`added + skipped` 与分区有效记录计数闭合；重复运行合并主 raw 摘要不变 |
| 校验全过 | 最终每条记录满足 queue=1100 / set=19 / 8 人 / placement 1..8 / 有 `game_datetime`；`filter_raw` 丢弃 0（分区已预校验）；`store.py` 的 C1–C12 无 fail（C5 强化为空可为 warn）；实施轮随后按标准链路验证 `RUN_OK` / `AUDIT_PASS` / `RELEASE_OK`（**本轮不执行**） |
| 不可变 | 分区内所有对局文件在采集完成与合并前后 sha256 不变；旧 `raw/matches/`、`raw/matches_riot/` 无改动；无写入覆盖既有单局文件 |
| 并发安全 | 合并进行中小时采集正常完成；第二合并者未并发写；同一时刻最多一个主 raw 替换；并发读者每次读到的 `raw/matches.json` 都是合法完整 JSON；无 `.tmp` 残留（故障注入场景除外，且下次运行可清理） |
| 失败 fail-closed | 坏分区/记录冲突/守卫失败/CAS 失败/临时复核失败均非零退出且主 raw 摘要仍为操作前值；合并中断后重跑能收敛到完整结果且不重复；分区写中断不产生半截单局文件、不被合并 |
| 可观测 | `state/merge_state.json` 记录当前摘要/条数/基线子集校验/分区清单摘要；`state/merge_runs.jsonl` 每次合并一行；日志含 `MERGED`、`MERGE_GUARD_FAIL`、`MERGE_LOCK_BUSY` 等可检索关键字 |

## 8. 最大风险与缓解

**最大风险判断：主 raw 存在多个旧写者，且共享盘上的跨进程/跨主机锁可靠性尚未实测；一旦有路径绕过合并租约或 `flock` 失效，两个合并者/旧脚本会互相覆盖 `raw/matches.json`，造成短窗口缺局或校验前的主 raw 不一致。** 现有代码里至少五处写主 raw（`expand.merge`、`filter_raw`、`merge_riot_backfill`、`import_dakgg`、`fetch` 首次生成），且旧脚本目前都不认新锁；共享盘上 `flock` 的实际语义也需实测。

缓解组合：

1. P0 先在共享盘做 `flock` 互斥实测；不可靠则启用 `mkdir` 目录租约 + 心跳，两者都不可确认就拒绝合并（fail-closed）。
2. 所有主 raw 写者统一接入合并租约、基线 CAS、只增守卫；增量模式下旧入口禁止写主 raw；迁移停用旧定时采集。
3. 合并替换前做强校验 + 基线摘要 CAS 复核，即使锁失效也能在替换前发现并发修改并中止。
4. 验收包含第二合并者争抢、旧路径旁路检查、合并与小时采集重叠、中断注入四类测试；不通过不上 cron。

次要风险：

- **fail-closed 导致可用性下降**：坏分区/同 id 内容冲突会阻塞整次日合并，需要人工隔离处理；接受此代价以避免静默丢局，但需把冲突/坏分区日志和 `state/merge_conflicts.json` 做清楚，并保留分区不删。
- **基线 + 分区不重扫旧目录**：过渡期若旧采集器仍在写 `raw/matches/`，这些新文件不会自动并入主 raw；必须在 P4 前停旧采集；一次性 `--include-legacy` 仅用于迁移核对。
- **合并窗口与资源**：主 raw 约 234 MB，完整加载、校验、重写需要一定内存/时间；合并期间独占租约，小时采集不受影响但其他合并者等待。建议合并只在日重建调度一次（每 2 小时或每日），不随小时任务触发。
- **同一小时分区多次运行**：控制文件会原子更新；合并只信任读取到的 manifest 快照，未列入的新文件留待下一次合并，不丢但可能延迟；manifest 原子写与 hash 校验必须实现正确。

## 9. 待确认项（上线前拍板）

1. 分区键按**采集时刻 CST**（本稿推荐）还是按对局 `game_datetime` 日期；若改后者需增加迟到对局跨历史分区写入规则。
2. 是否需要把新对局同步回 `raw/matches/`（本稿建议不双写，改统计脚本）；若必须双写，需单独设计 write-once 物化与失败补偿。
3. 共享盘 `flock` 实测结果与目录租约 TTL/等待上限的运维取值；`run_all.sh` 合并锁等待上限是否要小于 cron 间隔。
4. 坏分区/冲突的人工处置 owner 与告警渠道（当前未接通知，先靠退出码与日志）。
