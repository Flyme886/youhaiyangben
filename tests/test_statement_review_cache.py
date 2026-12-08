import unittest,sqlite3,tempfile
from contextlib import contextmanager
from unittest.mock import patch
from app.statement import review_cache

class CacheTests(unittest.TestCase):
    def test_isolation_immutable_and_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            @contextmanager
            def connection():
                c=sqlite3.connect(d+'/db');c.row_factory=lambda cursor,row:{col[0]:row[i] for i,col in enumerate(cursor.description)}
                try:yield c;c.commit()
                finally:c.close()
            with patch.object(review_cache,'connect',connection),patch.object(review_cache.time,'time',return_value=100):
                review_cache.put('alice','k',{'issues':['first']})
                self.assertIsNone(review_cache.get('bob','k'))
                self.assertEqual(review_cache.put('alice','k',{'issues':['different']})['issues'],['first'])
            with patch.object(review_cache,'connect',connection),patch.object(review_cache.time,'time',return_value=100+30*86400):
                self.assertIsNone(review_cache.get('alice','k'))
