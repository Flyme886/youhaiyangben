"""只读读取已有网站采集库；不运行 Agent 或修改采集数据。"""
import os
import sqlite3
from pathlib import Path
from fastapi import HTTPException
from .selection import select_rows, source_name, clean_title

def get_materials(day, *, allow_url=None):
    path=os.getenv('DAILY_SOURCE_DATABASE','')
    if not path or not Path(path).is_file():
        raise HTTPException(503,'网站素材库尚未接入')
    result={'date':str(day),'items':[], 'selectionStats':{}, 'selectionVersion':'2026-11-15-v2'}
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as db:
        db.row_factory=sqlite3.Row
        for channel,label,limit in [('sjtu','交大版',1),('university','高校群',3),('science_edu','科教圈',2)]:
            rows=db.execute("SELECT id,title,summary,content_text,url,media_name,source_label,published_at,fetched_at FROM media_reports WHERE report_channel=? AND substr(COALESCE(NULLIF(published_at,''),fetched_at),1,10)=? ORDER BY published_at DESC,fetched_at DESC",(channel,str(day))).fetchall()
            candidates = [dict(row) for row in rows if allow_url is None or allow_url(channel, row['url'])]
            selected,stats=select_rows(candidates,channel,limit)
            result['selectionStats'][channel]=stats
            for r,match in selected:
                result['items'].append({'id':r['id'],'channel':channel,'label':label,'title':clean_title(r['title']),'text':(r['content_text'] or r['summary'] or '')[:6000],'url':r['url'],'source':source_name(r),'selectionReason':match['reason'],'publishedAt':r['published_at'],'fetchedAt':r['fetched_at']})
    result['hasData']=bool(result['items'])
    return result
