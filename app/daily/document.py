"""Word 日报：标题超链接由服务端素材映射产生。"""
from io import BytesIO
from urllib.parse import urlsplit
from docx import Document
from docx.shared import Pt, Cm
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

CHANNELS=[('sjtu','交大版'),('university','高校群'),('science_edu','科教圈')]

def assemble(day, sources, generated):
    if not isinstance(generated,dict) or not isinstance(generated.get('articles'),list):
        raise ValueError('invalid articles')
    mapping={str(s['id']):s for s in sources}; seen=set(); bodies={}
    for a in generated['articles']:
        if not isinstance(a,dict):raise ValueError('invalid article')
        key=str(a.get('sourceId',''))
        if key not in mapping or key in seen or not isinstance(a.get('body'),str) or not a['body'].strip():raise ValueError('invalid source mapping')
        seen.add(key);bodies[key]=a['body'].strip()
    if seen!=set(mapping):raise ValueError('missing source')
    articles=[{'sourceId':str(s['id']),'channel':s['channel'],'title':s['title'],'url':s['url'],'body':bodies[str(s['id'])]} for s in sources]
    blocks={};overview=[]
    for channel,label in CHANNELS:
        group=[a for a in articles if a['channel']==channel]
        overview.append(label+'：'+('；'.join(a['title'] for a in group) if group else '未提供素材'))
        lines=['【'+label+'】']
        for i,a in enumerate(group): lines.extend([(str(i+1)+'. ' if channel!='sjtu' else '')+a['title'],a['body']])
        if not group:lines.append('未提供本栏目素材，无法据此判断当日舆情。')
        blocks['scienceEdu' if channel=='science_edu' else channel]='\n\n'.join(lines)
    blocks['overview']='\n'.join(overview)
    full='\n\n'.join([str(day)+' 网络信息舆情日报','本期概要',blocks['overview'],blocks['sjtu'],blocks['university'],blocks['scienceEdu']])
    return {'date':str(day),'articles':articles,'blocks':blocks,'fullText':full,'generationMode':'llm'}

def hyperlink(p,title,url):
    parsed=urlsplit(url)
    if parsed.scheme not in {'http','https'} or not parsed.hostname:raise ValueError('invalid source URL')
    h=OxmlElement('w:hyperlink');h.set(qn('r:id'),p.part.relate_to(url,RT.HYPERLINK,is_external=True))
    r=OxmlElement('w:r');props=OxmlElement('w:rPr')
    color=OxmlElement('w:color');color.set(qn('w:val'),'0563C1');props.append(color)
    u=OxmlElement('w:u');u.set(qn('w:val'),'single');props.append(u)
    fonts=OxmlElement('w:rFonts');fonts.set(qn('w:eastAsia'),'宋体');props.append(fonts)
    r.append(props);t=OxmlElement('w:t');t.text=title;r.append(t);h.append(r);p._p.append(h)

def build_docx(report):
    doc=Document();sec=doc.sections[0];sec.page_width=Cm(21);sec.page_height=Cm(29.7)
    sec.top_margin=sec.bottom_margin=Cm(2.2);sec.left_margin=sec.right_margin=Cm(2.5)
    style=doc.styles['Normal'];style.font.name='宋体';style.font.size=Pt(12)
    style.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'宋体')
    style.paragraph_format.line_spacing=1.4;style.paragraph_format.space_after=Pt(7)
    doc.add_paragraph('网络信息舆情日报','Title');doc.add_paragraph(report['date'])
    doc.add_heading('本期概要',level=1)
    for channel,label in CHANNELS:
        p=doc.add_paragraph(label+'：');group=[a for a in report['articles'] if a['channel']==channel]
        if not group:p.add_run('未提供素材')
        for i,a in enumerate(group):
            if i:p.add_run('；')
            hyperlink(p,a['title'],a['url'])
    for channel,label in CHANNELS:
        doc.add_heading('【'+label+'】',level=1)
        group=[a for a in report['articles'] if a['channel']==channel]
        if not group:doc.add_paragraph('未提供本栏目素材，无法据此判断当日舆情。')
        for i,a in enumerate(group):
            p=doc.add_paragraph();p.paragraph_format.keep_with_next=True
            if channel!='sjtu':p.add_run(str(i+1)+'. ')
            hyperlink(p,a['title'],a['url'])
            for line in a['body'].splitlines():
                if line.strip():doc.add_paragraph(line.strip())
    out=BytesIO();doc.save(out);return out.getvalue()
