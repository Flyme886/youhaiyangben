import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api_statement import router, current_principal, Principal
from app.statement import classification as c

class ClassificationTests(unittest.TestCase):
    def setUp(self):
        self.text = '学生质疑学校奖学金评选程序不透明'
        self.data = dict(status='classified', primary=dict(code='C4',subtype_id=None,reason='校内评选程序争议',evidence='奖学金评选程序不透明'), related=[], impacts=[], questions=[], fact_stage='F1',doc_purpose='情况说明')
        app=FastAPI();app.include_router(router)
        self.app=app; self.client=TestClient(app)

    def test_auth_and_limits(self):
        self.assertEqual(self.client.get('/api/wx/statements/taxonomy').status_code,401)
        self.assertEqual(self.client.post('/api/wx/statements/classify',json={'text':self.text}).status_code,401)
        self.app.dependency_overrides[current_principal]=lambda:Principal('test','wechat')
        self.assertEqual(self.client.post('/api/wx/statements/classify',json={'text':' '}).status_code,400)
        self.assertEqual(self.client.post('/api/wx/statements/classify',json={'text':'字'*20001}).status_code,422)
        self.assertEqual(len(self.client.get('/api/wx/statements/taxonomy').json()['categories']),8)

    def test_classification_enriched_from_knowledge(self):
        with patch.object(c,'_call_model',return_value=self.data):
            result=c.classify(self.text)
        self.assertTrue(result['available'])
        self.assertEqual(result['primary']['name'],'校园管理类')
        self.assertTrue(result['primary']['source_ids'])
        self.assertTrue(result['taxonomy_version'])

    def test_invalid_or_invented_results_do_not_classify(self):
        for change in [dict(code='C99'),dict(subtype_id='C1-S1'),dict(evidence='不存在的调查结果')]:
            d=dict(self.data,primary=dict(self.data['primary'],**change))
            with patch.object(c,'_call_model',return_value=d):
                self.assertFalse(c.classify(self.text)['available'])
        with patch.object(c,'_call_model',side_effect=TimeoutError):
            self.assertEqual(c.classify(self.text)['status'],'unavailable')

    def test_insufficient_information_is_not_successful_classification(self):
        with patch.object(c,'_call_model',return_value=dict(status='needs_info',primary=None)):
            r=c.classify('请帮我写个声明')
        self.assertIsNone(r['primary']);self.assertTrue(r['questions'])
        self.assertEqual(r['status'],'needs_info')

    def test_impact_tags_are_controlled(self):
        d=dict(self.data, impacts=[dict(tag='自造标签',state='observed',evidence='学生')])
        with patch.object(c,'_call_model',return_value=d):
            self.assertFalse(c.classify(self.text)['available'])
