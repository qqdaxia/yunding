#!/usr/bin/env python3
"""串联五层：公告 → 字段 diff → 影响映射 → 输出 schema → LLM 复核。

用法：
  python3 src/hotfix/run.py --out state/hotfix_diff_example.json
  python3 src/hotfix/run.py --provider external --out /tmp/out.json
"""
import argparse
import collections
import datetime
import json
import os
import sys

try:
    from . import extract, impact, llm_review, sources
except ImportError:  # 直接以脚本方式运行
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import extract
    import impact
    import llm_review
    import sources

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SCHEMA_VERSION = '1.0'


def run_pipeline(fixture_dir=None, provider=None, out_path=None, root=ROOT, fetched_at=None):
    root = root or ROOT
    fixture_dir = fixture_dir or os.path.join(root, 'tests', 'fixtures', 'hotfix')
    provider = provider or llm_review.get_provider('fake')

    announcements = sources.load_default_announcements(
        fixture_dir=fixture_dir, root=root, fetched_at=fetched_at)

    catalogs = {}
    candidates = []
    for ann in announcements:
        game = ann.get('game', 'tft')
        if game not in catalogs:
            catalogs[game] = impact.build_catalog(game=game, root=root)
        candidates.extend(extract.extract_diffs(ann, catalog=catalogs[game], root=root))

    resolver = impact.get_resolver(root)
    rule_diffs, unmapped = impact.map_diffs(candidates, resolver=resolver)
    rule_impact = impact.build_impact(rule_diffs)

    reviewed_diffs = []
    status_counts = collections.OrderedDict()
    applied_count = 0
    for diff in rule_diffs:
        reviewed, block = llm_review.review_diff(diff, provider=provider, root=root)
        reviewed['llm_review'] = block
        reviewed_diffs.append(reviewed)
        status = block.get('review_status')
        status_counts[status] = status_counts.get(status, 0) + 1
        if block.get('corrected_fields'):
            applied_count += 1

    result = {
        'schema_version': SCHEMA_VERSION,
        'generated_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'sources': announcements,
        'diffs': reviewed_diffs,
        'unmapped': unmapped,
        'impact': rule_impact,
        'llm_review': {
            'provider': getattr(provider, 'name', 'unknown'),
            'total': len(reviewed_diffs),
            'status_counts': status_counts,
            'applied_corrections': applied_count,
        },
    }

    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write('\n')
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description='hotfix 公告 diff 骨架端到端运行')
    ap.add_argument('--fixture-dir', default=None, help='公告 fixture 目录')
    ap.add_argument('--out', default=os.path.join(ROOT, 'state', 'hotfix_diff_example.json'))
    ap.add_argument('--provider', default='fake', choices=['fake', 'external'])
    ap.add_argument('--fetched-at', default=None, help='固定 fetched_at（可选，便于复现）')
    args = ap.parse_args(argv)
    provider = llm_review.get_provider(args.provider)
    result = run_pipeline(fixture_dir=args.fixture_dir, provider=provider,
                          out_path=args.out, root=ROOT, fetched_at=args.fetched_at)
    print('sources=%d diffs=%d unmapped=%d units=%d traits=%d items=%d -> %s' % (
        len(result['sources']), len(result['diffs']), len(result['unmapped']),
        len(result['impact']['units']), len(result['impact']['traits']),
        len(result['impact']['items']), args.out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
