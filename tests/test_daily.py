import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api_daily import router, current_principal, Principal

class DailyTests(unittest.TestCase):
    def setUp(self):
        self.app=FastAPI();self.app.include_router(router);self.client=TestClient(self.app)
    def test_auth(self):
        self.assertEqual(self.client.post('/api/wx/daily-reports/generate',json={'date':'2026-11-15','sjtu':'内容'}).status_code,401)
    def test_input(self):
        self.app.dependency_overrides[current_principal]=lambda:Principal('test','wechat')
        for payload,status in [({'date':'bad'},422),({'date':'2026-11-15','sjtu':'字'*10001},422)]:
            self.assertEqual(self.client.post('/api/wx/daily-reports/generate',json=payload).status_code,status)
    def test_model_failure_is_not_report(self):
        self.app.dependency_overrides[current_principal]=lambda:Principal('test','wechat')
        with patch('app.api_daily.get_materials',return_value={'hasData':True,'items':[{'channel':'sjtu','title':'素材'}]}), patch('app.api_daily.generate_report',side_effect=ValueError('invalid JSON')):
            self.assertEqual(self.client.post('/api/wx/daily-reports/generate',json={'date':'2026-11-15','sjtu':'素材'}).status_code,502)

class SourceTests(unittest.TestCase):
    def test_date_filter_and_missing_sections(self):
        import sqlite3,tempfile,os
        from pathlib import Path
        from app.daily.sources import get_materials
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'sources.db'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE media_reports (id INTEGER,title TEXT,summary TEXT,content_text TEXT,url TEXT,media_name TEXT,source_label TEXT,published_at TEXT,fetched_at TEXT,report_channel TEXT)')
                for day in ['2026-11-14','2026-11-15']:
                    db.execute('INSERT INTO media_reports VALUES (1,?,?,?,?,?,?,?,?,?)',('某大学发布招生政策','','正文内容用于说明大学招生政策的具体调整。'*5,'https://example.org','来源','来源',day,day,'university'))
            with patch.dict(os.environ,{'DAILY_SOURCE_DATABASE':str(path)}):
                result=get_materials('2026-11-15')
                self.assertEqual(len(result['items']),1)
                self.assertEqual(result['items'][0]['publishedAt'],'2026-11-15')
                self.assertFalse(get_materials('2026-11-16')['hasData'])
