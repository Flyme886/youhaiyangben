"""Run with python -m unittest discover -s tests -p test_statement.py."""
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api_statement import router, current_principal, Principal
from app.statement import judge_statement as judge

class StatementTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        self.app = app
        self.client = TestClient(app)

    def login(self):
        self.app.dependency_overrides[current_principal] = lambda: Principal('test', 'password')

    def test_requires_login(self):
        self.assertEqual(self.client.post('/api/wx/statements/detect', json={'text':'声明'}).status_code, 401)

    def test_limits(self):
        self.login()
        for text, code in [('  ',400),('字'*20001,422)]:
            self.assertEqual(self.client.post('/api/wx/statements/detect',json={'text':text}).status_code,code)

    def test_bad_model_results_degrade(self):
        self.login()
        for findings in [None, [], ['bad'], [{'id':'C1','hit':'false'}]]:
            with self.subTest(findings=findings), patch.object(judge, '_call_llm', return_value={'findings':findings}):
                response = self.client.post('/api/wx/statements/detect', json={'text':'测试声明'})
                self.assertEqual(response.status_code,200)
                self.assertFalse(response.json()['judge']['available'])

    def test_model_cannot_override_rule_severity(self):
        findings=[dict(id=r['id'],hit=True,veto=True,severity='low',evidence='原文证据',fix='修改建议') for r in judge.JUDGE_RULES]
        with patch.object(judge,'_call_llm',return_value={'findings':findings}):
            result=judge.judge('声明')
        self.assertTrue(result['available'])
        self.assertEqual([f['id'] for f in result['findings'] if f['veto']],['C1','E2'])
        findings[0]['hit']='false'
        with patch.object(judge,'_call_llm',return_value={'findings':findings}):
            self.assertFalse(judge.judge('声明')['available'])

class CaseLibraryTests(unittest.TestCase):
    def test_all_material_types_keep_provenance(self):
        from app.statement.service import get_cases
        from collections import Counter
        cases=get_cases()
        self.assertEqual(Counter(c['资料类型'] for c in cases),{'full':26,'excerpt':41,'no_statement':1,'report':59})
        self.assertEqual(len({c['id'] for c in cases}),len(cases))
        for c in cases:
            self.assertTrue(c['全文'])
            self.assertTrue(c['资料状态'])
            if c['资料类型']=='report':
                self.assertTrue(c['出处文件'])
                self.assertEqual(c['亮点标签'],[])
                self.assertEqual(c['原文URL'],'')
