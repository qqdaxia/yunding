#!/usr/bin/env python3
"""hotfix 公告 → 字段 diff → 影响映射 → LLM 复核 测试。

覆盖：
  1) 正常解析（技能倍率/蓝耗、双抗/护盾/回血、羁绊阈值、装备属性；中英文）
  2) 原句无法解析（parse_status=unparsed，保留原句，不猜数值）
  3) 实体映射不到 / 歧义不强行合并
  4) 热更无版本号按规则挂父 patch
  5) LLM 复核三例：纠正被接受且引文命中 / 改数值引文找不到拒收 / 与规则冲突并列保留
  6) 端到端 run.py 输出结构

用法：
  python3 -m pytest tests/test_hotfix_diff.py -q
  或 python3 tests/test_hotfix_diff.py
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from hotfix import extract, impact, llm_review, run, sources  # noqa: E402

FIXTURE_DIR = os.path.join(ROOT, 'tests', 'fixtures', 'hotfix')
FIXED_TS = '2026-12-20T16:00:00+08:00'

REQUIRED_DIFF_KEYS = ('source_quote', 'patch', 'entity_key', 'field',
                      'before', 'after', 'confidence', 'parse_status')


def load_ann(adapter_cls, fname):
    return adapter_cls(fixture_path=fname, fixture_dir=FIXTURE_DIR, root=ROOT).fetch(
        fetched_at=FIXED_TS)


def sample_rule_diff(confidence='medium'):
    return {
        'diff_id': 'd001',
        'source': 'official_en',
        'game': 'tft',
        'patch': 'tft:19.2',
        'hotfix': False,
        'entity_key': 'tft:u:100590',
        'entity_name': '伊莉丝',
        'entity_mention': 'Elise',
        'entity_type': 'unit',
        'field': 'ability.damage',
        'before': '280/330/400/470',
        'after': '300/350/420/500',
        'confidence': confidence,
        'parse_status': 'parsed',
        'source_quote': 'Elise: Cocoon damage increased from 280/330/400/470 to 300/350/420/500.',
    }


class TestSourcesAndExtract(unittest.TestCase):
    def test_normal_parse_four_categories(self):
        ann = load_ann(sources.OfficialENAdapter, 'tft_patch_19_2_en.txt')
        for key in ('source', 'url', 'fetched_at', 'patch_label', 'parent_patch',
                    'published_at', 'raw_text', 'html_hash'):
            self.assertIn(key, ann)
        self.assertEqual(ann['patch_label'], '19.2')
        self.assertIsNone(ann['parent_patch'])
        self.assertFalse(ann['hotfix'])
        self.assertEqual(len(ann['html_hash']), 64)

        diffs = extract.extract_diffs(ann)
        mapped, unmapped = impact.map_diffs(diffs)
        by_key = {}
        for d in mapped:
            by_key[(d['entity_mention'], d['field'])] = d
            for k in REQUIRED_DIFF_KEYS:
                self.assertIn(k, d)
            self.assertEqual(d['patch'], 'tft:19.2')

        # 1) 技能倍率 / 蓝耗
        d = by_key[('Elise', 'ability.damage')]
        self.assertEqual((d['before'], d['after']), ('280/330/400/470', '300/350/420/500'))
        self.assertEqual(d['entity_key'], 'tft:u:100590')
        self.assertEqual(d['parse_status'], 'parsed')
        self.assertEqual(d['confidence'], 'high')
        self.assertEqual(by_key[('Elise', 'mana.start')]['before'], '60')
        self.assertEqual(by_key[('Elise', 'mana.start')]['after'], '50')
        self.assertEqual(by_key[('Elise', 'mana.max')]['before'], '120')
        self.assertEqual(by_key[('Elise', 'mana.max')]['after'], '110')

        # 2) 双抗 / 护盾 / 回血
        self.assertEqual(by_key[('Zoe', 'armor')]['entity_key'], 'tft:u:100665')
        self.assertEqual(by_key[('Kennen', 'magic_resist')]['before'], '45')
        self.assertEqual(by_key[('Kayn', 'shield')]['after'], '260')
        self.assertEqual(by_key[('Kayn', 'heal')]['after'], '260')

        # 3) 羁绊阈值
        t = by_key[('主宰', 'trait.breakpoint')]
        self.assertEqual((t['before'], t['after']), ('2/4/6', '2/4/5'))
        self.assertEqual(t['entity_key'], 'tft:t:10535')

        # 4) 装备属性（Ionic Spark 走 dim_alias active）
        i = by_key[('Ionic Spark', 'item.ability_power')]
        self.assertEqual((i['before'], i['after']), ('20', '25'))
        self.assertEqual(i['entity_key'], 'tft:i:93765')
        self.assertEqual(i['mapping_rule'], 'dim_alias')
        self.assertEqual(by_key[('Ionic Spark', 'item.attack_speed')]['after'], '15%')

        # 中文公告同样可解析
        cn = load_ann(sources.OfficialCNADapter, 'tft_patch_19_2_cn.txt')
        cn_diffs = extract.extract_diffs(cn)
        cn_map, _ = impact.map_diffs(cn_diffs)
        cn_keys = {(d['entity_mention'], d['field']): d for d in cn_map}
        self.assertEqual(cn_keys[('伊莉丝', 'ability.damage')]['entity_key'], 'tft:u:100590')
        self.assertEqual(cn_keys[('伊莉丝', 'mana.start')]['after'], '50')
        self.assertEqual(cn_keys[('主宰', 'trait.breakpoint')]['entity_key'], 'tft:t:10535')
        self.assertEqual(cn_keys[('离子火花', 'item.ability_power')]['entity_key'], 'tft:i:93765')

        # 受影响清单
        imp = impact.build_impact(mapped)
        unit_keys = {u['entity_key'] for u in imp['units']}
        trait_keys = {t['entity_key'] for t in imp['traits']}
        item_keys = {i['entity_key'] for i in imp['items']}
        self.assertIn('tft:u:100590', unit_keys)
        self.assertIn('tft:t:10535', trait_keys)
        self.assertIn('tft:i:93765', item_keys)

    def test_unparsed_keeps_quote_without_guessing(self):
        ann = load_ann(sources.OfficialENAdapter, 'tft_patch_19_2_en.txt')
        diffs = extract.extract_diffs(ann)
        unparsed = [d for d in diffs if d.get('parse_status') == 'unparsed']
        self.assertEqual(len(unparsed), 1)
        d = unparsed[0]
        self.assertEqual(d['entity_mention'], 'Garen')
        self.assertEqual(d['field'], 'unknown')
        self.assertIsNone(d['before'])
        self.assertIsNone(d['after'])
        self.assertEqual(d['confidence'], 'low')
        self.assertIn('Something about his spin feels different', d['source_quote'])
        # 实体仍能映射，但不产生数值 diff
        mapped, _ = impact.map_diffs([d])
        self.assertEqual(mapped[0]['entity_key'], 'tft:u:100594')
        imp = impact.build_impact(mapped)
        self.assertEqual(imp['units'], [])

    def test_entity_unmapped_and_ambiguous_not_merged(self):
        ann = load_ann(sources.OfficialENAdapter, 'tft_patch_19_2_en.txt')
        diffs = extract.extract_diffs(ann)
        mapped, unmapped = impact.map_diffs(diffs)
        reasons = {u['entity_mention']: u['reason'] for u in unmapped}
        self.assertEqual(reasons.get('Unknown Blade'), 'not_found')
        self.assertEqual(reasons.get('Mirage Knight'), 'not_found')
        for d in mapped:
            if d['entity_mention'] in ('Unknown Blade', 'Mirage Knight'):
                self.assertIsNone(d['entity_key'])
                self.assertEqual(d['mapping_status'], 'unmapped')

        resolver = impact.get_resolver(ROOT)
        # 同名跨 etype：不猜，进 ambiguous
        amb = resolver.resolve('离子火花', etype=None, game='tft')
        self.assertEqual(amb['status'], 'unmapped')
        self.assertEqual(amb['reason'], 'ambiguous')
        self.assertEqual(set(amb['candidates']), {'tft:i:93765', 'tft:t:10532'})
        # 给出明确 etype 才解析
        self.assertEqual(resolver.resolve('离子火花', etype='item', game='tft')['entity_key'], 'tft:i:93765')
        # JJC 的 candidate 别名永不解析
        self.assertEqual(resolver.resolve('Ionic Spark', etype='item', game='jjc')['status'], 'unmapped')

    def test_hotfix_attaches_to_parent_patch(self):
        hot = load_ann(sources.OfficialENAdapter, 'tft_hotfix_19_2_en.txt')
        self.assertTrue(hot['hotfix'])
        self.assertEqual(hot['parent_patch'], '19.2')
        self.assertEqual(hot['patch_label'], '19.2-hotfix')
        diffs = extract.extract_diffs(hot)
        self.assertTrue(diffs)
        for d in diffs:
            self.assertEqual(d['patch'], 'tft:19.2')
            self.assertTrue(d['hotfix'])
        mapped, _ = impact.map_diffs(diffs)
        self.assertEqual(mapped[0]['entity_key'], 'tft:u:100590')
        self.assertEqual(mapped[0]['field'], 'ability.damage')

        jjc = load_ann(sources.ZhangMengJJCAdapter, 'jjc_hotfix_19_19_3_zh.txt')
        self.assertTrue(jjc['hotfix'])
        self.assertEqual(jjc['game'], 'jjc')
        self.assertEqual(jjc['parent_patch'], '19.19.3')
        self.assertEqual(jjc['patch_label'], '19.19.3-hotfix')
        jdiffs = extract.extract_diffs(jjc)
        self.assertEqual(jdiffs[0]['patch'], 'jjc:19.19.3')
        jmapped, _ = impact.map_diffs(jdiffs)
        self.assertEqual(jmapped[0]['entity_key'], 'jjc:u:11550')
        self.assertEqual(jmapped[0]['field'], 'armor')


class TestLLMReview(unittest.TestCase):
    def test_correction_accepted_with_evidence_quote(self):
        diff = sample_rule_diff(confidence='medium')
        provider = llm_review.FakeProvider({
            'review_status': 'correction',
            'corrected_fields': {'confidence': 'high'},
            'rationale': '原句有明确 from/to，置信度应为 high',
            'evidence_quote': diff['source_quote'],
            'disagreements': [],
        })
        reviewed, block = llm_review.review_diff(diff, provider, root=ROOT)
        self.assertEqual(block['review_status'], 'accepted')
        self.assertEqual(block['corrected_fields'], {'confidence': 'high'})
        self.assertEqual(reviewed['confidence'], 'high')
        self.assertEqual(block['rule_values']['confidence'], 'medium')
        self.assertIn(block['evidence_quote'], diff['source_quote'])
        self.assertEqual(len(block['disagreements']), 1)
        self.assertEqual(block['disagreements'][0]['rule_value'], 'medium')
        self.assertEqual(block['disagreements'][0]['model_value'], 'high')
        self.assertEqual(block['disagreements'][0]['resolution'], 'accepted')

    def test_value_change_without_evidence_rejected(self):
        diff = sample_rule_diff()
        provider = llm_review.FakeProvider({
            'review_status': 'correction',
            'corrected_fields': {'before': '999', 'after': '1000'},
            'rationale': '模型试图改数值',
            'evidence_quote': 'Elise: Cocoon damage increased',
            'disagreements': [],
        })
        reviewed, block = llm_review.review_diff(diff, provider, root=ROOT)
        # 越权改 before/after 且引文找不到 999/1000：拒收、回退规则值
        self.assertIn(block['review_status'], ('rejected', 'invalid'))
        self.assertEqual(reviewed['before'], '280/330/400/470')
        self.assertEqual(reviewed['after'], '300/350/420/500')
        self.assertEqual(block['corrected_fields'], {})
        reasons = set()
        for r in block['rejected_corrections']:
            reasons.update(r.get('reasons') or [])
        self.assertIn('field_not_allowed', reasons)
        self.assertIn('evidence_not_found', reasons)

    def test_conflict_with_rule_kept_side_by_side(self):
        diff = sample_rule_diff(confidence='medium')
        provider = llm_review.FakeProvider({
            'review_status': 'correction',
            'corrected_fields': {'confidence': 'high'},
            'rationale': '规则给 medium，模型认为 high',
            'evidence_quote': diff['source_quote'],
            'disagreements': [],
        })
        reviewed, block = llm_review.review_diff(diff, provider, root=ROOT)
        self.assertEqual(block['review_status'], 'accepted')
        self.assertEqual(reviewed['confidence'], 'high')
        self.assertEqual(block['rule_values']['confidence'], 'medium')
        d = block['disagreements'][0]
        self.assertEqual((d['field'], d['rule_value'], d['model_value']),
                         ('confidence', 'medium', 'high'))
        self.assertEqual(d['resolution'], 'accepted')

    def test_invalid_entity_key_and_not_configured(self):
        diff = sample_rule_diff()
        bad = llm_review.FakeProvider({
            'review_status': 'correction',
            'corrected_fields': {'entity_key': 'tft:u:999999'},
            'rationale': 'bad key',
            'evidence_quote': diff['source_quote'],
            'disagreements': [],
        })
        reviewed, block = llm_review.review_diff(diff, bad, root=ROOT)
        self.assertEqual(block['review_status'], 'invalid')
        self.assertEqual(reviewed['entity_key'], 'tft:u:100590')
        self.assertTrue(any('not found in dim' in e for e in block['validation_errors']))  # noqa: E501

        reviewed2, block2 = llm_review.review_diff(diff, llm_review.ExternalProvider(), root=ROOT)
        self.assertEqual(block2['review_status'], 'not_configured')
        self.assertEqual(reviewed2, diff)


class TestEndToEnd(unittest.TestCase):
    def test_run_pipeline_structure(self):
        result = run.run_pipeline(provider=llm_review.FakeProvider(), root=ROOT)
        self.assertEqual(result['schema_version'], '1.0')
        self.assertEqual(len(result['sources']), 4)
        self.assertGreater(len(result['diffs']), 0)
        self.assertGreaterEqual(len(result['unmapped']), 2)
        self.assertIn('units', result['impact'])
        self.assertIn('traits', result['impact'])
        self.assertIn('items', result['impact'])
        self.assertTrue(result['impact']['units'])
        self.assertTrue(result['impact']['traits'])
        self.assertTrue(result['impact']['items'])
        for d in result['diffs']:
            for key in REQUIRED_DIFF_KEYS:
                self.assertIn(key, d)
            self.assertIn('llm_review', d)
            self.assertIn('review_status', d['llm_review'])
        self.assertEqual(result['llm_review']['total'], len(result['diffs']))
        # 示例可 JSON 序列化
        json.dumps(result, ensure_ascii=False)


if __name__ == '__main__':
    unittest.main(verbosity=2)
