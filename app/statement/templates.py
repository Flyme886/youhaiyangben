"""Template selection and conservative, editable scaffolds from reviewed structure."""
import hashlib
import json
from pathlib import Path
from .classification import normalize, taxonomy
from .base_templates import base_template

_PATH = Path(__file__).parent / 'knowledge' / 'templates.json'


def library():
    raw = _PATH.read_bytes()
    data = json.loads(raw)
    data['version'] = hashlib.sha256(raw + Path(__file__).with_name('base_templates.py').read_bytes()).hexdigest()[:16]
    return data


def candidates(text, classification):
    kb = taxonomy()
    if classification.get('taxonomy_version') != kb['version']:
        raise ValueError('分类知识库已更新，请重新分类')
    c = normalize(classification, text, kb)
    lib = library()
    result = dict(template_version=lib['version'], candidates=[], modules=[], questions=c['questions'])
    if not c['primary']:
        return dict(result, status='needs_info', message='请先补充事件信息以确定大类。')
    category = next(x for x in kb['categories'] if x['code']==c['primary']['code'])
    base = base_template(category, c['fact_stage'], c['doc_purpose'])
    result['candidates'].append({k:v for k,v in base.items() if k!='paragraphs'})
    result['recommended_template_id'] = base['template_id']
    if not c['fact_stage']:
        result['questions'] = result['questions'] + ['当前哪些事实已经核实？可先使用基础模板，结论部分暂不填写。']
    # Cross-categories are context, not permission to replace the main event template.
    for t in lib['templates']:
        if c['primary']['code'] not in t['event_categories'] or c['fact_stage'] not in t['fact_stages'] or c['doc_purpose'] not in t['doc_purposes']:
            continue
        item = {k:t[k] for k in ('template_id','name','kind','applicable_when','not_applicable_when','response_focus','source_ids','gaps')}
        item['kind'] = 'specialized_template' if t['kind']=='template' else t['kind']
        item['match_reason'] = f"{c['primary']['name']} · {c['fact_stage_label']} · {c['doc_purpose']}；具体适用条件仍需核对"
        result['candidates' if t['kind']=='template' else 'modules'].append(item)
    return dict(result, status='candidates', message='优先使用大类基础模板；专题模板用于细化，未匹配小类也可继续。')


def scaffold(text, classification, template_id):
    matches = candidates(text, classification)
    if template_id not in {t['template_id'] for t in matches['candidates']}:
        raise ValueError('模板不适用于当前分类、阶段或用途，请重新选择')
    if template_id.startswith('BASE-'):
        category = next(x for x in taxonomy()['categories'] if x['code']==classification['primary']['code'])
        t = base_template(category, classification.get('fact_stage'), classification.get('doc_purpose'))
    else:
        t = next(t for t in library()['templates'] if t['template_id']==template_id)
    paragraphs = []
    for index, p in enumerate(t['paragraphs']):
        # No historical example or model-invented action is copied into a new event.
        missing = p.get('required_facts', [])
        paragraphs.append(dict(id=f'{template_id}:{index+1}', module_id=p['module_id'], name=p['name'],
            necessity=p['necessity'], condition=p['necessity_reason'], purpose=p['purpose'],
            required_facts=missing, missing_handling=p.get('missing_handling'),
            text='【待补充：' + p['name'] + '；' + '；'.join(missing) + '】'))
    return dict(template_id=template_id, template_name=t['name'], template_version=matches['template_version'],
                status='scaffold', paragraphs=paragraphs, source_ids=t['source_ids'],
                title='【填写标题】', signature='', date='',
                message='已生成结构草稿。请按实际情况填写；条件段落不适用时留空或删除。尚未自动填充事实，也未核对原 PDF。')
