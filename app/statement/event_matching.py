"""Conservative, evidence-dated SJTU candidates from two independent sources."""
import hashlib
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import httpx
from fastapi import HTTPException
from .intake import event_request

SCHOOL = re.compile(r'上海交(?:通大)?学|上海交通大学|上海交大|\bSJTU\b', re.I)
DATE = re.compile(r'(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})日?')
ACTION = re.compile(r'发生|发布|通报|举报|回应|调查|复核|发现|启动|整改|决定|公布')
GENERIC = {'事件','相关','声明','通报','最近','情况','学校','大学','同学','有同','反映','需要','时间','发生','原因','具体','尚未','核实','说明','提供','草稿','不要','编造','调查','结论','背景','材料'}

def today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date()

def terms(text):
    text = SCHOOL.sub('', text.lower())
    return (set(re.findall(r'[a-z0-9]{3,}', text)) | {s[i:i+2] for s in re.findall(r'[\u4e00-\u9fff]+', text) for i in range(len(s)-1)}) - GENERIC

def related(query, corpus):
    words = terms(query)
    hits = words & terms(corpus)
    # Two overlapping bigrams alone are weak evidence in a long mixed input.
    return len(hits) >= 2 and len(hits) / max(1, len(words)) >= .3

def qualify(row, query, now):
    corpus = str(row.get('title') or '') + '。' + str(row.get('summary') or '')
    if not SCHOOL.search(corpus) and not (row['origin']=='yujian' and row.get('school_confirmed')):
        return None
    hits = sorted(terms(query) & terms(corpus))
    if not related(query, corpus):
        return None
    evidence = []
    for sentence in re.split(r'[。！？\n]', corpus):
        if not ACTION.search(sentence) or re.search(r'回顾|转载|往年|去年|旧闻', sentence):
            continue
        for m in DATE.finditer(sentence):
            try:
                day = datetime(*map(int, m.groups())).date()
            except ValueError:
                continue
            if 0 <= (now-day).days < 30:
                evidence.append((day, sentence.strip()))
    date_kind = '事件日期线索'
    if not evidence and row['origin']=='yujian':
        for src in row.get('sources',[]):
            if src.get('source') != 'shuiyuan' or not src.get('is_sjtu_related'):
                continue
            try:
                published = datetime.fromisoformat(str(src.get('published_at','')).replace('Z','+00:00')).date()
            except ValueError:
                continue
            if 0 <= (now-published).days < 30 and not re.search(r'回顾|转载|往年|去年|旧闻', str(src.get('title',''))):
                evidence.append((published,'校内原帖发布时间：'+str(src['published_at'])+'；事件发生时间待确认'))
        date_kind = '近期发布线索，事件时间待确认'
    if not evidence:
        return None
    day, quote = max(evidence)
    source = row['origin']
    return {'id':source+':'+str(row['id']), 'title':row['title'], 'summary':row.get('summary',''),
        'date_kind':date_kind, 'event_date':day.isoformat(), 'date_evidence':quote, 'reason':'上海交通大学；近30天有日期的事件线索；共同词项：'+'、'.join(hits[:8]),
        'score':len(hits), 'origins':[source], 'source_label':'舆见事件库' if source=='yujian' else '网络信息',
        'sources':row.get('sources',[]), 'captured_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'notice':'候选依据为材料中的日期与表述，仍需确认是否同一事件及是否为实质新进展。'}

def yujian_rows(query):
    rows=event_request('/api/events')
    if not isinstance(rows,list): raise HTTPException(502,'舆见列表格式不兼容')
    selected=[r for r in rows if isinstance(r,dict) and type(r.get('id')) is int and related(query,str(r.get('title',''))+' '+str(r.get('summary','')))]
    result=[]
    selected=sorted(selected,key=lambda r:len(terms(query) & terms(str(r.get('title',''))+' '+str(r.get('summary','')))),reverse=True)[:5]
    with ThreadPoolExecutor(max_workers=5) as pool:
        details=list(pool.map(lambda r:event_request('/api/events/'+str(r['id'])),selected))
    for row,detail in zip(selected,details):
        if not isinstance(detail,dict) or detail.get('id') != row['id']:
            continue
        sources=[{k:x.get(k,'') for k in ('title','content_text','source','url','published_at','is_sjtu_related','review_mode')} for x in detail.get('contents',[]) if isinstance(x,dict)]
        result.append(dict(row,origin='yujian',school_confirmed=any(x.get('source')=='shuiyuan' and x.get('is_sjtu_related')==1 for x in sources),sources=sources,summary=str(row.get('summary') or '')+'\n'+'\n'.join(str(x.get('content_text') or '') for x in sources)[:12000]))
    return result

def web_rows(query):
    key=os.getenv('TAVILY_API_KEY','')
    if not key: raise HTTPException(503,'网络检索尚未配置')
    with httpx.Client(timeout=20) as client:
        response=client.post('https://api.tavily.com/search',headers={'Authorization':'Bearer '+key},json={
            'query':'上海交通大学 '+query[:300], 'start_date':(today()-timedelta(days=29)).isoformat(), 'max_results':10,
            'include_answer':False, 'include_raw_content':False})
        response.raise_for_status()
        results=response.json()['results']
    rows=[]
    for r in results:
        url=r.get('url','')
        if urlsplit(url).scheme not in ('http','https'): continue
        rows.append({'id':hashlib.sha256(url.encode()).hexdigest()[:16], 'origin':'web', 'title':r.get('title',''), 'summary':r.get('content',''),
            'sources':[{'title':r.get('title',''), 'url':url,'source':urlsplit(url).hostname,'content_text':r.get('content','')}]})
    return rows

def search_events(query):
    if len(terms(query)) < 2:
        return {'candidates':[], 'source_status':[], 'message':'请补充具体事项、人物或地点；检索范围为上海交通大学近30天事件。'}
    statuses=[]; found=[]; now=today()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[('yujian',pool.submit(yujian_rows,query)),('web',pool.submit(web_rows,query))]
        for name,future in futures:
            try:
                rows=future.result()
                matches=[c for r in rows if (c:=qualify(r,query,now))]
                found.extend(matches)
                statuses.append({'source':name,'status':'ok','message':('舆见' if name=='yujian' else '网络')+'：找到'+str(len(matches))+'项符合范围的候选'})
            except Exception as exc:
                statuses.append({'source':name,'status':'unavailable','message':exc.detail if isinstance(exc,HTTPException) else ('舆见' if name=='yujian' else '网络')+'检索暂不可用'})
    merged={}
    for c in found:
        # Conservative merge: exact normalized title AND event date. Similar titles stay separate.
        key=(re.sub(r'\W','',c['title']),c['event_date'])
        if key in merged:
            item=merged[key];item['origins']=sorted(set(item['origins']+c['origins']));item['sources'].extend(c['sources'])
            item['source_label']='＋'.join('舆见事件库' if x=='yujian' else '网络信息' for x in item['origins'])
        else: merged[key]=c
    result=sorted(merged.values(),key=lambda c:(c['event_date'] >= (now-timedelta(days=6)).isoformat(),c['score'],c['event_date']),reverse=True)[:8]
    return {'candidates':result,'source_status':statuses,'message':'仅展示上海交通大学近30天有明确日期线索的候选；时间不明、旧闻及仅有抓取时间的记录不展示。请选择对应事件，或都不选。'}
