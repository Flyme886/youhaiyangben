import sqlite3,os,pwd
from pathlib import Path
source=sqlite3.connect('file:/opt/trendradar-campus/output/campus/campus_monitor.db?mode=ro',uri=True)
columns='id,title,summary,content_text,url,media_name,source_label,published_at,fetched_at,report_channel'
rows=source.execute('SELECT '+columns+" FROM media_reports WHERE report_channel IN ('sjtu','university','science_edu')").fetchall()
p=Path('/opt/harmful-sample-web/data/daily_sources.tmp.db');p.unlink(missing_ok=True)
with sqlite3.connect(p) as target:
 target.execute('CREATE TABLE media_reports ('+','.join(c+' TEXT' for c in columns.split(','))+')')
 target.executemany('INSERT INTO media_reports VALUES (?,?,?,?,?,?,?,?,?,?)',rows)
user=pwd.getpwnam('harmfulsample');os.chown(p,user.pw_uid,user.pw_gid);p.chmod(0o640)
os.replace(p,p.with_name('daily_sources.db'))
print('synced',len(rows))
