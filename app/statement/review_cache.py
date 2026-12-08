"""Account scoped, immutable review snapshots, with the same retention as drafts."""
import hashlib
import json
import time
from ..db import connect


def key_for(payload, engine):
    semantic = {k:v for k,v in payload.items() if k != 'previous_issues'}
    return hashlib.sha256(json.dumps([engine, semantic], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS statement_reviews (owner TEXT, key TEXT, result TEXT, expires INTEGER, PRIMARY KEY(owner,key))')


def get(owner, key):
    with connect() as c:
        schema(c)
        c.execute('DELETE FROM statement_reviews WHERE expires<=?', (int(time.time()),))
        row = c.execute('SELECT result FROM statement_reviews WHERE owner=? AND key=?', (owner,key)).fetchone()
    return json.loads(row['result']) if row else None


def put(owner, key, result):
    with connect() as c:
        schema(c)
        c.execute('INSERT OR IGNORE INTO statement_reviews VALUES(?,?,?,?)', (owner,key,json.dumps(result,ensure_ascii=False),int(time.time())+30*86400))
    return get(owner,key)
