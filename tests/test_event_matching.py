import unittest
from datetime import date
from unittest.mock import patch
from app.statement.event_matching import qualify, search_events

class MatchingTests(unittest.TestCase):
    def row(self, summary, title='上海交通大学奖学金评审争议'):
        return dict(id=1,title=title,summary=summary,origin='yujian')
    def test_boundaries(self):
        for text in ['2025年12月1日发布调查结果','2026年12月7日发布调查结果','最近发布调查结果','2026年12月1日转载去年调查结果']:
            self.assertIsNone(qualify(self.row(text),'奖学金评审',date(2026,12,6)))
        self.assertIsNone(qualify(self.row('2026年12月1日发布调查结果','西安交通大学奖学金评审'),'奖学金评审',date(2026,12,6)))
    def test_recent_progress_and_evidence(self):
        r=qualify(self.row('2025年1月1日发生争议。2026年12月1日发布复核结果'),'奖学金评审',date(2026,12,6))
        self.assertEqual(r['event_date'],'2026-12-01')
        self.assertIn('复核',r['date_evidence'])

    def test_generic_overlap_does_not_match_different_dormitory_issue(self):
        row=self.row('2026年12月1日发布讨论，同学需要规律作息，具体时间和原因不明。','上海交通大学宿舍作息讨论')
        self.assertIsNone(qualify(row,'上海交通大学有同学反映宿舍热水供应不稳定，具体时间和原因尚未核实，需要情况说明',date(2026,12,6)))
    @patch('app.statement.event_matching.today',return_value=date(2026,12,6))
    @patch('app.statement.event_matching.web_rows',side_effect=RuntimeError())
    @patch('app.statement.event_matching.yujian_rows')
    def test_one_source_failure_keeps_other(self,yujian,web,now):
        yujian.return_value=[self.row('2026年12月1日公布评审结果')]
        r=search_events('奖学金评审')
        self.assertEqual(len(r['candidates']),1)
        self.assertEqual(r['source_status'][1]['status'],'unavailable')
    @patch('app.statement.event_matching.today',return_value=date(2026,12,6))
    @patch('app.statement.event_matching.web_rows')
    @patch('app.statement.event_matching.yujian_rows')
    def test_same_title_date_merge(self,yujian,web,now):
        a=self.row('2026年12月1日公布评审结果')
        yujian.return_value=[a];web.return_value=[dict(a,origin='web')]
        r=search_events('奖学金评审')
        self.assertEqual(len(r['candidates']),1)
        self.assertEqual(len(r['candidates'][0]['origins']),2)

    def test_school_original_post_recent_lead_not_crawl_date(self):
        row=self.row('', '向巡视组举报植美秀')
        row['school_confirmed']=True
        row['sources']=[{'source':'shuiyuan','is_sjtu_related':1,'published_at':'2026-12-07T05:39:50Z'}]
        result=qualify(row,'植美秀举报',date(2026,12,7))
        self.assertIn('待确认',result['date_kind'])
        row['sources'][0]['published_at']='2025-05-20T05:39:50Z'
        row['last_seen_at']='2026-12-07'
        self.assertIsNone(qualify(row,'植美秀举报',date(2026,12,7)))
