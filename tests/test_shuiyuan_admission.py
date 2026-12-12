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
                {"risk_assurance": "rejected"},
            ):
                reviewer.review_thread_safe.return_value = SimpleNamespace(**{**verdict, **overrides})
                self.assertEqual(collector.collect()["items"], [])

            # Low risk & pending_review are admitted into items, while notifications stay medium+.
            reviewer.review_thread_safe.return_value = SimpleNamespace(
                **{**verdict, "risk_level": "low", "risk_assurance": "pending_review"}
            )
            low_admitted = collector.collect()
            self.assertEqual(low_admitted["items"][0]["riskLevel"], "low")
            self.assertEqual(low_admitted["items"][0]["assurance"], "pending_review")
            self.assertEqual(low_admitted["notifications"], [])

            reviewer.review_thread_safe.return_value = SimpleNamespace(**verdict)
            admitted = collector.collect()
            self.assertEqual(admitted["items"][0]["reviewMode"], "llm")
            self.assertEqual(admitted["items"][0]["riskLevel"], "medium")
            self.assertEqual(len(admitted["notifications"]), 1)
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

    def test_expanded_api_lanes_image_posts_and_first_review_replies(self):
        now = datetime.now(collector.SHANGHAI).isoformat(timespec="seconds")
        captured_records = []
        reviewer = Mock()
        reviewer.screen.return_value = SimpleNamespace(reason="candidate")

        def fake_review(record, _screening):
            captured_records.append(record)
            return SimpleNamespace(
                review_mode="llm", is_sjtu_related=True, is_negative=True, confidence=0.88,
                risk_level="medium", suggested_action="monitor", risk_assurance="verified",
            )

        reviewer.review_thread_safe.side_effect = fake_review
        # Strict title filter rejects everything; expanded API lanes must still admit heat/search/reply hits.
        adapter = SimpleNamespace(_should_keep_latest_topic=lambda *_: (False, ""), reviewer=reviewer)

        def fake_get_json(path, params=None):
            if path == "/categories.json":
                return {"category_list": {"categories": [{"id": 7, "name": "校园生活"}]}}
            if path == "/latest.json":
                return {"topic_list": {"topics": []}}
            if path == "/top.json":
                return {"topic_list": {"topics": [
                    {"id": 101, "title": "真的无语了", "bumped_at": now, "created_at": now, "category_id": 7, "views": 1200},
                ]}}
            if path == "/posts.json":
                return {"latest_posts": [
                    {"topic_id": 102, "topic_title": "问个事", "cooked": "<p>疑似食物中毒多人腹泻</p>", "created_at": now},
                ]}
            if path == "/search.json":
                return {
                    "topics": [{"id": 103, "title": "大家怎么看", "bumped_at": now, "created_at": now}],
                    "posts": [{"topic_id": 103, "blurb": "楼内反映套取经费问题"}],
                }
            return {}

        def fake_get_topic(topic_id, _page):
            if topic_id == 101:
                # Pure-image main post with context in initial replies.
                return {
                    "normalized_posts": [{"content": ""}],
                    "post_stream": {"posts": [
                        {"id": 1, "post_number": 1, "cooked": '<p><img src="https://shuiyuan.sjtu.edu.cn/uploads/a.png"></p>'},
                        {"id": 2, "post_number": 2, "cooked": "<p>二楼补充：确实发生在闵行食堂</p>", "score": 12},
                    ]},
                    "highest_post_number": 2,
                    "category_id": 7,
                    "views": 1200,
                }
            return {
                "normalized_posts": [{"content": "补充正文描述"}],
                "post_stream": {"posts": [
                    {"id": 10, "post_number": 1, "cooked": "<p>补充正文描述</p>"},
                    {"id": 11, "post_number": 2, "cooked": "<p>楼下同学确认属实</p>", "score": 5},
                ]},
                "highest_post_number": 2,
            }

        client = Mock()
        client.latest_topics.return_value = []
        client.latest_activity_topics.return_value = []
        client.get_json.side_effect = fake_get_json
        client.get_topic.side_effect = fake_get_topic

        settings = SimpleNamespace(
            ai=SimpleNamespace(confidence_threshold=0.6, timeout_seconds=12),
            shuiyuan=SimpleNamespace(timeout_seconds=5, strong_negative_terms=["食物中毒"]),
            high_risk_terms=["套取经费"], urgent_terms=[], negative_terms=[],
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
            result = collector.collect()

        admitted_ids = {item["id"] for item in result["items"]}
        self.assertEqual(admitted_ids, {"101", "102", "103"})
        self.assertEqual(result["stats"]["lanes"], 6)
        self.assertEqual(result["stats"]["totalLanes"], 6)

        rec_101 = next(rec for rec in captured_records if rec.source_post_id == "topic-101")
        self.assertIn("主楼为图片", rec_101.content_text)
        self.assertEqual(rec_101.source_payload["category"], "校园生活")
        self.assertEqual(len(rec_101.source_payload["comments"]), 1)
        self.assertIn("闵行食堂", rec_101.source_payload["comments"][0]["content"])
