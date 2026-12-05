"""Persist completed collections locally; history reads never contact the collector."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Lock
from ..config import BASE_DIR

_lock = Lock()


def store_path():
    return Path(os.getenv('DAILY_MATERIAL_DATABASE', str(BASE_DIR / 'data' / 'daily_materials.db')))


def archive_collection(job):
    if job['status'] != 'completed':
        return
    from .collector import collected_rows
    with _lock:
        path = store_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=10)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS collections (job_id TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS materials (id TEXT PRIMARY KEY, day TEXT NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS material_day ON materials(day)')
            db.commit()
            if db.execute('SELECT 1 FROM collections WHERE job_id=?', (job['jobId'],)).fetchone():
                return
            rows = collected_rows()
            with db:
                for row in rows:
                    day = str(row.get('published_at') or row.get('fetched_at') or '')[:10]
                    db.execute('INSERT OR REPLACE INTO materials VALUES (?,?,?)',
                               (str(row['id']), day, json.dumps(row, ensure_ascii=False)))
                db.execute('INSERT INTO collections VALUES (?)', (job['jobId'],))


def archived_rows(day):
    path = store_path()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        return [json.loads(row[0]) for row in db.execute('SELECT payload FROM materials WHERE day=?', (str(day),))]
