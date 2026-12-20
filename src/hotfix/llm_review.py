#!/usr/bin/env python3
"""第 5 层：大模型复核（纠错与评估，不直接抽数值）。

输入：规则层候选 diff + 公告原句 + 实体键。
输出 JSON：review_status / corrected_fields / rationale / evidence_quote / disagreements。

约束：
- corrected_fields 只允许改 entity_key / field / confidence / parse_status；
  before/after 不允许模型改，且必须能在原句中找到依据（原句子串或明确数字）。
- 模型与规则不一致时并列写入 disagreements，不静默覆盖；无原句依据的纠正拒收并回退规则值。
- 输出先过 JSON schema；entity_key 必须命中 dim；不合法直接 llm_review=invalid。
- provider 可替换：FakeProvider 用于测试；真实 provider 留空实现，标 not_configured。
"""
import copy
import os
import re

try:
    from . import impact
except ImportError:  # 直接以脚本方式运行
    import impact

ALLOWED_CORRECTION_FIELDS = ('entity_key', 'field', 'confidence', 'parse_status')
RULE_FIELDS = ('entity_key', 'field', 'confidence', 'parse_status')

PROVIDER_OUTPUT_SCHEMA = {
    'type': 'object',
    'required': ['review_status', 'corrected_fields', 'rationale', 'evidence_quote', 'disagreements'],
    'additionalProperties': False,
    'properties': {
        'review_status': {'type': 'string', 'enum': ['ok', 'correction', 'no_change', 'not_configured']},
        'corrected_fields': {
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                'entity_key': {'type': 'string'},
                'field': {'type': 'string'},
                'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
                'parse_status': {'type': 'string', 'enum': ['parsed', 'unparsed']},
            },
        },
        'rationale': {'type': 'string'},
        'evidence_quote': {'type': 'string'},
        'disagreements': {'type': 'array', 'items': {'type': 'object'}},
    },
}

FINAL_REVIEW_SCHEMA = {
    'type': 'object',
    'required': ['provider', 'review_status', 'corrected_fields', 'rationale',
                 'evidence_quote', 'disagreements', 'rejected_corrections',
                 'rule_values', 'validation_errors'],
    'properties': {
        'provider': {'type': 'string'},
        'review_status': {
            'type': 'string',
            'enum': ['accepted', 'partial', 'rejected', 'no_change', 'invalid', 'not_configured'],
        },
        'corrected_fields': {'type': 'object'},
        'rationale': {'type': 'string'},
        'evidence_quote': {'type': 'string'},
        'disagreements': {'type': 'array'},
        'rejected_corrections': {'type': 'array'},
        'rule_values': {'type': 'object'},
        'validation_errors': {'type': 'array'},
    },
}


def _type_ok(value, expected):
    if expected == 'object':
        return isinstance(value, dict)
    if expected == 'array':
        return isinstance(value, list)
    if expected == 'string':
        return isinstance(value, str)
    if expected == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == 'boolean':
        return isinstance(value, bool)
    if expected == 'null':
        return value is None
    return True


def validate_schema(instance, schema, path='$'):
    """轻量 JSON Schema 校验（支持 type/required/properties/additionalProperties/enum/items）。"""
    errors = []
    expected = schema.get('type')
    if expected and not _type_ok(instance, expected):
        return ['%s: expected %s, got %s' % (path, expected, type(instance).__name__)]
    if 'enum' in schema and instance not in schema['enum']:
        errors.append('%s: %r not in enum %r' % (path, instance, schema['enum']))
    if isinstance(instance, dict):
        for key in schema.get('required', []):
            if key not in instance:
                errors.append('%s: missing required key %r' % (path, key))
        props = schema.get('properties', {})
        additional = schema.get('additionalProperties', True)
        for key, value in instance.items():
            if key in props:
                errors.extend(validate_schema(value, props[key], '%s.%s' % (path, key)))
            elif additional is False:
                errors.append('%s: additional property %r not allowed' % (path, key))
    if isinstance(instance, list) and 'items' in schema:
        for i, item in enumerate(instance):
            errors.extend(validate_schema(item, schema['items'], '%s[%d]' % (path, i)))
    return errors


def _norm(text):
    return impact.norm(text)


def grounded_in_quote(value, quote):
    """before/after 必须是原句子串，或原句里明确出现的数字。"""
    if value is None:
        return True
    v = str(value).strip()
    if not v:
        return False
    q = quote or ''
    if v in q:
        return True
    if _norm(v) and _norm(v) in _norm(q):
        return True
    if re.fullmatch(r'-?\d+(?:\.\d+)?%?', v):
        nums = set(re.findall(r'-?\d+(?:\.\d+)?%?', q))
        if v in nums:
            return True
        if v.rstrip('%') in {n.rstrip('%') for n in nums}:
            return True
    if '/' in v:
        parts = [p for p in v.split('/') if p]
        if parts and all(grounded_in_quote(p, q) for p in parts):
            return True
    return False


class FakeProvider:
    """测试用可替换 provider：返回预设 JSON（dict / list / callable）。"""
    name = 'fake'

    def __init__(self, response=None):
        self._response = response

    def review(self, payload):
        r = self._response
        if callable(r):
            return r(payload)
        if isinstance(r, list):
            if not r:
                r = None
            else:
                r = r.pop(0)
        if isinstance(r, dict):
            return copy.deepcopy(r)
        return {
            'review_status': 'no_change',
            'corrected_fields': {},
            'rationale': 'fake provider: no correction',
            'evidence_quote': '',
            'disagreements': [],
        }


class ExternalProvider:
    """真实 provider 留空实现：不接真实 API、不依赖 key，统一返回 not_configured。"""
    name = 'external'

    def __init__(self, endpoint=None, api_key=None):
        self.endpoint = endpoint or os.environ.get('HOTFIX_LLM_ENDPOINT')
        self.api_key = api_key or os.environ.get('HOTFIX_LLM_API_KEY')

    def review(self, payload):
        return {
            'review_status': 'not_configured',
            'corrected_fields': {},
            'rationale': 'real provider 留空实现（not_configured）；请注入 FakeProvider 或后续实现',
            'evidence_quote': '',
            'disagreements': [],
        }


def get_provider(name='fake', **kwargs):
    if name == 'fake':
        return FakeProvider(**kwargs)
    if name in ('external', 'real', 'not_configured'):
        return ExternalProvider(**kwargs)
    raise ValueError('unknown provider: %r' % name)


def _rule_values(diff):
    return {k: diff.get(k) for k in RULE_FIELDS}


def _base_block(provider_name, diff, status, corrected_fields, rationale,
                evidence_quote, disagreements, rejected, errors):
    return {
        'provider': provider_name,
        'review_status': status,
        'corrected_fields': corrected_fields,
        'rationale': rationale,
        'evidence_quote': evidence_quote,
        'disagreements': disagreements,
        'rejected_corrections': rejected,
        'rule_values': _rule_values(diff),
        'validation_errors': errors,
    }


def review_diff(diff, provider=None, root=None):
    """复核单条候选 diff，返回 (reviewed_diff, llm_review_block)。"""
    provider = provider or FakeProvider()
    root = root or impact.ROOT
    source_quote = diff.get('source_quote') or ''
    rule_values = _rule_values(diff)
    payload = {
        'diff': copy.deepcopy(diff),
        'source_quote': source_quote,
        'entity_key': diff.get('entity_key'),
        'allowed_fields': list(ALLOWED_CORRECTION_FIELDS),
    }

    try:
        raw = provider.review(copy.deepcopy(payload))
    except Exception as exc:  # provider 异常按 invalid 处理，回退规则值
        block = _base_block(
            getattr(provider, 'name', 'unknown'), diff, 'invalid', {}, 'provider error: %s' % exc,
            '', [], [{'reason': 'provider_error', 'detail': str(exc)}], ['provider_error'])
        return copy.deepcopy(diff), block

    if not isinstance(raw, dict):
        raw = {}

    raw_corrected = raw.get('corrected_fields')
    rejected = []
    if isinstance(raw_corrected, dict):
        for key, val in raw_corrected.items():
            if key not in ALLOWED_CORRECTION_FIELDS:
                reasons = ['field_not_allowed']
                if key in ('before', 'after') and not grounded_in_quote(val, source_quote):
                    reasons.append('evidence_not_found')
                rejected.append({'field': key, 'proposed_value': val, 'reasons': reasons})

    schema_errors = validate_schema(raw, PROVIDER_OUTPUT_SCHEMA)
    if schema_errors:
        disagreements = list(raw.get('disagreements') or []) if isinstance(raw.get('disagreements'), list) else []
        block = _base_block(
            getattr(provider, 'name', 'unknown'), diff, 'invalid', {},
            'schema validation failed', raw.get('evidence_quote') if isinstance(raw.get('evidence_quote'), str) else '',
            disagreements, rejected or [{'reason': 'schema_invalid', 'errors': schema_errors}],
            schema_errors)
        return copy.deepcopy(diff), block

    if raw.get('review_status') == 'not_configured':
        block = _base_block(
            getattr(provider, 'name', 'unknown'), diff, 'not_configured', {},
            raw.get('rationale', ''), raw.get('evidence_quote', ''),
            list(raw.get('disagreements') or []), [], [])
        return copy.deepcopy(diff), block

    evidence_quote = raw.get('evidence_quote', '')
    errors = []
    if evidence_quote and _norm(evidence_quote) not in _norm(source_quote):
        errors.append('evidence_quote not found in source_quote')
    if not grounded_in_quote(diff.get('before'), source_quote):
        errors.append('before not grounded in source_quote')
    if not grounded_in_quote(diff.get('after'), source_quote):
        errors.append('after not grounded in source_quote')
    if errors:
        block = _base_block(
            getattr(provider, 'name', 'unknown'), diff, 'invalid', {}, 'grounding validation failed',
            evidence_quote, list(raw.get('disagreements') or []), rejected, errors)
        return copy.deepcopy(diff), block

    reviewed = copy.deepcopy(diff)
    applied = {}
    disagreements = list(raw.get('disagreements') or [])
    corrected = raw.get('corrected_fields') or {}

    for field in ALLOWED_CORRECTION_FIELDS:
        if field not in corrected:
            continue
        new_value = corrected[field]
        old_value = rule_values.get(field)
        if new_value == old_value:
            continue
        if field == 'entity_key':
            if not impact.entity_exists(new_value, root=root):
                errors.append('entity_key not found in dim: %r' % new_value)
                disagreements.append({
                    'field': field, 'rule_value': old_value, 'model_value': new_value,
                    'resolution': 'rejected', 'reason': 'entity_key_not_in_dim',
                })
                rejected.append({'field': field, 'proposed_value': new_value,
                                 'reasons': ['entity_key_not_in_dim']})
                continue
        if field == 'field' and (not isinstance(new_value, str) or not new_value.strip()):
            errors.append('field correction is empty')
            rejected.append({'field': field, 'proposed_value': new_value,
                             'reasons': ['empty_field']})
            continue
        if field == 'parse_status' and new_value == 'parsed':
            if reviewed.get('before') is None or reviewed.get('after') is None:
                rejected.append({'field': field, 'proposed_value': new_value,
                                 'reasons': ['no_values_for_parsed']})
                disagreements.append({
                    'field': field, 'rule_value': old_value, 'model_value': new_value,
                    'resolution': 'rejected', 'reason': 'no_values_for_parsed',
                })
                continue
        applied[field] = new_value
        reviewed[field] = new_value
        disagreements.append({
            'field': field, 'rule_value': old_value, 'model_value': new_value,
            'resolution': 'accepted', 'reason': 'model correction with grounded evidence',
        })

    if errors:
        # entity_key 不合法等：整条标 invalid，回退规则值
        block = _base_block(
            getattr(provider, 'name', 'unknown'), diff, 'invalid', {}, 'entity_key validation failed',
            evidence_quote, disagreements, rejected, errors)
        return copy.deepcopy(diff), block

    if applied and rejected:
        status = 'partial'
    elif applied:
        status = 'accepted'
    elif rejected:
        status = 'rejected'
    else:
        status = 'no_change'

    rationale = raw.get('rationale', '')
    block = _base_block(
        getattr(provider, 'name', 'unknown'), diff, status, applied, rationale,
        evidence_quote, disagreements, rejected, [])
    return reviewed, block


if __name__ == '__main__':
    sample = {
        'entity_key': 'tft:u:100590',
        'field': 'ability.damage',
        'before': '280/330/400/470',
        'after': '300/350/420/500',
        'confidence': 'medium',
        'parse_status': 'parsed',
        'source_quote': 'Elise: Cocoon damage increased from 280/330/400/470 to 300/350/420/500.',
    }
    fake = FakeProvider({
        'review_status': 'correction',
        'corrected_fields': {'confidence': 'high'},
        'rationale': 'explicit from/to in quote',
        'evidence_quote': sample['source_quote'],
        'disagreements': [],
    })
    reviewed, block = review_diff(sample, fake)
    print(block)
    print(reviewed)
