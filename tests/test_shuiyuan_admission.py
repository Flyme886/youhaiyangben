import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts import sync_shuiyuan_risks as collector


class ShuiyuanAdmissionTests(unittest.TestCase):
    def test_keyword_only_neutral_uncertain_and_model_failures_cannot_publish(self):
        now = datetime.now(collector.SHANGHAI).isoformat(timespec="seconds")
        reviewer = Mock()
        reviewer.screen.return_value = SimpleNamespace(reason="candidate")
        adapter = SimpleNamespace(_should_keep_latest_topic=lambda *_: (True, ""), reviewer=reviewer)
        client = Mock()
        client.latest_topics.return_value = []
        client.latest_activity_topics.return_value = [{"id": 1, "title": "导师见面会", "bumped_at": now, "created_at": now}]
        client.get_topic.return_value = {"normalized_posts": [{"content": "普通活动。"}]}
        settings = SimpleNamespace(
            ai=SimpleNamespace(confidence_threshold=0.6, timeout_seconds=12),
            shuiyuan=SimpleNamespace(timeout_seconds=5, strong_negative_terms=["导师"]),
            high_risk_terms=[], urgent_terms=[], negative_terms=[],
        )
        modules = {
            "trendradar.campus.adapters": SimpleNamespace(ShuiyuanAdapter=lambda _: adapter),
            "trendradar.campus.config": SimpleNamespace(load_settings=lambda: settings),
            "trendradar.campus.models": SimpleNamespace(SourceRecord=SimpleNamespace),
            "trendradar.campus.shuiyuan": SimpleNamespace(
                ShuiyuanClient=lambda *_args, **_kwargs: client, load_shuiyuan_credential=lambda _: None
            ),
        }
        with patch.dict(sys.modules, modules):
            verdict = dict(
                review_mode="llm", is_sjtu_related=True, is_negative=True, confidence=0.97,
                risk_level="medium", suggested_action="monitor", risk_assurance="verified",
            )
            for overrides in (
                {"is_negative": False, "risk_level": "low", "suggested_action": "ignore"},
                {"review_mode": "pending_llm"},
                {"confidence": 0.2},
                {"is_sjtu_related": False},
                {"risk_assurance": "pending_review"},
            ):
                reviewer.review_thread_safe.return_value = SimpleNamespace(**{**verdict, **overrides})
                self.assertEqual(collector.collect()["items"], [])
            reviewer.review_thread_safe.return_value = SimpleNamespace(**verdict)
            admitted = collector.collect()
            self.assertEqual(admitted["items"][0]["reviewMode"], "llm")
            self.assertEqual(admitted["items"][0]["riskLevel"], "medium")
            self.assertNotIn("普通活动", str(admitted))
            calls = reviewer.review_thread_safe.call_count
            client.latest_activity_topics.return_value = []
            self.assertEqual(collector.collect(admitted["decisions"])["items"], admitted["items"])
            self.assertEqual(reviewer.review_thread_safe.call_count, calls)

    def test_old_tips_hot_rechecks_and_risk_order(self):
        now = datetime.fromisoformat("2026-12-05T09:00:00+08:00").timestamp()
        hour = collector.HOUR
        created = now - 72 * hour
        history = [[now - 24 * hour, 10], [now - 2 * hour, 40], [now, 61]]
        candidate = {"id": "1", "activityAt": collector.iso_time(now), "publishedAt": "12-05 09:00"}
        medium = {"created": created, "titleHash": "same", "reviewedTitle": "same", "candidate": candidate,
                  "reviewedAt": now - 3 * hour, "reviewedCount": 40, "history": history,
                  "item": {**candidate, "riskLevel": "medium"}, "noticeAt": collector.iso_time(created)}
        high = {"created": created, "item": {**candidate, "id": "2", "riskLevel": "high"}}
        self.assertFalse(collector.active_tip(medium, now))
        self.assertTrue(collector.active_tip(high, now))
        self.assertEqual(collector.review_priority(medium, now), 4)
        medium["reviewedAt"] = now - hour
        self.assertEqual(collector.review_priority(medium, now), 0)
        collector.apply_review(medium, {"accepted": True, "riskLevel": "medium"}, now)
        self.assertTrue(collector.active_tip(medium, now))
        self.assertEqual(medium["noticeAt"], collector.iso_time(created))
        self.assertEqual([item["id"] for item in collector.ranked_tips({"m": medium, "h": high}, now)], ["2", "1"])
        collector.apply_review(medium, {"accepted": True, "riskLevel": "high", "progress": "已收到书面回应"}, now)
        self.assertEqual(medium["noticeAt"], collector.iso_time(now))
        collector.apply_review(medium, {"accepted": False, "resolved": True, "progress": "收到处置结果"}, now + hour)
        self.assertFalse(collector.active_tip(medium, now + hour))
        self.assertEqual(medium["resolution"]["status"], "已处理")
