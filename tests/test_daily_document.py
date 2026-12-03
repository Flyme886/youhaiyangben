import unittest,zipfile
from io import BytesIO
from lxml import etree
from app.daily.document import assemble,build_docx
class DocumentTests(unittest.TestCase):
 def test_links_follow_ids_not_model_order(self):
  sources=[{'id':1,'title':'甲大学发布科研成果','url':'https://example.org/a','channel':'university'},{'id':2,'title':'乙大学发布招生政策','url':'https://example.org/b','channel':'university'}]
  report=assemble('2026-11-15',sources,{'articles':[{'sourceId':'2','body':'乙校正文'},{'sourceId':'1','body':'甲校正文'}]})
  self.assertEqual(report['articles'][0]['body'],'甲校正文')
  with zipfile.ZipFile(BytesIO(build_docx(report))) as z:
   ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
   root=etree.fromstring(z.read('word/document.xml')); rel=etree.fromstring(z.read('word/_rels/document.xml.rels'))
   targets={r.get('Id'):r.get('Target') for r in rel}
   links=root.findall('.//w:hyperlink',ns);self.assertEqual(len(links),4)
   for link in links:
    title=''.join(link.itertext());url=targets[link.get('{'+ns['r']+'}id')]
    self.assertEqual(url,'https://example.org/a' if title.startswith('甲') else 'https://example.org/b')
 def test_invalid_mapping_fails(self):
  sources=[{'id':1,'title':'标题','url':'https://example.org/a','channel':'university'}]
  for articles in [[],[{'sourceId':'2','body':'wrong'}],[{'sourceId':'1','body':'body'}]*2]:
   with self.assertRaises(ValueError):assemble('2026-11-15',sources,{'articles':articles})
