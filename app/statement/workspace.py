"""Eight-category document-first editor. Model proposes; exact-span validation controls edits."""
import hashlib
import json
import os
import re
from pathlib import Path

from .check_statement import check, RULES
from .editor_profiles import profiles, model_profiles, render_profile, PROFILE_PATH

RULE_IDS = {r['id'] for r in RULES['rules']}

def rule_issues(text):
    if not text.strip():
        return []
    result = []
    for f in check(text):
        if f['id'] in ('B2','B2s') and not re.search(r'举报|处分|认定|调查|核查|责任|不实|谣言', text):
            continue
        # Draft placeholders are already actionable in the editor.
        if '【' in text and f['id'] in ('A2','B1'):
            continue
        result.append({'id':'rule-'+f['id'], 'rule_id':f['id'], 'kind':'question',
                       'title':f['name'], 'before':'', 'after':'',
                       'reason':'初步检查：'+f['evidence'], 'question':f['fix'],
                       'evidence':[], 'provisional':True})
    return result


def temporal_tokens(text):
    text = re.sub(r'【[^】]*】', '', text)
    return set(re.findall(r'(?:\d{4}年)?\d{1,2}月\d{1,2}日|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[:：]\d{2}|\d{1,2}时(?:\d{1,2}分)?', text))

def supported_times(text, pool):
    return all(t in pool for t in temporal_tokens(text))

GUIDE = Path(__file__).with_name('knowledge') / 'editor_common.txt'


def call_model(payload):
    payload = dict(payload)
    payload['category_profiles'] = model_profiles()
    payload['rule_signals'] = rule_issues(payload.get('document') or payload.get('material',''))
    payload['review_dimensions'] = [{k:r.get(k) for k in ('id','name')} for r in RULES['rules']]
    from openai import OpenAI
    key = os.getenv('DEEPSEEK_API_KEY', '')
    if not key:
        raise RuntimeError('model unavailable')
    guide = GUIDE.read_text()
    if payload['action'] == 'prepare':
        guide += '\n本次仅为prepare：必须输出category、category_evidence、original、fills、message。fills为[{slot:模板body中括号内的名称,value:从用户材料逐字连续摘取的内容}]。程序按body组装正文，不接收自由生成document。值必须逐字连续摘取，不转述，不补写；已知信息尽量填入对应空位，未知项不输出。发布单位不是事件中的任何主体，未明确落款不能填。original只有用户确实粘贴完整声明时才摘取，事件描述不是原稿。暂不输出issues或coverage，后续另行检查正文。'
    with OpenAI(api_key=key, base_url=os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com'), timeout=70, max_retries=0) as client:
        response = client.chat.completions.create(
            model=os.getenv('DEEPSEEK_MODEL', 'deepseek-chat'), temperature=0, max_tokens=12000,
            extra_body={'thinking': {'type': 'disabled'}} if 'deepseek' in os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com') else {},
            response_format={'type': 'json_object'},
            messages=[{'role': 'system', 'content': guide},
                      {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}])
    return json.loads(response.choices[0].message.content)


def normalize(data, payload):
    material = payload['material']
    current = payload.get('document', '')
    original = '' if payload['action'] == 'check' else data.get('original', '')
    if not isinstance(original, str) or (original and original not in material):
        raise ValueError('original not verbatim')
    category = data.get('category')
    if category not in (*profiles(), 'other', 'unknown'):
        raise ValueError('invalid category')
    # Check never replaces the document. Existing drafts are preserved byte for byte.
    document = current if payload['action'] == 'check' else original
    if not isinstance(document, str) or len(document) > 20000:
        raise ValueError('invalid document')
    if category not in profiles() and not current and not original:
        document = ''
    edits = payload.get('manual_edits', [])
    evidence_pool = material + '\n' + current + '\n' + '\n'.join(e.get('after','') for e in edits)
    if document and not current and not original and not supported_times(document, evidence_pool):
        raise ValueError('invented date or time')
    if payload['action'] == 'prepare' and category in profiles() and not original:
        document, extracted = render_profile(category, data.get('fills'), evidence_pool)
        data = dict(data, evidence=extracted)
    facts = [] if payload['action'] == 'check' else data.get('evidence', [])
    if not isinstance(facts, list) or any(not isinstance(q, str) or not q or q not in evidence_pool for q in facts):
        raise ValueError('ungrounded evidence')
    if document and not current and not original and not facts:
        raise ValueError('generated draft without evidence')
    profile = profiles().get(category)
    category_ids = {c['id'] for c in profile['checks']} if profile else set()
    classification_pool = material + '\n' + '\n'.join(e.get('after','') for e in edits)
    category_evidence = data.get('category_evidence', '')
    if isinstance(category_evidence,list):
        category_evidence = next((q for q in category_evidence if isinstance(q,str) and q.strip() and q in classification_pool), '')
    issues = []
    seen = set()
    rejected = 0
    rejection_details = []
    for item in data.get('issues', []):
        if not isinstance(item, dict):
            rejected += 1
            continue
        before, after = item.get('before', ''), item.get('after', '')
        kind = item.get('kind', 'question')
        if kind != 'question' and str(item.get('question') or '').strip():
            kind, after = 'question', ''
        if kind not in ('replace', 'insert_after', 'question'):
            rejected += 1
            continue
        if not isinstance(before, str) or not isinstance(after, str) or len(after) > 4000:
            rejected += 1
            continue
        # Anchors must identify exactly one place. A question may have no anchor.
        if before and document.count(before) != 1:
            rejection_details.append(f'建议{item.get("title","")}：before必须逐字来自当前document且唯一，不可来自其他after')
            rejected += 1
            continue
        if kind != 'question' and (not before or before == after or (kind == 'insert_after' and not after)):
            rejection_details.append(f'建议{item.get("title","")}：修改必须提供非空before原文锚点，insert_after也必须定位在正文某句之后；after不可与before相同')
            rejected += 1
            continue
        if kind != 'question' and not supported_times(after, evidence_pool):
            rejected += 1
            continue
        if kind == 'replace' and ('\n' in before or '\n' in after):
            rejection_details.append(f'建议{item.get("title","")}：replace不能跨段换行，拆成原段局部修改')
            rejected += 1
            continue
        refs = item.get('evidence', [])
        if not isinstance(refs, list) or any(not isinstance(q, str) or not q or q not in evidence_pool for q in refs):
            rejection_details.append(f'建议{item.get("title","")}：evidence必须逐字连续引用material、manual_edits或原document，不可改标点或转述')
            rejected += 1
            continue
        if kind != 'question' and not refs:
            rejection_details.append(f'建议{item.get("title","")}：可采用修改必须有逐字evidence，无依据请转question')
            rejected += 1
            continue
        rule_id = item.get('rule_id')
        if rule_id not in RULE_IDS:
            rule_id = 'B1' if kind == 'question' else 'C1'
        signature = (kind, before, after, str(item.get('question', '')))
        if signature in seen:
            continue
        seen.add(signature)
        related = [r for r in item.get('rule_ids', []) if r in RULE_IDS]
        issues.append({'category_checks':[c for c in item.get('category_checks',[]) if c in category_ids], 'rule_ids':list(set(related + [rule_id])), 'rule_id':rule_id, 'id': 'issue-' + hashlib.sha256(json.dumps([rule_id,kind,before or item.get('question','')],ensure_ascii=False).encode()).hexdigest()[:20], 'kind': kind,
                       'before': before, 'after': after if kind != 'question' else '',
                       'reason': str(item.get('reason', ''))[:600],
                       'title': str(item.get('title', '核对这一处'))[:80],
                       'question': str(item.get('question', ''))[:300], 'evidence': refs})
    # Existing problems need an explicit disposition, rather than disappearing in a new ranking.
    resolutions = data.get('resolutions', {})
    for old in payload.get('previous_issues', []):
        anchor = old.get('before', '')
        if not anchor or document.count(anchor) != 1:
            continue
        same = next((i for i in issues if i['before'] == anchor and i['rule_id'] == old.get('rule_id')), None)
        if same:
            same['id'] = old['id']
            continue
        resolution = resolutions.get(old.get('id')) if isinstance(resolutions,dict) else None
        if not isinstance(resolution,dict) or resolution.get('status') != 'resolved' or not resolution.get('reason'):
            rejected += 1
    coverage = data.get('coverage', {})
    complete = isinstance(coverage, dict) and all(coverage.get(r) in ('issue','clear','not_applicable') for r in RULE_IDS) and not rejected
    flagged = {r for i in issues for r in i['rule_ids']}
    errors = []
    if not isinstance(coverage,dict):
        coverage = {}
    for r in sorted(RULE_IDS):
        if coverage.get(r) not in ('issue','clear','not_applicable'):
            errors.append(r + ': 缺少检查结论')
        elif (coverage[r] == 'issue') != (r in flagged):
            errors.append(r + ': coverage与issues关联不一致，需补建议或更正结论')
    if rejected:
        errors.append(str(rejected) + '条建议未通过锚点/引用/时间校验')
        errors.extend(rejection_details)
    category_coverage = data.get('category_coverage', {})
    if not isinstance(category_coverage,dict):
        category_coverage = {}
    category_flags = {c for i in issues for c in i['category_checks']}
    for c in sorted(category_ids):
        if category_coverage.get(c) not in ('issue','clear','not_applicable') or (category_coverage[c] == 'issue') != (c in category_flags):
            errors.append(c + ': 类别重点尚未完成或与建议不一致')
    if profile and (not isinstance(category_evidence,str) or not category_evidence.strip() or category_evidence not in classification_pool):
        errors.append('category_evidence: 分类需逐字引用材料依据')
    complete = not errors
    remembered = []
    source_pool = material + '\n' + '\n'.join(e.get('after','') for e in edits)
    for fact in data.get('remembered', []):
        if not isinstance(fact, dict):
            continue
        label, value = fact.get('label'), fact.get('value')
        quote = fact.get('quote', '')
        if label in ('时间','涉及对象','地点','当前进展','待确认') and isinstance(value,str) and isinstance(quote,str) and quote and quote in source_pool:
            remembered.append({'label':label,'value':value[:100],'quote':quote})
    remembered = remembered[:5]
    return {'available': True, 'category': category, 'document': document,
            'category_name':profile['name'] if profile else '', 'category_evidence':category_evidence, 'category_coverage':category_coverage,
            'existing': bool(current or original), 'issues': issues,
            'remembered': remembered, 'coverage': coverage, 'complete': complete, 'review_errors':errors,
            'followup_hint': str(data.get('followup_hint', '补充此次事件的已确认进展、影响范围或后续安排。'))[:300],
            'message': str(data.get('message', ''))[:300]}


def work(payload, owner=None):
    from .review_cache import key_for, get, put
    engine = GUIDE.read_text() + PROFILE_PATH.read_text() + Path(__file__).with_name('editor_profiles.py').read_text() + json.dumps(RULES,ensure_ascii=False) + os.getenv('DEEPSEEK_MODEL','deepseek-chat') + Path(__file__).read_text() + os.getenv('DEEPSEEK_BASE_URL','https://api.deepseek.com')
    key = key_for(payload, engine)
    if owner:
        cached = get(owner,key)
        if cached:
            return cached
    try:
        raw = call_model(payload)
        result = normalize(raw, payload)
        check_payload = payload
        if payload['action'] == 'prepare' and result.get('document'):
            check_payload = dict(payload, action='check', document=result['document'], category_hint=result['category'])
            raw = call_model(check_payload)
            result = normalize(raw, check_payload)
        # One bounded repair: missing dimensions or invalid edits cannot become a passed review.
        if not result['complete']:
            retry = dict(check_payload)
            retry['previous_result_to_repair'] = raw
            retry['validation_errors'] = result['review_errors']
            retry['review_repair'] = '修复上一轮结果，不要遗漏已有问题。coverage的issue必须对应issues的rule_id或rule_ids；合并问题请列出所有涉及的rule_ids。补齐遗漏维度，确保锚点唯一、依据逐字引用。'
            result = normalize(call_model(retry), check_payload)
        result['snapshot'] = key
        if not result['complete']:
            result['message'] = '部分内容尚未核对完成，可以继续编辑或稍后重试。'
        if owner and result['complete']:
            return put(owner,key,result)
        return result
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning('Statement workspace unavailable: %s', type(exc).__name__)
        return {'available': False, 'document': payload.get('document', ''),
                'issues': [], 'message': '本次整理未完成，文字已保留，请稍后重试。'}
