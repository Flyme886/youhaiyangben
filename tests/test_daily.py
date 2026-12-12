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
        self.app.dependency_overrides[current_principal]=lambda:Principal('test','password')
        for payload,status in [({'date':'bad'},422),({'date':'2026-11-15','sjtu':'字'*10001},422)]:
            self.assertEqual(self.client.post('/api/wx/daily-reports/generate',json=payload).status_code,status)
    def test_model_failure_is_not_report(self):
        self.app.dependency_overrides[current_principal]=lambda:Principal('test','password')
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

class DownloadTests(unittest.TestCase):
    def test_saved_word_and_owner_isolation(self):
        import tempfile
        from pathlib import Path
        from app.daily.document import assemble
        app=FastAPI();app.include_router(router);client=TestClient(app)
        app.dependency_overrides[current_principal]=lambda:Principal('owner','password')
        source={'id':1,'channel':'sjtu','title':'测试标题','url':'https://example.org/article'}
        result=assemble('2026-11-15',[source],{'articles':[{'sourceId':'1','body':'正文'}]})
        with tempfile.TemporaryDirectory() as tmp, patch('app.api_daily.BASE_DIR',Path(tmp)), patch('app.api_daily.get_materials',return_value={'hasData':True,'items':[source]}), patch('app.api_daily.generate_report',return_value=result):
            response=client.post('/api/wx/daily-reports/generate',json={'date':'2026-11-15'})
            self.assertEqual(response.status_code,200)
            url='/api/wx/daily-reports/'+response.json()['reportId']+'/download'
            word=client.get(url)
            self.assertEqual(word.status_code,200)
            self.assertTrue(word.content.startswith(b'PK'))
            app.dependency_overrides[current_principal]=lambda:Principal('other','password')
            self.assertEqual(client.get(url).status_code,404)
            app.dependency_overrides.clear()
            self.assertEqual(client.get(url).status_code,401)
