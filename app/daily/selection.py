"""日报选材规则：先判主题相关性，再排序去重；不把关键词命中当作风险判断。"""
import re
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

SCIENCE = ('教育','科研','科学','科教','科创','研究成果','研究发现','研究团队','学术','实验室','院士','航天','卫星','量子','人工智能','机器人','芯片','半导体','大模型','高考','招生','教学','学生','教师','人才培养','基础研究','技术突破','科技成果')
UNIVERSITY = ('大学','高校','学院','哈工大','清华','北大','复旦','浙大','中科大','研究生','博士生','本科生','校园')
SJTU = ('上海交通大学','上海交大','上交大','sjtu')
OFF_TOPIC = ('机构论后市','股市','A股','a股','股票','股价','券商','投顾','杠铃策略','北交所','汽车改装','楼市','房价','景区评级','市长巡游')
FOCUS = ('教育部','政策','招生','学术不端','科研诚信','调查','通报','技术突破','研究成果','研究发现','实验室','人才培养','机器人','教育')
SOURCES = {'news.xjtu.edu.cn':'西安交通大学新闻网','tsinghua.edu.cn':'清华大学新闻网','news.hit.edu.cn':'哈尔滨工业大学新闻网','yicai.com':'第一财经','chinanews.com.cn':'中国新闻网','chinanews.com':'中国新闻网','stdaily.com':'科技日报','people.com.cn':'人民网','cnr.cn':'央广网','gmw.cn':'光明网','sciencenet.cn':'科学网','sjtu.edu.cn':'上海交通大学'}

def clean_title(title):
    title=re.sub(r'\s+',' ',title or '').strip()
    return re.sub(r'(?:--[^—]+--人民网|[_|－-](?:央广网|光明网|人民网|中国新闻网))$','',title).strip()

def normalized_title(title):
    return re.sub(r'[^\w\u4e00-\u9fff]','',clean_title(title)).lower()

def url_key(url):
    p=urlsplit(url or '')
    query=[(k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k.lower() not in {'sign','from','spm'}]
    return urlunsplit((p.scheme,p.netloc.lower(),p.path,urlencode(sorted(query)),''))

def source_name(row):
    host=urlsplit(row.get('url') or '').hostname or ''
    for domain,name in SOURCES.items():
        if host==domain or host.endswith('.'+domain): return name
    for value in (row.get('source_label'),row.get('media_name')):
        if value and value not in {'媒体栏目','媒体报道','公开信息','来源'} and '.' not in value:
            return re.sub(r'^来源[：:]\s*','',value).strip()
    return host or '来源待核实'

def assess(row,channel):
    title=clean_title(row.get('title')); body=row.get('content_text') or row.get('summary') or ''
    url=urlsplit(row.get('url') or '')
    if url.scheme not in {'http','https'} or not url.hostname or not title or len(body.strip())<40:
        return None,'信息不完整'
    if any(term in title for term in OFF_TOPIC): return None,'偏离日报主题'
    terms=SJTU if channel=='sjtu' else UNIVERSITY if channel=='university' else SCIENCE
    hits=[term for term in terms if term in title.lower()]
    # 正文含“AI”“科技”等泛词不足以将金融/综合新闻归入科教圈。
    if not hits and channel=='sjtu' and any(term in body[:1500].lower() for term in SJTU): hits=['正文明确涉校']
    if not hits: return None,'标题缺少栏目主题依据'
    score=10+min(len(hits),3)*2+sum(2 for term in FOCUS if term in title)
    if any(term in title for term in ('发展会','集体备课','宣讲团','成立仪式','座谈会')):
        score-=4
    return {'score':score,'reason':'主题相关：'+'、'.join(hits[:3])},None

def select_rows(rows,channel,limit):
    candidates=[];stats={'candidates':len(rows),'offTopic':0,'incomplete':0,'duplicates':0}
    for row in rows:
        match,error=assess(row,channel)
        if error:
            stats['incomplete' if error=='信息不完整' else 'offTopic']+=1;continue
        candidates.append((row,match))
    candidates.sort(key=lambda pair:(pair[1]['score'],pair[0].get('published_at') or pair[0].get('fetched_at') or '',str(pair[0]['id'])),reverse=True)
    unique=[];urls=set();titles=[]
    for row,match in candidates:
        key=url_key(row['url']);title=normalized_title(row['title'])
        if key in urls or any(SequenceMatcher(None,title,t).ratio()>=.88 for t in titles):
            stats['duplicates']+=1;continue
        urls.add(key);titles.append(title);unique.append((row,match))
    selected=unique[:limit]
    stats['eligible']=len(unique);stats['selected']=len(selected)
    return selected,stats
