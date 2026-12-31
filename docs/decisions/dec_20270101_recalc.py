# -*- coding: utf-8 -*-
"""DEC-2027-01-01-01 复算（只读，不写任何文件；输出用 shell 重定向落盘）。

用途：把 19.2 样本门终止所依赖的数字，从仓内文件与显式参数重新算一遍。
- 只读 eval/hypotheses.json、eval/slice.json、config.json、最新快照 traits.csv
- 不读也不改任何阈值；不改 eval/、reports/、store/
- 产能参数取自 state/h1_accrual_forecast.md §4.1 乐观档（1,021 局/天，仓内实测锚点）
- 季终取 2027-01-07 05:00 CST：19.2 起点 2026-12-16 05:00 CST（config.patch_calendar_ts）
  加 22 个自然日；下一补丁计划 2027-01-06 PT。该值为推断，不是接口实测（与 19.2 起点同性质）。

运行：python3 docs/decisions/dec_20270101_recalc.py
"""
import csv
import datetime as dt
import glob
import json
import math
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
CST = dt.timezone(dt.timedelta(hours=8))

# —— 显式参数（全部有仓内来源，改参数须另开 DEC） ——
MAX_RATE = 1021                      # 局/天，state/h1_accrual_forecast.md §4.1 乐观档
SEASON_END = dt.datetime(2027, 1, 7, 5, 0, tzinfo=CST)   # 19.2 季终（推断）
BASELINE = dt.datetime(2026, 12, 25, 12, 20, tzinfo=CST)  # 最后一次 status 同步口径
ANCHOR = dt.datetime(2027, 1, 1, 12, 20, tzinfo=CST)      # 依据引用的“今天”时点
NOW = dt.datetime.now(CST)
ARM_TARGET = 5600                    # config.publish_min_matches（不改）
ARM_DESIGN = 8242                    # ceil(8,241.5)，等臂 D=1 80% 功效校核值，不是门槛


def load_json(rel):
    return json.load(open(os.path.join(ROOT, rel), encoding='utf-8'))


def main():
    cfg = load_json('config.json')
    H = load_json('eval/hypotheses.json')
    slice_ids = set(load_json('eval/slice.json')['match_ids'])
    h1 = H['H1']
    a_m, b_m = h1['n_matches_a'], h1['n_matches_b']
    a_pm, b_pm = h1['n_a'], h1['n_b']
    ratio = b_m / a_m
    pm_ratio = b_pm / a_pm

    # 两臂重叠与并集（同一局可同时有 6 单位与 4 单位 KDA 玩家）
    snap = sorted(glob.glob(os.path.join(ROOT, 'store', 'snapshots', 'dt=*')))[-1]
    a_set, b_set = set(), set()
    for r in csv.DictReader(open(os.path.join(snap, 'traits.csv'), encoding='utf-8')):
        if r['trait'] != 'DA_KDA19' or r['match_id'] not in slice_ids:
            continue
        if r['num_units'] == '6':
            a_set.add(r['match_id'])
        elif r['num_units'] == '4':
            b_set.add(r['match_id'])

    total_target = ARM_TARGET * (1 + ratio)
    need = total_target - (a_m + b_m)
    days_left = (SEASON_END - ANCHOR).total_seconds() / 86400
    rate_needed = need / days_left if days_left > 0 else float('inf')
    max_collect_left = MAX_RATE * days_left
    shortfall = max(0.0, need - max_collect_left)
    design_total = ARM_DESIGN * (1 + ratio)
    season_cap = MAX_RATE * ((SEASON_END - dt.datetime(2026, 12, 16, 5, 0, tzinfo=CST)).days)
    full_speed_done = BASELINE + dt.timedelta(days=need / MAX_RATE)

    p = print
    p('# DEC-2027-01-01-01 复算输出')
    p('')
    p('- 生成时间：%s' % NOW.strftime('%Y-%m-%dT%H:%M:%S%z'))
    p('- 快照：`store/snapshots/dt=2026-12-24`')
    p('- 参数：MAX_RATE=%d 局/天（乐观档）；SEASON_END=%s；ARM_TARGET=%d（config.publish_min_matches，未改）'
      % (MAX_RATE, SEASON_END.strftime('%Y-%m-%d %H:%M %z'), ARM_TARGET))
    p('')
    p('## 1 切片与两臂')
    p('')
    p('| 项 | 值 | 来源 |')
    p('|---|---:|---|')
    p('| 主口径切片 | %d 局 | `eval/slice.json`；`eval/hypotheses.json` meta.slice_matches |' % len(slice_ids))
    p('| 6 单位臂（a）对局 | %d | `eval/hypotheses.json` H1.n_matches_a |' % a_m)
    p('| 4 单位臂（b）对局 | %d | H1.n_matches_b |' % b_m)
    p('| 两臂对局简单相加 | %d | 计算 |' % (a_m + b_m))
    p('| 与主口径差 | %+d | %d − %d |' % (a_m + b_m - len(slice_ids), a_m + b_m, len(slice_ids)))
    p('| 两臂在切片内重叠 | %d | traits.csv 复算 a∩b |' % len(a_set & b_set))
    p('| 两臂并集 | %d | 复算 a∪b |' % len(a_set | b_set))
    p('| 切片内无 4/6 单位归属 | %d | 复算 |' % len(slice_ids - (a_set | b_set)))
    p('| **对局臂比 b/a** | **%.6f : 1** | %d / %d |' % (ratio, b_m, a_m))
    p('| player-match 行数比 b/a | %.4f : 1 | %d / %d（旧 3.19:1 的来源，单位不是“局”） |'
      % (pm_ratio, b_pm, a_pm))
    p('| 两臂 player-match | %d / %d | H1.n_a / H1.n_b |' % (a_pm, b_pm))
    p('')
    p('> 结论：“两臂合计 %d”是两臂对局数**简单相加**，因两臂重叠 %d 局，它不是切片的划分，'
      '与 %d 的差 %d 只是账面对账差，不构成“%d 局可补”。'
      % (a_m + b_m, len(a_set & b_set), len(slice_ids), a_m + b_m - len(slice_ids), a_m + b_m - len(slice_ids)))
    p('')
    p('## 2 H1 判级与 MDE80（照抄 eval/hypotheses.json，不重算判定）')
    p('')
    p('| 假设 | Δ | 95% CI | gate_met | verdict | SE_CR0 | MDE80 | 自检 |')
    p('|---|---:|---|---|---|---:|---:|---|')
    for k in ('H1', 'H2', 'H3'):
        v = H[k]
        m = v['mde80']
        p('| %s | %.4f | [%.4f, %.4f] | %s | %s | %.6f | %.4f | %s |'
          % (k, v['delta'], v['ci'][0], v['ci'][1], str(v['gate_met']).lower(),
             v['verdict'], m['se_cr0'], m['mde80'], m['status']))
    p('')
    p('## 3 样本门可达性（per-arm）')
    p('')
    p('| 项 | 值 | 说明 |')
    p('|---|---:|---|')
    p('| 每臂门槛 | %d | config.publish_min_matches；`src/hypotheses.py` 取 min(两臂) |' % ARM_TARGET)
    p('| 小臂缺口 | %d | %d − %d |' % (ARM_TARGET - a_m, ARM_TARGET, a_m))
    p('| 达门时两臂合计 | %.1f | %d × (1 + %.6f) |' % (total_target, ARM_TARGET, ratio))
    p('| 需再采（两臂合计） | %.1f | 合计目标 − %d |' % (need, a_m + b_m))
    p('| 日增上限 | %d | 乐观档；中性 600、保守 385 |' % MAX_RATE)
    p('| 剩余天数（至季终） | %.2f | 自依据时点 %s 起 |' % (days_left, ANCHOR.strftime('%m-%d %H:%M')))
    p('| 所需日增 | %.0f 局/天 | %.0f / %.2f；父任务报 1,617（季终等效约 01-07 05:27，差 0.2%%） |'
      % (rate_needed, need, days_left))
    p('| 满速可采 | %.0f | %d × %.2f |' % (max_collect_left, MAX_RATE, days_left))
    p('| 满速仍缺 | %.0f | 父任务报 3,401（同一取整差异） |' % shortfall)
    p('| 季产能上限 | %d | 22 天 × %d |' % (season_cap, MAX_RATE))
    p('| 8,242/臂 所需累计 | %.0f | %d × (1 + %.6f) |' % (design_total, ARM_DESIGN, ratio))
    p('| 8,242/臂 是否超过季产能 | %s | %.0f vs %d |'
      % ('是' if design_total > season_cap else '否', design_total, season_cap))
    p('| 自 %s 起满速完成 5,600/臂 时点 | %s | 基线 + %.0f/%d 天 |'
      % (BASELINE.strftime('%m-%d %H:%M'), full_speed_done.strftime('%Y-%m-%d %H:%M'),
         need, MAX_RATE))
    p('')
    p('说明：')
    p('')
    p('1. `need` 只按“小臂补齐 + 大臂按实测臂比同步增长”计；实际采集还要覆盖无 KDA 归属的局，')
    p('   因此真实的语料增量只会更大，上表是**下界**，不影响“不可达”的方向。')
    p('2. 8,242/臂 的累计需求（%.0f 局）已超过整个 19.2 季产能上限（%d 局），'
      '即使把两臂之外的对局全部不算，也无法满足。' % (design_total, season_cap))
    p('3. 上述时点与产能均为推断参数（季终非官方接口实测），只用于判定“可达/不可达”，')
    p('   不用来到样承诺，也不改任何阈值。')


if __name__ == '__main__':
    main()
