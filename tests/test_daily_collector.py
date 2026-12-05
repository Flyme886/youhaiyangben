import os
import unittest
from unittest.mock import patch
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.api_daily import router, current_principal, Principal
from app.daily import collector


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            'DAILY_COLLECTOR_URL': 'http://collector.test',
            'DAILY_COLLECTOR_USERNAME': 'operator',
            'DAILY_COLLECTOR_PASSWORD': 'test-only',
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def client_patch(self, handler):
        client = httpx.Client(base_url='http://collector.test', transport=httpx.MockTransport(handler))
        return patch.object(collector.httpx, 'Client', return_value=client)

    def test_login_cookie_and_only_media_job_endpoint(self):
        paths = []
        def handle(req):
            paths.append((req.method, req.url.path))
            if req.url.path == '/api/auth/login':
                return httpx.Response(200, headers={'set-cookie': 'session=test-session; Path=/'}, json={})
            self.assertIn('session=test-session', req.headers.get('cookie', ''))
            return httpx.Response(200, json={'job_id': 'crawl-1', 'status': 'running'})
        with self.client_patch(handle):
            result = collector.call('POST', '/api/media-reports/jobs')
        self.assertEqual(result['status'], 'running')
        self.assertEqual(paths, [('POST', '/api/auth/login'), ('POST', '/api/media-reports/jobs')])

    def test_upstream_errors_do_not_leak_details(self):
        for code, expected in [(409, 409), (404, 404), (500, 502)]:
            def handle(req):
                return httpx.Response(200, json={}) if req.url.path.endswith('/login') else httpx.Response(code, json={'detail': 'private upstream error'})
            with self.client_patch(handle), self.assertRaises(HTTPException) as caught:
                collector.call('POST', '/api/media-reports/jobs')
            self.assertEqual(caught.exception.status_code, expected)
            self.assertNotIn('private', caught.exception.detail)

    def test_bad_auth_stops_before_crawl(self):
        paths = []
        def handle(req):
            paths.append(req.url.path)
            return httpx.Response(401, json={})
        with self.client_patch(handle), self.assertRaises(HTTPException) as caught:
            collector.call('POST', '/api/media-reports/jobs')
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(paths, ['/api/auth/login'])

    def test_public_status_strips_logs(self):
        result = collector.public_job({'job_id': 'crawl-1', 'status': 'failed', 'error': 'private', 'summary': {'stored_count': 3, 'source_errors': {'secret': 'private'}}})
        self.assertEqual(result['counts'], {'stored_count': 3})
        self.assertNotIn('private', str(result))
        with self.assertRaises(HTTPException):
            collector.public_job({'status': 'not-a-job'})

    def test_collection_routes_require_login(self):
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        for method, path in [('POST', '/collect'), ('GET', '/collect/latest'), ('GET', '/collect/crawl-1')]:
            self.assertEqual(client.request(method, '/api/wx/daily-reports' + path).status_code, 401)
        app.dependency_overrides[current_principal] = lambda: Principal('test', 'wechat')
        with patch.object(collector, 'call', return_value={'job_id': 'crawl-1', 'status': 'running'}) as call:
            self.assertEqual(client.post('/api/wx/daily-reports/collect').json()['jobId'], 'crawl-1')
            call.assert_called_once_with('POST', '/api/media-reports/jobs')
        self.assertEqual(client.get('/api/wx/daily-reports/collect/bad!').status_code, 400)


    def test_completed_job_with_failed_sources_is_not_reported_success(self):
        result = collector.public_job({'job_id': 'crawl-1', 'status': 'completed', 'summary': {'media_status': 'failed'}})
        self.assertEqual(result['status'], 'failed')

    def test_live_materials_use_authenticated_session(self):
        paths = []
        def handle(req):
            paths.append(req.url.path)
            if req.url.path.endswith('/login'):
                return httpx.Response(200, json={})
            return httpx.Response(200, json=[{'id': 1, 'title': 'test', 'url': 'https://example.org'}])
        with self.client_patch(handle):
            rows = collector.collected_rows()
        self.assertEqual(len(rows), 3)
        self.assertEqual({r['report_channel'] for r in rows}, {'sjtu', 'university', 'science_edu'})
        self.assertEqual(paths.count('/api/auth/login'), 1)

    def test_live_materials_merge_with_history_and_replace_same_id(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from app.daily.sources import get_materials
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sources.db'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE media_reports (id INTEGER,title TEXT,summary TEXT,content_text TEXT,url TEXT,media_name TEXT,source_label TEXT,published_at TEXT,fetched_at TEXT,report_channel TEXT)')
                db.execute('INSERT INTO media_reports VALUES (1,?,?,?,?,?,?,?,?,?)', ('old', '', 'old', 'https://example.org/one', 'source', 'source', '2026-12-05', '2026-12-05', 'university'))
                db.execute('INSERT INTO media_reports VALUES (2,?,?,?,?,?,?,?,?,?)', ('historic', '', 'historic', 'https://example.org/two', 'source', 'source', '2026-10-01', '2026-10-01', 'university'))
            live = {'id': 1, 'title': 'fresh', 'content_text': 'fresh', 'url': 'https://example.org/one', 'published_at': '2026-12-05', 'report_channel': 'university'}
            def select(rows, channel, limit):
                return [(r, {'reason': 'test'}) for r in rows[:limit]], {}
            with patch.dict(os.environ, {'DAILY_SOURCE_DATABASE': str(path)}), patch('app.daily.material_store.archived_rows', return_value=[live]), patch('app.daily.sources.select_rows', side_effect=select):
                today = get_materials('2026-12-05')
                history = get_materials('2026-10-01')
            self.assertEqual(len(today['items']), 1)
            self.assertEqual(today['items'][0]['text'], 'fresh')
            self.assertEqual(history['items'][0]['text'], 'historic')

    def test_completed_collection_persists_once_and_history_is_offline(self):
        import tempfile
        from pathlib import Path
        from app.daily.material_store import archive_collection, archived_rows
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'DAILY_MATERIAL_DATABASE': str(Path(tmp) / 'materials.db')}):
            row = {'id': 7, 'title': 'saved', 'url': 'https://example.org', 'published_at': '2026-12-04', 'report_channel': 'sjtu'}
            with patch.object(collector, 'collected_rows', return_value=[row]) as fetch:
                archive_collection({'jobId': 'job-1', 'status': 'completed'})
                archive_collection({'jobId': 'job-1', 'status': 'completed'})
                fetch.assert_called_once()
            with patch.object(collector, 'collected_rows', side_effect=AssertionError('network must not be used')):
                self.assertEqual(archived_rows('2026-12-04'), [row])
                self.assertEqual(archived_rows('2026-12-03'), [])
