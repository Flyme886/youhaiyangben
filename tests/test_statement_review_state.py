import unittest
from unittest.mock import patch
from app.statement.workspace import normalize, work, RULE_IDS
from app.statement.review_cache import key_for

class ReviewStateTests(unittest.TestCase):
    def payload(self):
        return {'action':'check','material':'校门已恢复开放，师生可通行。','document':'校门已恢复开放。','manual_edits':[]}
    def response(self):
        return {'category':'C4','category_evidence':'校门','category_coverage':{'C4-1':'clear','C4-2':'clear','C4-3':'clear'},'issues':[], 'coverage':{r:'clear' for r in RULE_IDS},'remembered':[{'label':'当前进展','value':'已恢复开放','quote':'校门已恢复开放'}]}
    def test_fact_summary_rejects_unsourced_quote(self):
        r=self.response();r['remembered'].append({'label':'时间','value':'12月7日','quote':'12月7日'})
        out=normalize(r,self.payload());self.assertEqual(len(out['remembered']),1);self.assertTrue(out['complete'])
    def test_missing_dimension_is_not_passed(self):
        r=self.response();r['coverage'].pop(next(iter(RULE_IDS)))
        self.assertFalse(normalize(r,self.payload())['complete'])
    def test_invalid_edit_is_not_passed(self):
        r=self.response();r['issues']=[{'kind':'replace','before':'不存在','after':'新句','evidence':['校门']}]
        self.assertFalse(normalize(r,self.payload())['complete'])
    def test_more_than_six_issues_retained(self):
        p=self.payload();p['document']='。'.join('句'+str(i) for i in range(9))
        r=self.response();r['issues']=[{'kind':'question','before':'句'+str(i),'question':'核对'+str(i)} for i in range(9)]
        self.assertEqual(len(normalize(r,p)['issues']),9)
    def test_stable_id_unaffected_by_order(self):
        r=self.response();r['issues']=[{'kind':'question','before':'校门','question':'开放？'},{'kind':'question','before':'已恢复开放','question':'范围？'}]
        a=normalize(r,self.payload())['issues'];r['issues'].reverse();b=normalize(r,self.payload())['issues']
        self.assertEqual(a[0]['id'],b[1]['id'])
    def test_cache_hit_does_not_invoke_model(self):
        with patch('app.statement.review_cache.get',return_value={'complete':True,'snapshot':'same'}),patch('app.statement.workspace.call_model') as m:
            self.assertEqual(work(self.payload(),'alice')['snapshot'],'same');m.assert_not_called()
    def test_engine_and_facts_change_key(self):
        p=self.payload();a=key_for(p,'v1');self.assertNotEqual(a,key_for(p,'v2'));p['material']='更正：仍关闭';self.assertNotEqual(a,key_for(p,'v1'))

    def test_prior_problem_cannot_silently_disappear(self):
        p=self.payload();p['previous_issues']=[{'id':'old','rule_id':'B1','before':'校门'}]
        r=self.response();self.assertFalse(normalize(r,p)['complete'])
        r['resolutions']={'old':{'status':'resolved','reason':'新材料确认已恢复'}}
        self.assertTrue(normalize(r,p)['complete'])
    def test_delete_suggestion_is_actionable(self):
        p=self.payload();p['document']='请勿传谣。';r=self.response()
        r['issues']=[{'kind':'replace','rule_id':'D3','before':'请勿传谣。','after':'','evidence':['请勿传谣。']}]
        r['coverage']['D3']='issue';out=normalize(r,p)
        self.assertTrue(out['complete']);self.assertEqual(out['issues'][0]['after'],'')
