# 更新日志

- 2026-12-20 | 首次公开快照 `ee3b9b2`：TFT/JJC 两套独立攻略 harness（TFT 19.2 主口径 7,489 局，H1 exploratory_only、H2/H3 unit_invalid，判级上限 T3；JJC 19.19.3） | manifest 223 文件 d9d81461af0d | commit ee3b9b2
- 2026-12-20 | README / CHANGELOG / publish script | manifest 229 文件 34c02946191a | commit ee3b9b2
- 2026-12-20 | data wrap-up: manifest 243 + docs/model_v2/ddl_v2 | manifest 243 文件 7cd8166e8adf | commit 170ef1a
- 2026-12-20 | CST 单一口径 / T0–T3 冻结 / D46 三态 / D47 D48 / v2 字段对照 | manifest 245 文件 2f278cefd63d | commit a717e3d
- 2026-12-20 | D47 费用溯源落地、L1P 装备配对 K=545 / CR0 301 / 自助 189、D49 预注册口径更正 | manifest 247 文件 08ca9d10a535 | commit c228f88
- 2026-12-20 | gate_met 生成器复现性修复、lineups 与强度解耦、guide 小样本 ※ 标注、Aurora 标签降级、portal 白名单四类 | manifest 247 文件 336eebbfd72c | commit 1373861
- 2026-12-20 | T1/T2/T3 命名残留清零、comp_strength 的 tier 改 sample_group、decision_guide 六种标签、数字白名单扫描扩到三页 | manifest 247 文件 711f82edfb06 | commit 3897530
- 2026-12-20 | 真实日更采集 +481 局，语料 11,945 / 19.2 主口径 7,970；分区并行采集与合并租约落地；G7 切片感知基线与 D50；补丁日切换手册 | manifest 251 文件 2847698b17a2 | commit 49cc5bb
- 2026-12-21 | 手动恢复日更：合并 hour=20 分区 +89 局，语料 12,034 / 19.2 主口径 8,059；H1 -0.8329 [-0.9284,-0.7366]，处理臂 5,603；AUDIT_PASS/RELEASE_OK，manifest 251 | manifest 251 文件 98f08ee60c85 | commit cc462c4
- 2026-12-21 | 登记 D51：H1 样本门实测按两臂较小值，19.2 不追溯；预登记 H1b（总样本 5600 + 每臂 1680） | manifest 251 文件 177256ef1b5a | commit d54e2ad
- 2026-12-21 | 模型 v2 换 12-20 快照复跑：8,059 局，M1 MAE 0.9834、AUC 0.9304，指标漂移小于 0.0021 | manifest 251 文件 32f254cdfb8e | commit efac35f
- 2026-12-21 | run_all 增加 --offline：无网络/无 key 时跳过 8 个外网步骤，实测 RUN_OK、RELEASE_OK、8,059 局 | manifest 251 文件 6ab6ee4551c6 | commit 72fa69a
- 2026-12-21 | 新增 PAGE_CHECK：index/collect/quality/portal 的主口径必须等于 verdict 切片（8,059），已接入 run_all，4 个用例通过 | manifest 252 文件 9823753a994d | commit 629fd81
- 2026-12-21 | H2b/H3b runner 落地：暴露定义写死、默认 NOT_ACTIVE，仅 19.3+ 可算；6 个用例通过，manifest 253 | manifest 253 文件 7432576b199b | commit 9159e96
- 2026-12-22 | 登记 D52（LK-01：M1 终局态回溯泄漏）并将 M1 判级改为 MECHANISM_ONLY；model_v2 报告主口径同步 8,059（模型样本 6,468 与数值未改） | manifest 253 文件 a2cdd06b38b3 | commit 286c554
- 2026-12-23 | 12-23 日更：hour=01 分区 147 局并入，raw 12,181 / 19.2 8,206 | manifest 260 文件 34262aa88cbc | commit 00dc925
- 2026-12-24 | 12-24 日更：hour=02..23 分区并入 983 局、采集 41 局，raw 13,205 / 19.2 9,230 | manifest 267 文件 982b53fee353 | commit 9a169d9
- 2026-12-25 | daily pipeline | manifest 267 文件 e05e4bc40033 | commit 3d13d49
