import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.daily import morning, pushplus


class MorningTests(unittest.TestCase):
    def test_only_public_news_and_coarse_water_metadata_leave(self):
        news = morning.public_news({"items": [
            {"channel": "sjtu", "title": "公开标题", "text": "正文", "url": "https://news.sjtu.edu.cn/jdyw/1.html?token=x"},
            {"channel": "sjtu", "title": "内部标题", "text": "内部正文", "url": "https://shuiyuan.sjtu.edu.cn/t/404"},
        ]})
        self.assertEqual([item["url"] for item in news], ["https://news.sjtu.edu.cn/jdyw/1.html"])
        self.assertEqual(morning.public_article_url("sjtu", "https://news.sjtu.edu.cn.example.com/p"), "")
        edition = {
            "editionDate": "2026-12-05", "newsDate": "2026-12-04",
            "news": [{"channel": "sjtu", "summary": "公开摘要 <测试>", "url": news[0]["url"]}],
            "shuiyuan": {"items": [
                {"id": "31337", "preview": "内部线索预览", "reason": "内部筛选原因", "category": "校园服务"},
                {"id": "31338", "preview": "内部线索", "category": "不应发出的私有标签"},
            ]},
        }
        content = pushplus.make_payload(edition, "test")["content"]
        self.assertIn("公开摘要 &lt;测试&gt;", content)
        self.assertIn("<h3>水源社区</h3>", content)
        self.assertIn("校园服务 1 条", content)
        self.assertIn("其他线索 1 条", content)
        self.assertIn("?date=2026-12-05", content)
        for value in ("31337", "31338", "内部", "不应发出", "shuiyuan.sjtu.edu.cn"):
            self.assertNotIn(value, content)

    def test_water_section_distinguishes_empty_and_unavailable(self):
        for water, message in (
            ({"items": []}, "本期暂无符合推送条件的水源线索。"),
            (None, "本期水源数据暂不可用。"),
        ):
            with self.subTest(water=water):
                edition = {
                    "editionDate": "2026-12-06",
                    "newsDate": "2026-12-05",
                    "news": [{"channel": "university", "url": "https://www.tsinghua.edu.cn/news/1", "summary": "公开新闻"}],
                    "shuiyuan": water,
                }
                content = pushplus.make_payload(edition, "test")["content"]
                self.assertIn(f"<h3>水源社区</h3><p>{message}</p>", content)
                self.assertNotIn("查看水源线索", content)

    def test_water_freshness_and_edition_stays_fixed(self):
        now = datetime.fromisoformat("2026-12-05T09:02:00+08:00")
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "water.json"
            source.write_text(json.dumps({
                "updatedAt": "2026-12-05T09:00:00+08:00",
                "items": [
                    {"id": "1", "noticeAt": "2026-12-04T09:03:00+08:00", "title": "水源题目", "reason": "原因",
                     "publishedAt": "12-04 09:03", "category": "科研合规", "reviewMode": "llm"},
                    {"id": "2", "noticeAt": "2026-12-04T09:02:00+08:00", "reviewMode": "llm"},
                    {"id": "3", "activityAt": "2026-12-04T09:03:00+08:00"},
                ],
            }))
            with patch.object(morning, "WATER_SOURCE", source), patch.object(morning, "EDITION_DIR", root / "editions"):
                snapshot = morning.morning_water(now)
                self.assertEqual([item["id"] for item in snapshot["items"]], ["1"])
                self.assertIsNone(morning.morning_water(datetime.fromisoformat("2026-12-05T09:36:00+08:00")))
                day = date(2026, 12, 5)
                self.assertEqual(morning.save_edition(day, snapshot), snapshot)
                self.assertEqual(morning.save_edition(day, {"items": []}), snapshot)
                self.assertEqual(morning.read_edition(day), snapshot)

    def test_water_only_sends_an_edition_and_empty_is_skipped_in_dry_run(self):
        water = {"items": [{"category": "校园服务", "preview": "内部详情"}]}
        for snapshot, expected in ((water, "查看水源线索"), ({"items": []}, "跳过晨报")):
            output = io.StringIO()
            with (
                patch.object(pushplus, "get_materials", return_value={"items": []}),
                patch.object(pushplus, "read_edition", return_value=None),
                patch.object(pushplus, "morning_water", return_value=snapshot),
                patch.object(pushplus, "save_edition") as save,
                patch.object(pushplus, "urlopen") as send,
                patch.object(pushplus.sys, "argv", ["pushplus", "--dry-run"]),
                redirect_stdout(output),
            ):
                self.assertEqual(pushplus.main(), 0)
                save.assert_not_called()
                send.assert_not_called()
            self.assertIn(expected, output.getvalue())
