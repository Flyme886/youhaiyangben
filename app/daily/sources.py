"""只读读取已有网站采集库；不运行 Agent 或修改采集数据。"""
import os
import sqlite3
from pathlib import Path
from fastapi import HTTPException
from .selection import select_rows, source_name, clean_title

def get_materials(day, *, allow_url=None):
    path=os.getenv('DAILY_SOURCE_DATABASE','')
    live_rows = []
    if os.getenv('DAILY_COLLECTOR_URL'):
        from .collector import collected_rows
        live_rows = collected_rows()
    if not path or not Path(path).is_file():
        raise HTTPException(503,'网站素材库尚未接入')
    result={'date':str(day),'items':[], 'selectionStats':{}, 'selectionVersion':'2026-11-15-v2'}
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as db:
        db.row_factory=sqlite3.Row
        for channel,label,limit in [('sjtu','交大版',1),('university','高校群',3),('science_edu','科教圈',2)]:
            rows=db.execute("SELECT id,title,summary,content_text,url,media_name,source_label,published_at,fetched_at FROM media_reports WHERE report_channel=? AND substr(COALESCE(NULLIF(published_at,''),fetched_at),1,10)=? ORDER BY published_at DESC,fetched_at DESC",(channel,str(day))).fetchall()
            merged = {str(row['id']): dict(row) for row in rows}
            for row in live_rows:
                if row.get('report_channel') == channel and str(row.get('published_at') or row.get('fetched_at') or '')[:10] == str(day):
                    merged[str(row['id'])] = row
            candidates = [row for row in merged.values() if allow_url is None or allow_url(channel, row['url'])]
            candidates.sort(key=lambda row: str(row.get('published_at') or row.get('fetched_at') or ''), reverse=True)
            selected,stats=select_rows(candidates,channel,limit)
            result['selectionStats'][channel]=stats
            for r,match in selected:
                result['items'].append({'id':r['id'],'channel':channel,'label':label,'title':clean_title(r['title']),'text':(r.get('content_text') or r.get('summary') or '')[:6000],'url':r['url'],'source':source_name(r),'selectionReason':match['reason'],'publishedAt':r.get('published_at'),'fetchedAt':r.get('fetched_at')})
    result['hasData']=bool(result['items'])
    return result
