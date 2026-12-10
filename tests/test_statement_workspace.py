import unittest
from app.statement.workspace import normalize

class WorkspaceTests(unittest.TestCase):
    def test_existing_preserved(self):
        p={'action':'prepare','material':'草稿：原声明','document':''}
        r=normalize({'category':'C4','original':'原声明','document':'被重写','issues':[]},p)
        self.assertEqual(r['document'],'原声明')
    def test_check_never_rewrites(self):
        p={'action':'check','material':'仍在维修','document':'已完成。'}
        r=normalize({'category':'C4','document':'擅自覆盖','issues':[{'kind':'replace','before':'已完成。','after':'仍在维修。','evidence':['仍在维修']}]},p)
        self.assertEqual(r['document'],'已完成。')
        self.assertEqual(len(r['issues']),1)
    def test_ambiguous_and_untrusted_anchors_rejected(self):
        p={'action':'check','material':'尚未确认','document':'完成。完成。','event_leads':'已恢复'}
        issues=[{'kind':'replace','before':'完成。','after':'维修中','evidence':['尚未确认']}, {'kind':'replace','before':'完成。完成。','after':'已恢复','evidence':['已恢复']}]
        self.assertEqual(normalize({'category':'C4','issues':issues},p)['issues'],[])
    def test_unknown_no_forced_template(self):
        r=normalize({'category':'unknown','document':'假的完整稿','issues':[]},{'action':'prepare','material':'不想上学'})
        self.assertEqual(r['document'],'')

    def test_replacement_cannot_expand_to_multiple_paragraphs(self):
        p={'action':'check','material':'仍在维修，已有浴室','document':'已完成。'}
        r=normalize({'category':'C4','issues':[{'kind':'replace','before':'已完成。','after':'仍在维修。\n\n已有浴室。','evidence':['仍在维修']}]},p)
        self.assertEqual(r['issues'],[])

    def test_invented_dates_rejected(self):
        p={'action':'prepare','material':'学校宿舍停水','document':''}
        r=normalize({'category':'C4','document':'12月7日19时停水','fills':[{'slot':'回应事项','value':'学校宿舍停水'},{'slot':'能够确认的回应','value':'12月7日19时停水'}]},p)
        self.assertNotIn('12月7日',r['document'])
        self.assertIn('【能够确认的回应】',r['document'])
    def test_manual_edits_are_accepted_evidence(self):
        p={'action':'check','material':'同学询问校门何时开放','document':'12月8日开放。','manual_edits':[{'before':'【日期】','after':'12月8日'}]}
        r=normalize({'category':'C4','issues':[{'kind':'replace','before':'12月8日开放。','after':'校门于12月8日开放。','evidence':['12月8日'],'rule_id':'B1'}]},p)
        self.assertEqual(len(r['issues']),1)

    def test_check_ignores_irrelevant_original_echo(self):
        r=normalize({'category':'C4','original':'模型错误回显','evidence':['非逐字根字段'],'issues':[]},{'action':'check','material':'背景','document':'用户新写的正文'})
        self.assertEqual(r['document'],'用户新写的正文')
    def test_gate_notice_does_not_require_investigation(self):
        from app.statement.workspace import rule_issues
        self.assertFalse(any(i['rule_id'] in ('B2','B2s') for i in rule_issues('已确认12月8日校门开放，全体成员可以回家。')))

    def test_failed_model_does_not_publish_unreviewed_rules(self):
        from unittest.mock import patch
        from app.statement.workspace import work
        with patch('app.statement.workspace.call_model', side_effect=RuntimeError('unavailable')):
            r=work({'action':'check','document':'学校高度重视。','material':'背景'})
        self.assertFalse(r['available'])
        self.assertEqual(r['issues'], [])
        self.assertEqual(r['document'], '学校高度重视。')

    def test_duplicate_suggestions_merged(self):
        item={'kind':'replace','before':'可以可以通行','after':'可以通行','evidence':['可以可以通行']}
        r=normalize({'category':'C4','issues':[item,item]}, {'action':'check','material':'','document':'可以可以通行'})
        self.assertEqual(len(r['issues']),1)
