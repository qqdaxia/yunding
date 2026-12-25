# -*- coding: utf-8 -*-
"""H1 样本门口径裁决复算（只读，不写仓内文件）。

来源说明
--------
本脚本按主控 2026-12-25 裁决（方案 C，带护栏）在仓内重写。父任务的“原报告目录”
在本沙盒不可见，脚本未从该目录复制；公式、数据路径与取值全部对照仓内文件逐项注明，
不引用任何未落仓数字：
  - docs/TFT-HARNESS-V1.md §4.2（5,600 推导）、§4.5（q-budget）、§5.1-G2/G5
  - eval/hypotheses.json（H1 现状）
  - eval/verdict.json（G0/G2/G5/G7）
  - config.json（stats.r / loss_budget_lv / q_target / publish_min_matches）
  - experiments/registry.csv（登记试验数 N）
  - state/qbudget.json（当前 q-budget 落盘值）
  - state/h1_accrual_forecast.md（仅 19.2 到样情景的日增锚点，2026-12-20）

运行：python3 docs/decisions/h1_gate_recalc.py
输出：stdout（Markdown + JSON 摘要）；不写任何文件。
"""
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DECISION_DATE = "2026-12-25"
Z95 = 1.96
Z80 = 0.8416212335729143
SIGMA = 2.29          # 名次 1–8 均匀分布的理论 SD = sqrt(63/12)
SIGMA2 = SIGMA ** 2   # 5.2441（精确值）
SIGMA2_DECL = 5.25    # 裁决与 TFT-HARNESS-V1 使用的口径值
DELTA = 0.10
LV = 20
Q_TARGET = 0.05
R_SPEC = 9            # TFT-HARNESS-V1 §4.5：r = c_FP/c_FN，写死；改则留 DEC
N_BEFORE = 5          # 2026-12-25 前 registry.csv 行数：H1/H2/H3/H2b/H3b


def load_json(rel):
    return json.loads((ROOT / rel).read_text(encoding='utf-8'))


def q_of_d(d, r, lv=LV):
    if lv <= 0 or d >= lv:
        return 0.0
    x = d / lv
    return (1.0 - x) / (r + 1.0 - x)


def se_mean(n_arm, design_effect):
    return SIGMA * math.sqrt(design_effect / n_arm)


def se_diff_equal(n_arm, design_effect):
    return math.sqrt(2.0 * design_effect * SIGMA2_DECL / n_arm)


def power(delta, se):
    z = delta / se
    return 0.5 * (1.0 + math.erf((z - Z95) / math.sqrt(2.0)))


def n_arm_80(delta, design_effect):
    return 2.0 * (Z95 + Z80) ** 2 * SIGMA2_DECL / delta ** 2 * design_effect


def main():
    h1 = load_json('eval/hypotheses.json')
    verdict = load_json('eval/verdict.json')
    cfg = load_json('config.json')
    qb = load_json('state/qbudget.json')
    reg = list(csv.DictReader(open(ROOT / 'experiments' / 'registry.csv', encoding='utf-8')))
    st = cfg.get('stats') or {}
    r = int(st.get('r', R_SPEC))
    lv = int(st.get('loss_budget_lv', LV))
    q_target = float(st.get('q_target', Q_TARGET))

    h = h1['H1']
    n_a = int(h['n_a'])
    n_b = int(h['n_b'])
    nm_a = int(h['n_matches_a'])
    nm_b = int(h['n_matches_b'])
    delta = float(h['delta'])
    ci_lo, ci_hi = h['ci']
    ci_se = (ci_hi - ci_lo) / (2.0 * Z95)
    gap_matches = int(cfg['publish_min_matches']) - min(nm_a, nm_b)
    gap_player_match = int(cfg['publish_min_matches']) - min(n_a, n_b)

    base = (Z95 * SIGMA / DELTA) ** 2
    n_min_doc = 2014 * 1.0 + 0.0  # 文档取整值，见 TFT-HARNESS-V1 §4.2
    n_min_raw = n_min_doc * 2.75
    design_effect = 1.0 + 7.0 * 0.25

    print('# H1 样本门复算输出（只读）')
    print()
    print('- 裁决日期：%s（CST）' % DECISION_DATE)
    print('- 脚本：`docs/decisions/h1_gate_recalc.py`（按裁决书在仓内重写，来源见文件头）')
    print('- 不写任何文件；所有输入来自仓内相对路径。')
    print()

    print('## 0. 输入快照')
    print()
    print('| 项 | 值 | 来源 |')
    print('|---|---|---|')
    print('| 19.2 切片对局数 | %d | eval/verdict.json G0 |' % verdict['gates']['G0_single_patch']['n_in_slice'])
    print('| 切片 sha256 | `%s` | eval/hypotheses.json meta |' % h1['meta']['slice_sha256'])
    print('| result_hash | `%s` | eval/hypotheses.json meta |' % h1['meta']['result_hash'])
    print('| H1 两臂 player-match | %d / %d | eval/hypotheses.json（a=6 KDA，b=4 KDA） |' % (n_a, n_b))
    print('| H1 两臂对局 | %d / %d | eval/hypotheses.json |' % (nm_a, nm_b))
    print('| H1 Δ（95%% CI） | %.4f [%.4f, %.4f] | eval/hypotheses.json |' % (delta, ci_lo, ci_hi))
    print('| H1 判级 | %s（gate_met=%s） | eval/hypotheses.json |' % (h['verdict'], str(h['gate_met']).lower()))
    print('| G2 | n=%d，need=%d，%s | eval/verdict.json |' % (
        verdict['gates']['G2_sample']['n_matches'], verdict['gates']['G2_sample']['need'],
        verdict['gates']['G2_sample']['status']))
    print('| G5 | n_patches=%d，need=%d，%s | eval/verdict.json |' % (
        verdict['gates']['G5_patches']['n_patches'], verdict['gates']['G5_patches']['need'],
        verdict['gates']['G5_patches']['status']))
    print('| stats.r / L_v / q_target | %d / %d / %.2f | config.json |' % (r, lv, q_target))
    print('| registry 行数 N | %d | experiments/registry.csv |' % len(reg))
    print('| qbudget 落盘 | d=%d，q_current=%.4f，q_gate=%.4f | state/qbudget.json |' % (
        qb['d'], qb['q_current'], qb['q_gate']))
    print()

    print('## 1. 每臂 5,600 的推导（不改，仅复算）')
    print()
    print('```')
    print('n_min = ceil((z * sigma / |Delta|)^2 * (1 + (k-1) * rho))')
    print('      = ceil((1.96 * 2.29 / 0.10)^2 * 2.75)      # rho=0.25, k=8')
    print('基础项 = %.4f  -> 文档取整 2,014' % base)
    print('2,014 * 2.75 = %.1f -> 向上取整到百位 = 5,600' % n_min_raw)
    print('```')
    print()
    print('- 结论：5,600 保持为单 patch 每臂门槛；8,241 只作等臂 80% 功效校核，不入判据。')
    print('- 备注：基础项精确值 %.2f，文档取 2,014；差 0.6，不影响 5,600 的取整结果。' % base)
    print()

    print('## 2. SE 与功效（关键：口径不同，数值不同）')
    print()
    print('名次方差 sigma^2 = 5.25（sigma=2.29）；设计效应 D=1+7*0.25=2.75；Delta=0.10，双侧 alpha=0.05。')
    print()
    print('| 口径 | 每臂 n | SE(Delta) | 功效 @Delta=-0.10 | 说明 |')
    print('|---|---:|---:|---:|---|')
    rows = [
        ('独立两臂，D=1', 5600, 1.0, '无同局聚类；8,241/臂即 80% 功效点'),
        ('独立两臂，D=2.75', 5600, 2.75, '按文档设计效应全额施加于两臂差'),
        ('总样本 5,600 等臂，D=1', 2800, 1.0, '2,800/臂；不是每臂 5,600'),
        ('总样本 5,600 等臂，D=2.75', 2800, 2.75, '同上，含设计效应'),
        ('上游 SE=0.0508 口径', None, None, '文档 v1.2 直接拿 0.0508 当 SE(Delta)'),
    ]
    for label, n_arm, de, note in rows:
        if n_arm is None:
            se = 0.0508
            p = power(DELTA, se)
            print('| %s | — | %.4f | %.1f%% | %s |' % (label, se, 100 * p, note))
        else:
            se = se_diff_equal(n_arm, de)
            p = power(DELTA, se)
            print('| %s | %d | %.5f | %.1f%% | %s |' % (label, n_arm, se, 100 * p, note))
    print()
    print('等臂 80% 功效所需每臂样本：')
    print()
    print('```')
    print('n_arm = 2 * (z_0.975 + z_0.80)^2 * sigma^2 / Delta^2 * D')
    print('D=1    : %.1f  -> 8,241/臂（裁决引用值）' % n_arm_80(DELTA, 1.0))
    print('D=2.75 : %.1f -> 22,664/臂（同局聚类全额计入时）' % n_arm_80(DELTA, 2.75))
    print('```')
    print()
    print('上游 0.0508 与 2,014 的关系（只复算，不裁决）：')
    print()
    print('- 若把 0.0508 当 SE(Delta)，隐含有效样本 = (2.29/0.0508)^2 = %.1f，与 2,014 同量级。' % ((SIGMA / 0.0508) ** 2))
    print('- 但 2,014 是 `(z*sigma/Delta)^2`，是**两组比较中单组**的量级；两独立臂的等臂设计还需乘 2，')
    print('  即 4,029/臂（未计 D）。文档把 2,014 当“有效总样本”再乘 2.75 得 5,600，')
    print('  与“两臂差”的抽样分布不是同一层级；这是上游不自洽，本裁决保留原文、不改 5,600。')
    print('- 实测 H1 的 CI 反推 SE(Delta) = %.4f（%.4f–%.4f），小于上表多数设计口径；' % (ci_se, ci_lo, ci_hi))
    print('  原因是臂不平衡（%d vs %d）与同局两臂协方差，不能直接反推功效，也不能据此调门槛。' % (nm_a, nm_b))
    print()

    print('## 3. q-budget 重算')
    print()
    print('```')
    print('q_current = (1 - d/L_v) / (r + 1 - d/L_v)')
    print('q_gate    = min(q_target, q_current)')
    print('r = c_FP/c_FN = %d（写死；改则留 DEC）  L_v = %d  q_target = %.2f  d = %d' % (r, lv, q_target, qb['d']))
    print('d=0 -> q_current = 1/(%d+1) = %.4f' % (r, q_of_d(0, r, lv)))
    print('q_gate = min(%.2f, %.4f) = %.4f' % (q_target, q_of_d(0, r, lv), min(q_target, q_of_d(0, r, lv))))
    print('```')
    print()
    print('新增登记：H1b2（替代 H1b）与 H1c；registry 行数 N=%d -> %d。' % (N_BEFORE, len(reg)))
    print('r 不变（%d）；家族检验数 m 与 N 变化不改变 r；q_current/q_gate 在 d=0 下不变。' % r)
    print()
    print('| d | q_current (r=9) | q_gate (r=9) | q_current (r=11，仅敏感性) | q_gate (r=11) |')
    print('|---:|---:|---:|---:|---:|')
    for d in range(0, 13):
        q9 = q_of_d(d, 9, lv)
        q11 = q_of_d(d, 11, lv)
        print('| %d | %.4f | %.4f | %.4f | %.4f |' % (d, q9, min(q_target, q9), q11, min(q_target, q11)))
    print()
    print('- 采纳口径：r=9（规范定义，config.json 未改）；q_current=%.4f，q_gate=%.4f。' % (q_of_d(0, r, lv), min(q_target, q_of_d(0, r, lv))))
    print('- 敏感性口径：若把 r 误当“检验数”改为 11，q_current=%.4f，q_gate 仍为 %.4f；本轮不采纳，且 r 改动须单独 DEC。' % (q_of_d(0, 11, lv), min(q_target, q_of_d(0, 11, lv))))
    print('- 无论 r=9/11/12，d=0 时 q_gate 都是 0.05；差异只在 d≥9（r=11）或 d≥11（r=9）后出现。')
    print()

    print('## 4. H1 当前缺口与到样条件')
    print()
    print('| 项 | 值 | 来源/口径 |')
    print('|---|---:|---|')
    print('| 每臂门槛 | 5,600 | config.json publish_min_matches；src/hypotheses.py 按 min(两臂) |')
    print('| 较小臂对局数 | %d | eval/hypotheses.json n_matches_a |' % nm_a)
    print('| 距门槛（对局） | %d | 5,600 − %d |' % (gap_matches, nm_a))
    print('| 较小臂 player-match | %d | eval/hypotheses.json n_a |' % n_a)
    print('| 距门槛（player-match） | %d | 5,600 − %d |' % (gap_player_match, n_a))
    print()
    print('条件式情景（仅用 2026-12-20 排期测算的对照臂日增锚点；不是承诺）：')
    print()
    print('| 情景 | 对照臂日增 | 补齐 2,790 局所需天数 |')
    print('|---|---:|---:|')
    for label, rate in [('保守', 113), ('中性', 176), ('乐观', 299)]:
        print('| %s | %d | %.1f |' % (label, rate, gap_matches / rate))
    print()
    print('- 当前采集为 0（state/riot.key 于 2026-12-23 01:30 写入后失效，12-25 无分区）；')
    print('  上表任何日期都以 key 恢复并恢复日更为前提。')
    print()

    print('## 5. 异质性公式（H1c 前置，当前不可计算）')
    print()
    print('```')
    print('w_i = 1 / SE_i^2')
    print('Delta_pooled = sum(w_i * Delta_i) / sum(w_i)          # 固定效应主口径')
    print('Q = sum(w_i * (Delta_i - Delta_pooled)^2)，df = k - 1')
    print('I^2 = max(0, (Q - df) / Q)')
    print('```')
    print()
    print('- k=2（19.2 + 19.3）时 df=1；Q 的 p 值与 I^2 必须与逐 patch 分层 Δ/CI 一并报告。')
    print('- 当前只有 19.2 一个完整 patch（G5=exploratory_only），k=1，Q/I^2 无定义；不得用 19.2 单独冒充实质性检验。')
    print()

    print('## 6. 未决项（原文保留）')
    print()
    print('1. 2,014 上游推导与 SE≈0.0508 不自洽。')
    print('2. 19.3 起始日与 DA_KDA19 留存未核。')
    print('3. 到样日期以采集恢复为前提。')
    print('4. 表内功效未计 BH 收紧属上界。')
    print()
    print('本脚本不解决以上四项；只把可复算部分固定下来，供 DEC 与报告引用。')
    print()

    summary = {
        'decision_date': DECISION_DATE,
        'slice_matches': verdict['gates']['G0_single_patch']['n_in_slice'],
        'slice_sha256': h1['meta']['slice_sha256'],
        'result_hash': h1['meta']['result_hash'],
        'h1': {'n_a': n_a, 'n_b': n_b, 'n_matches_a': nm_a, 'n_matches_b': nm_b,
               'delta': delta, 'ci': [ci_lo, ci_hi], 'verdict': h['verdict'], 'gate_met': h['gate_met']},
        'gate': {'min_n_per_arm': int(cfg['publish_min_matches']), 'gap_matches': gap_matches,
                 'gap_player_match': gap_player_match},
        'design': {'sigma2': SIGMA2_DECL, 'design_effect': design_effect,
                   'base_2014': base, 'n_min_doc': 5600,
                   'se_delta_5600_per_arm_D275': se_diff_equal(5600, 2.75),
                   'se_delta_5600_total_D275': se_diff_equal(2800, 2.75),
                   'n_arm_80_D1': n_arm_80(DELTA, 1.0),
                   'n_arm_80_D275': n_arm_80(DELTA, 2.75)},
        'qbudget': {'r': r, 'L_v': lv, 'q_target': q_target, 'd': qb['d'],
                    'q_current': round(q_of_d(qb['d'], r, lv), 4),
                    'q_gate': round(min(q_target, q_of_d(qb['d'], r, lv)), 4),
                    'N_before': N_BEFORE,
                    'N_total': len(reg),
                    'N_active': len([x for x in reg if x['status'] != 'superseded_pending'])},
        'unresolved': ['2,014 上游推导与 SE≈0.0508 不自洽',
                       '19.3 起始日与 DA_KDA19 留存未核',
                       '到样日期以采集恢复为前提',
                       '表内功效未计 BH 收紧属上界'],
    }
    print('## 7. JSON 摘要')
    print()
    print('```json')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print('```')


if __name__ == '__main__':
    main()
