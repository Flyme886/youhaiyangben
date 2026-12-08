import unittest
from app.statement.classification import taxonomy
from app.statement.templates import candidates, scaffold, library

class TemplatesTests(unittest.TestCase):
    def classification(self, code='C4', stage='F2', purpose='情况说明'):
        return dict(taxonomy_version=taxonomy()['version'],status='classified',primary=dict(code=code,subtype_id=None,reason='材料描述',evidence='事件'),fact_stage=stage,doc_purpose=purpose)
    def test_inventory(self):
        rows=library()['templates']
        self.assertEqual(sum(t['kind']=='template' for t in rows),21)
        self.assertEqual(sum(t['kind']=='paragraph_module' for t in rows),4)
    def test_stage_and_purpose_filters(self):
        r=candidates('事件',self.classification())
        ids={t['template_id'] for t in r['candidates']}
        self.assertIn('TPL-C-1',ids)
        self.assertNotIn('TPL-C-3',ids)
        self.assertNotIn('TPL-C-8',ids)
    def test_policy_modules_not_full_templates(self):
        r=candidates('事件',self.classification('C2'))
        self.assertEqual(r['recommended_template_id'],'BASE-C2')
        self.assertTrue(r['modules'])
    def test_missing_stage(self):
        self.assertEqual(candidates('事件',self.classification(stage=None))['status'],'candidates')
    def test_wrong_template_rejected(self):
        with self.assertRaises(ValueError):scaffold('事件',self.classification(),'TPL-D-4')
    def test_draft_contains_no_historical_facts(self):
        r=scaffold('事件',self.classification(),'TPL-C-1')
        self.assertEqual(r['signature'],'')
        self.assertTrue(all(p['text'].startswith('【待补充：') for p in r['paragraphs']))
        self.assertEqual(len({p['id'] for p in r['paragraphs']}),len(r['paragraphs']))
    def test_stale_taxonomy(self):
        c=self.classification();c['taxonomy_version']='old'
        with self.assertRaises(ValueError):candidates('事件',c)

    def test_all_categories_work_without_subtype_stage_or_purpose(self):
        for category in taxonomy()['categories']:
            with self.subTest(code=category['code']):
                c=self.classification(category['code'],None,None)
                r=candidates('事件',c)
                self.assertEqual(r['candidates'][0]['template_id'],'BASE-'+category['code'])
                d=scaffold('事件',c,r['recommended_template_id'])
                self.assertTrue(d['paragraphs'])
                self.assertFalse(any(p['name']=='已核实结论及依据' for p in d['paragraphs']))
                self.assertTrue(d['source_ids'])

    def test_unknown_category_does_not_generate(self):
        c=dict(taxonomy_version=taxonomy()['version'],status='needs_info',primary=None)
        self.assertEqual(candidates('事件',c)['status'],'needs_info')

    def test_cross_category_base_rejected(self):
        with self.assertRaises(ValueError):scaffold('事件',self.classification('C3'),'BASE-C4')

    def test_result_stage_only_adds_conditional_conclusion(self):
        d=scaffold('事件',self.classification('C3','F4','结果通报'),'BASE-C3')
        p=next(p for p in d['paragraphs'] if p['name']=='已核实结论及依据')
        self.assertEqual(p['necessity'],'条件适用')
        self.assertIn('待补充',p['text'])
