"""Owner-isolated working drafts, expiring 30 days after last successful save."""
import json
import time
from threading import Event, Thread
from fastapi import HTTPException
from ..db import connect

TTL = 30 * 86400
_stop = Event()
_worker = None


def schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS statement_drafts (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
        body TEXT NOT NULL, revision INTEGER NOT NULL,
        updated_at INTEGER NOT NULL, expires_at INTEGER NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS statement_drafts_owner ON statement_drafts(owner, updated_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS statement_drafts_expiry ON statement_drafts(expires_at)')


def purge(now=None):
    with connect() as c:
        schema(c)
        from .review_cache import schema as review_schema
        review_schema(c)
        c.execute('PRAGMA secure_delete=ON')
        reviews_deleted = c.execute('DELETE FROM statement_reviews WHERE expires<=?', (int(time.time()) if now is None else now,)).rowcount
        result = c.execute('DELETE FROM statement_drafts WHERE expires_at <= ?', (int(time.time()) if now is None else now,))
        count = result.rowcount
    # Purge WAL pages as well; does not touch any other application records.
    if count or reviews_deleted:
        with connect() as c:
            c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    return count


def list_drafts(owner):
    purge()
    with connect() as c:
        return c.execute('SELECT id,title,revision,updated_at,expires_at FROM statement_drafts WHERE owner=? ORDER BY updated_at DESC LIMIT 100', (owner,)).fetchall()


def get_draft(owner, draft_id):
    purge()
    with connect() as c:
        row = c.execute('SELECT * FROM statement_drafts WHERE id=? AND owner=?', (draft_id,owner)).fetchone()
    if not row:
        raise HTTPException(404, '这份声明已过期或不存在')
    return {**json.loads(row['body']), 'id':row['id'], 'revision':row['revision'], 'updated_at':row['updated_at'], 'expires_at':row['expires_at']}


def save_draft(owner, draft_id, revision, body):
    now = int(time.time())
    title = (body.get('text','').strip().split('\n')[0] or '未命名声明')[:70]
    encoded = json.dumps(body,ensure_ascii=False)
    if len(encoded) > 100000:
        raise HTTPException(400,'声明及材料过长，请精简后保存')
    with connect() as c:
        schema(c)
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT owner,revision,expires_at FROM statement_drafts WHERE id=?',(draft_id,)).fetchone()
        if row:
            if row['owner'] != owner or row['expires_at'] <= now:
                raise HTTPException(404,'这份声明已过期或不存在')
            if revision != row['revision']:
                raise HTTPException(409,'另一处已更新这份声明，请重新打开历史记录；当前文字已保留')
            c.execute('UPDATE statement_drafts SET title=?,body=?,revision=?,updated_at=?,expires_at=? WHERE id=?',
                      (title,encoded,revision+1,now,now+TTL,draft_id))
        else:
            if revision != 0:
                raise HTTPException(404,'这份声明已过期或不存在')
            c.execute('INSERT INTO statement_drafts VALUES(?,?,?,?,?,?,?)',(draft_id,owner,title,encoded,1,now,now+TTL))
    return {'id':draft_id,'revision':revision+1,'updated_at':now,'expires_at':now+TTL}


def start_cleanup():
    global _worker
    if _worker and _worker.is_alive():
        return
    _stop.clear()
    def loop():
        import logging
        while not _stop.is_set():
            try:
                purge()
            except Exception:
                logging.getLogger(__name__).warning('Statement expiry cleanup failed; will retry')
            _stop.wait(3600)
    _worker = Thread(target=loop, name='statement-expiry', daemon=True)
    _worker.start()


def stop_cleanup():
    _stop.set()
