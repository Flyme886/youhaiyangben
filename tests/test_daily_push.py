import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.daily import push
from app.daily.subscriptions import bind_recipient, ensure_schema, set_subscription


class DailyPushTests(unittest.TestCase):
    day = date(2026, 12, 2)

    def test_shanghai_yesterday_and_section_boundaries(self):
        self.assertEqual(push.previous_day(datetime(2026, 12, 2, 17, tzinfo=timezone.utc)), self.day)
        stats = {
            channel: {"eligible": count, "candidates": count}
            for channel, count in (("sjtu", 5), ("university", 7), ("science_edu", 3))
        }
        items = [
            {"channel": "sjtu", "title": "交大不公开标题", "text": "交大不公开正文"},
            {"channel": "university", "title": "只保留高校标题", "text": "隐藏高校正文"},
            {"channel": "science_edu", "title": "科教标题", "text": "显示科教摘要。下一句。第三句省略。"},
        ]
        text = push.build_digest(self.day, {"selectionStats": stats, "items": items})
        self.assertIn("高校群｜共 7 条", text)
        self.assertIn("交大版｜共 5 条", text)
        self.assertIn("只保留高校标题", text)
        self.assertIn("显示科教摘要。下一句。", text)
        for hidden in ("交大不公开标题", "交大不公开正文", "隐藏高校正文", "第三句省略"):
            self.assertNotIn(hidden, text)
        big = [
            {"channel": "science_edu", "text": "🔬" * 1000} for _ in range(2)
        ] + [
            {"channel": "university", "title": "校" * 1000} for _ in range(3)
        ]
        self.assertLessEqual(len(push.build_digest(self.day, {"selectionStats": stats, "items": big}).encode()), 2048)
        for channel in stats.values():
            channel["candidates"] = 0
        with self.assertRaises(ValueError):
            push.build_digest(self.day, {"selectionStats": stats, "items": []})

    def test_repeat_and_opt_out(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("app.db.settings", SimpleNamespace(database_path=Path(temp) / "db.sqlite")))
        ensure_schema()
        push.ensure_delivery_schema()
        bind_recipient("openid_one", "wecom_one")
        self.assertEqual(push.recipients(), [])
        set_subscription("openid_one", True)
        self.assertEqual(push.recipients(), ["wecom_one"])
        self.assertTrue(push.reserve_delivery(self.day, "wecom_one"))
        self.assertFalse(push.reserve_delivery(self.day, "wecom_one"))
        push.finish_delivery(self.day, "wecom_one", accepted=False)
        self.assertTrue(push.reserve_delivery(self.day, "wecom_one"))
        push.finish_delivery(self.day, "wecom_one", accepted=True)
        self.assertFalse(push.reserve_delivery(self.day, "wecom_one"))
        set_subscription("openid_one", False)
        self.assertFalse(push.reserve_delivery(date(2026, 12, 3), "wecom_one"))
