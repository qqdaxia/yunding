"""两条产品线统一入口，标明每份材料的证据等级与数据平台。"""
import json, os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
R = os.path.join(ROOT, 'reports')
M = json.load(open(os.path.join(ROOT, 'eval', 'metrics.json'), encoding='utf-8'))
V = json.load(open(os.path.join(ROOT, 'eval', 'verdict.json'), encoding='utf-8'))
n = M.get('gates', {}).get('G0_single_patch', {}).get('n_in_slice', 0)
patch = M.get('gates', {}).get('G0_single_patch', {}).get('patch', '?')
verdict = M.get('verdict', 'exploratory_only')

html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>云顶与金铲铲 · 数据入口</title>
<style>body{{font-family:-apple-system,"PingFang SC",sans-serif;max-width:860px;margin:28px auto;line-height:1.8;color:#1a1a1a;padding:0 16px}}
h1{{font-size:22px}}h2{{font-size:17px;margin-top:26px}}a{{color:#2b6cb0;text-decoration:none}}
.tag{{display:inline-block;font-size:12px;padding:1px 7px;border-radius:9px;margin-right:6px}}
.t1{{background:#e6f4ea;color:#1e6b3a}}.t2{{background:#e8f0fe;color:#1a4b9c}}.t3{{background:#fff4e5;color:#8a5200}}.t4{{background:#fdecea;color:#8a1c14}}
.src{{display:inline-block;font-size:12px;padding:1px 7px;border-radius:9px;margin-right:6px;background:#eef2f7;color:#33475b}}
li{{margin:6px 0}}.note{{background:#f7f7f7;padding:10px 14px;font-size:13px;color:#555}}
.warn{{background:#fff4e5;border-left:3px solid #e08a00;padding:9px 12px;font-size:13px}}</style></head><body>
<p class="warn"><b>T0–T3 是强度分级，不是时间</b>：T0 成型无敌、T1 很强、T2 能用、T3 勉强能玩；证据等级另算（实测 / 官方快照 / 机制推演 / 经验）。</p>
<h1>云顶与金铲铲 · 数据入口</h1>
<div class="note">两条产品线独立，表不互用、结论不互证。标签表示证据等级：实测统计 / 官方快照 / 社区静态 / 单一来源描述。</div>

<h2>云顶之弈 · 逐局 {patch} / 国服聚合 {patch}</h2>
<ul>
<li><span class="tag t1">实测统计</span><span class="src">韩服 kr 逐局</span><a href="index.html">主报告</a>：单 patch 切片 {n} 局（{patch}），判级 {verdict}；样本与 patch 两道门都过才允许统计结论。</li>
<li><span class="tag t2">官方快照</span><span class="src">国服聚合</span><a href="quick.html">当日快报</a>：英雄/羁绊/装备/三件套/阵容，只作热度参考，不做统计推断。</li>
<li><span class="tag t2">官方快照</span><span class="src">国服聚合</span><a href="lineups.html">官方阵容库</a>：按官方 S–C 档位排序，只给档位与占比，不给名次。</li>
<li><span class="tag t3">编辑内容</span><span class="src">国服静态库</span><a href="lineups_detail.html">阵容详情</a>：32 套官方攻略，含成型等级、搜牌节奏、装备与站位原文摘要。</li>
<li><span class="tag t3">机制推演</span><span class="src">模型</span><a href="item_scores.html">单件装备结构分</a>：135 件装备有 {patch} 数值，只留 core/component；<b>不是胜率也不是推荐</b>，只用于排查明显不合理。</li>
<li><span class="tag t3">社区静态</span><a href="set19-stats.html">棋子属性</a>：94 个棋子，页面最后编辑早于 {patch}，数值待抽检。</li>
<li><span class="tag t3">经验规则</span><a href="guide.html">白话攻略</a>：八套阵容，不承诺胜率。</li>
<li><span class="tag t3">决策层攻略</span><a href="decision_guide.html">{patch} 决策层攻略</a>：机制句附技能文本或补丁原句；正文数字只保留四类：等级、金币、人口、星级（「三件套」是装备体系固定术语，不按件数计入）。</li>
<li><span class="tag t3">机制推演</span><a href="mechanics.html">机制库</a>：99 条（85 条 confirmed），每条带来源链接与访问日期。</li>
<li><span class="tag t3">经验规则</span><a href="rules.html">规则库</a>：98 条（confirmed 83 / conditional 12 / unconfirmed 3）。</li>
</ul>
<div class="note"><b>两条数据的边界</b>：逐局统计只有韩服（platform=kr，Challenger/Grandmaster/Master）；国服只有聚合榜，没有逐局、没有玩家维度。两边样本不重叠、口径不同源，禁止混算；本页每份材料都标了平台。</div>

<h2>金铲铲之战</h2>
<ul>
<li><span class="tag t3">机制闭合</span><a href="jjc_v0.html">推荐层 F0–F3 · v1.3</a>：19.19.3，官方 44 套中 34 套通过完整性门（F0 1 / F1 12 / F2 14 / F3 7；34=24+10，44=34+10）；<b>机制闭合·非强度榜</b>，无逐局验证，只覆盖官方 44 套。</li>
<li><span class="tag t4">旧快照</span><a href="jjc.html">数据快照</a>：19.19 时代旧版，已过期，只作历史对照。</li>
</ul>

<h2>数据质量</h2>
<ul>
<li><span class="tag t4">校验</span><a href="quality.html">质量页</a>：快照校验、评估门禁、隔离项、账本一页看完。</li>
<li><span class="tag t4">校验</span><a href="deviations.html">偏差登记</a>：已发现并修正的口径偏差，逐条给证据与状态。</li>
<li><span class="tag t4">运维</span><a href="collect.html">采集进度</a>：{patch} 已入库、缺口、完整日速率与 ETA。</li>
</ul>
<div class="note">已知缺口：逐局与 lobby 级数据缺失，克制、站位、对位只能机制推演；强化数据在 match-v1 断供；金铲铲官方统计需作者权限；国服无逐局接口。</div>
</body></html>"""
open(os.path.join(R, 'portal.html'), 'w', encoding='utf-8').write(html)
print('portal', len(html), 'bytes; n', n, verdict)
