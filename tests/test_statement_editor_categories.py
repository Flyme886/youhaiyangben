import json
import unittest
from pathlib import Path
from unittest.mock import patch
from app.statement.workspace import normalize, work, RULE_IDS
from app.statement.editor_profiles import profiles, render_profile

class EditorCategoryTests(unittest.TestCase):
    def test_all_eight_have_grounded_fill_templates(self):
        ps=profiles();self.assertEqual(set(ps),{'C'+str(i) for i in range(1,9)})
        taxonomy=json.loads(Path('app/statement/knowledge/taxonomy.json').read_text())
        template_ids={t['template_id'] for t in json.loads(Path('app/statement/knowledge/templates.json').read_text())['templates']}
        for c in taxonomy['categories']:
            p=ps[c['code']];self.assertEqual(p['name'],c['name']);self.assertTrue(p['source_ids']);self.assertTrue(set(p['template_ids'])<=template_ids)
            self.assertIn('【发布单位】',p['body']);self.assertIn('【发布日期】',p['body']);self.assertEqual(len(p['checks']),3)
    def data(self,code):
        import re
        slot=re.search(r'【([^】]+)】',profiles()[code]['body'])[1]
        return {'fills':[{'slot':slot,'value':'已确认材料'}],'category':code,'category_evidence':'已确认材料','document':'关于【事项】的说明','evidence':['已确认材料'],'issues':[], 'coverage':{r:'clear' for r in RULE_IDS},'category_coverage':{c['id']:'clear' for c in profiles()[code]['checks']}}
    def test_each_category_can_generate_and_check(self):
        for code in profiles():
            with self.subTest(code=code):
                p={'action':'prepare','material':'已确认材料','document':''}
                r=normalize(self.data(code),p);self.assertTrue(r['document']);self.assertTrue(r['complete']);self.assertEqual(r['category_name'],profiles()[code]['name'])
                p.update(action='check',document='用户原稿')
                self.assertEqual(normalize(self.data(code),p)['document'],'用户原稿')
    def test_category_checks_cannot_be_skipped(self):
        d=self.data('C7');d['category_coverage']={}
        r=normalize(d,{'action':'check','material':'已确认材料','document':'用户原稿'})
        self.assertFalse(r['complete']);self.assertEqual(len(r['review_errors']),3)
    def test_unsupported_and_unknown_keep_drafts_without_forcing_template(self):
        for code in ('unknown','other'):
            r=normalize({'category':code,'document':'不应生成'}, {'action':'prepare','material':'你好','document':''})
            self.assertEqual(r['document'],'')
            r=normalize({'category':code}, {'action':'check','material':'你好','document':'保留用户草稿'})
            self.assertEqual(r['document'],'保留用户草稿')
    def test_invalid_category_rejected(self):
        with self.assertRaises(ValueError):normalize({'category':'C9'},{'action':'check','material':'材料','document':'正文'})
    def test_prepare_checks_actual_document_with_selected_category(self):
        p={'action':'prepare','material':'已确认材料','document':''}
        with patch('app.statement.workspace.call_model',side_effect=[self.data('C3'),self.data('C3')]) as model:
            r=work(p);self.assertTrue(r['complete']);self.assertEqual(model.call_args_list[1].args[0]['category_hint'],'C3');self.assertIn('已确认材料',model.call_args_list[1].args[0]['document'])

    def test_only_known_slots_and_verbatim_values_can_enter_body(self):
        text, values=render_profile('C6',[{'slot':'安全事件','value':'食堂就餐后身体不适'}, {'slot':'时间','value':'12月7日'}, {'slot':'不存在','value':'已送医'}, {'slot':'已经确认的处置与现状','value':'已送医并将报案'}],'食堂就餐后身体不适，已送医')
        self.assertIn('食堂就餐后身体不适',text)
        self.assertIn('【时间】',text);self.assertNotIn('12月7日',text);self.assertNotIn('将报案',text)
        self.assertEqual(values,['食堂就餐后身体不适'])
    def test_question_cannot_offer_unconfirmed_action(self):
        d=self.data('C3');d['issues']=[{'kind':'insert_after','before':'收到举报。','after':'学校将停职处理。','question':'是否已决定停职？','evidence':['收到举报。']}]
        r=normalize(d,{'action':'check','material':'已确认材料','document':'收到举报。'})
        self.assertEqual(r['issues'][0]['kind'],'question');self.assertEqual(r['issues'][0]['after'],'')
    def test_generated_document_cannot_be_category_evidence(self):
        d=self.data('C7');d['category_evidence']='经查不实'
        r=normalize(d,{'action':'check','material':'有人传言','document':'经查不实'})
        self.assertFalse(r['complete'])
