import unittest
from app.daily.selection import select_rows,source_name

def row(title,id=1,url=None):
 return {'id':id,'title':title,'content_text':'人工智能和科技发展相关的真实正文。'*10,'url':url or f'https://www.chinanews.com.cn/a/{id}','published_at':'2026-11-15T12:00:00','source_label':'媒体栏目','media_name':'www.chinanews.com.cn'}

class SelectionTests(unittest.TestCase):
 def test_finance_and_auto_do_not_pass_on_body_ai_words(self):
  rows=[row('机构论后市丨市场反弹空间依然较大，配置聚焦“杠铃策略”'),row('汽车改装要有政策规范了',2),row('新研究发现量子材料突破',3)]
  selected,stats=select_rows(rows,'science_edu',2)
  self.assertEqual([r['id'] for r,m in selected],[3]);self.assertEqual(stats['offTopic'],2)
 def test_real_education_and_generic_politics(self):
  selected,_=select_rows([row('兰州黄河畔“机甲风”与“少年梦”科创相逢'),row('开放融通大道宽',2)],'science_edu',2)
  self.assertEqual(len(selected),1)
 def test_no_quota_filling(self):
  selected,_=select_rows([row('机构论后市')],'science_edu',2);self.assertEqual(selected,[])
 def test_deduplicates_tracking_urls_and_reprints(self):
  rows=[row('某高校科研团队发布重要研究成果',1),row('某高校科研团队发布重要研究成果_光明网',2),row('另一所大学调整招生计划',3,'https://example.com/a?utm_source=x'),row('另一所大学调整招生政策',4,'https://example.com/a?utm_source=y')]
  selected,stats=select_rows(rows,'university',3)
  self.assertEqual(len(selected),2);self.assertEqual(stats['duplicates'],2)
 def test_sources(self):
  self.assertEqual(source_name(row('测试')),'中国新闻网')
 def test_sjtu_cannot_be_other_jiaotong(self):
  selected,_=select_rows([row('西安交通大学发布通知')],'sjtu',1);self.assertEqual(selected,[])
 def test_missing_body(self):
  r=row('大学招生政策');r['content_text']=''
  selected,stats=select_rows([r],'university',3);self.assertFalse(selected);self.assertEqual(stats['incomplete'],1)
