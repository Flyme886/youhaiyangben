import unittest
from unittest.mock import patch
from app.statement.intake import candidates, snapshot, parse_input
from fastapi import HTTPException

class IntakeTests(unittest.TestCase):
    @patch.dict('os.environ', {'DEEPSEEK_API_KEY': ''})
    def test_missing_model_preserves_input_without_inventing_statement(self):
        result = parse_input('只有背景，没有声明')
        self.assertEqual(result['statement'], '')
        self.assertEqual(result['background'], '只有背景，没有声明')
        self.assertFalse(result['available'])

    @patch('app.statement.intake.event_request')
    def test_matching_filters_unrelated(self, request):
        request.return_value = [{'id':1,'title':'交通大学奖学金评审'}, {'id':2,'title':'食堂涨价'}]
        result = candidates('交通大学奖学金评审')
        self.assertEqual([r['id'] for r in result], [1])
        self.assertIn('共同词项',result[0]['reason'])

    @patch('app.statement.intake.event_request')
    def test_snapshot_keeps_source_and_warns(self, request):
        request.return_value = {'id':3,'contents':[{'url':'https://example.org','content_text':'网传说法'}]}
        result = snapshot(3)
        self.assertEqual(result['sources'][0]['content_text'], '网传说法')
        self.assertIn('不代表',result['notice'])
        self.assertIn('captured_at', result)

    @patch('app.statement.intake.event_request', return_value={'id':4})
    def test_wrong_event_rejected(self, request):
        with self.assertRaises(HTTPException): snapshot(3)

    @patch.dict('os.environ', {'STATEMENT_EVENT_URL': ''})
    @patch('app.daily.collector.session')
    def test_reuses_existing_authenticated_connection(self, session):
        from app.statement.intake import event_request
        client = session.return_value.__enter__.return_value
        client.get.return_value.json.return_value = [{'id': 3}]
        self.assertEqual(event_request('/api/events'), [{'id': 3}])
        client.get.assert_called_once_with('/api/events')
        client.get.return_value.raise_for_status.assert_called_once()
