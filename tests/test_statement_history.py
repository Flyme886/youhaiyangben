import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
import sqlite3
from fastapi import HTTPException
from app.statement import history

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'test.db'
        @contextmanager
        def connection():
            c=sqlite3.connect(self.path)
            c.row_factory=lambda cursor,row:{col[0]:row[i] for i,col in enumerate(cursor.description)}
            try:yield c;c.commit()
            finally:c.close()
        self.mock=patch.object(history,'connect',connection);self.mock.start()
    def tearDown(self):self.mock.stop();self.tmp.cleanup()
    def test_owner_revision_and_expiry(self):
        body={'text':'关于校门的说明','material':'背景','supplement':'新增进展','manual_edits':[{'before':'未定','after':'已开放'}]}
        with patch.object(history.time,'time',return_value=1000):
            r=history.save_draft('alice','a'*32,0,body)
            self.assertEqual(r['expires_at'],1000+history.TTL)
            self.assertEqual(history.get_draft('alice','a'*32)['supplement'],'新增进展')
            self.assertEqual(history.list_drafts('bob'),[])
            with self.assertRaises(HTTPException):history.get_draft('bob','a'*32)
            with self.assertRaises(HTTPException):history.save_draft('bob','a'*32,1,body)
            with self.assertRaises(HTTPException):history.save_draft('alice','a'*32,0,body)
        with patch.object(history.time,'time',return_value=2000):
            r=history.save_draft('alice','a'*32,1,body)
            self.assertEqual(r['expires_at'],2000+history.TTL)
        with patch.object(history.time,'time',return_value=2000+history.TTL):
            self.assertEqual(history.list_drafts('alice'),[])
            with self.assertRaises(HTTPException):history.save_draft('alice','a'*32,2,body)
