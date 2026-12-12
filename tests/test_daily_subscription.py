import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api_daily_subscription import router
from app.daily.subscriptions import bind_recipient, ensure_schema
from app.wechat_auth import issue_token


class DailySubscriptionTests(unittest.TestCase):
    path = "/api/wx/daily-reports/subscription"

    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        settings = SimpleNamespace(database_path=Path(temp) / "app.db")
        self.enterContext(patch("app.db.settings", settings))
        ensure_schema()
        ensure_schema()
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app))
        owner_token, _ = issue_token("openid_one")
        other_token, _ = issue_token("openid_two")
        self.owner = {"Authorization": f"Bearer {owner_token}"}
        self.other = {"Authorization": f"Bearer {other_token}"}

    def test_auth_and_account_isolation(self):
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.assertEqual(self.client.put(self.path, json={"enabled": True}).status_code, 401)
        bind_recipient("openid_one", "wecom_one")
        self.assertEqual(self.client.get(self.path, headers=self.owner).json(), {"bound": True, "enabled": False})
        response = self.client.put(self.path, headers=self.other, json={"enabled": True})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get(self.path, headers=self.other).json(), {"bound": False, "enabled": False})
        for body in ({"enabled": True, "wecom_userid": "wecom_one"}, {"enabled": "true"}):
            self.assertEqual(self.client.put(self.path, headers=self.owner, json=body).status_code, 422)

    def test_toggle_and_rebinding(self):
        bind_recipient("openid_one", "wecom_one")
        for enabled in (True, True, False, True):
            response = self.client.put(self.path, headers=self.owner, json={"enabled": enabled})
            self.assertEqual(response.json(), {"bound": True, "enabled": enabled})
        bind_recipient("openid_one", "WECOM_ONE")
        self.assertTrue(self.client.get(self.path, headers=self.owner).json()["enabled"])
        with self.assertRaises(sqlite3.IntegrityError):
            bind_recipient("openid_two", "WECOM_ONE")
        with self.assertRaises(ValueError):
            bind_recipient("openid_two", "@all")
        bind_recipient("openid_one", "replacement")
        self.assertEqual(self.client.get(self.path, headers=self.owner).json(), {"bound": True, "enabled": False})

    def test_pushplus_invite_is_private_and_expires(self):
        path = "/api/wx/daily-reports/pushplus-invite"
        self.assertEqual(self.client.get(path).status_code, 401)
        with TemporaryDirectory() as root, patch("app.api_daily_subscription.BASE_DIR", Path(root)), \
                patch("app.api_daily_subscription.time", return_value=1800000000):
            folder = Path(root) / "data" / "pushplus-invite"
            folder.mkdir(parents=True)
            (folder / "1799999999.png").write_bytes(b"expired")
            self.assertEqual(self.client.get(path, headers=self.owner).status_code, 404)
            (folder / "1800000001.png").write_bytes(b"old")
            (folder / "1800000002.png").write_bytes(b"current")
            response = self.client.get(path, headers=self.owner)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "private, no-store")
            self.assertEqual(response.content, b"current")

    def test_shuiyuan_web_is_passwordless_and_escapes_items(self):
        path = "/api/wx/daily-reports/shuiyuan"
        snapshot = {
            "updatedAt": "2026-12-04T13:30:00+08:00",
            "items": [
                {"id": "1234", "title": "<script>题目</script>", "reason": "线索说明", "url": "javascript:alert(1)"},
                {"id": "../99", "title": "无效编号"},
            ],
        }
        with patch("app.api_daily_subscription.read_shuiyuan_snapshot", return_value=snapshot):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertIn('class="entry" href="https://shuiyuan.sjtu.edu.cn/t/1234"', response.text)
        self.assertIn("&lt;script&gt;题目&lt;/script&gt;", response.text)
        self.assertNotIn("javascript:alert(1)", response.text)
        self.assertNotIn("无效编号", response.text)
        self.assertNotIn("<form", response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(self.client.get("/api/wx/daily-reports/shuiyuan-risks").status_code, 401)

    def test_shuiyuan_dated_web_uses_edition_not_live_feed(self):
        path = "/api/wx/daily-reports/shuiyuan?date=2026-12-05"
        edition = {"shuiyuan": {"updatedAt": "2026-12-05T09:00:00+08:00", "items": [
            {"id": "333", "preview": "当期预览", "reason": "当期原因", "publishedAt": "12-04 18:00"},
        ]}}
        with (
            patch("app.api_daily_subscription.read_edition", return_value=edition),
            patch("app.api_daily_subscription.read_shuiyuan_snapshot") as live,
        ):
            response = self.client.get(path)
            live.assert_not_called()
        self.assertIn("2026-12-05 晨报快照", response.text)
        self.assertIn("当期预览", response.text)
        self.assertIn("查看最新线索", response.text)
        self.assertIn("https://shuiyuan.sjtu.edu.cn/t/333", response.text)
        with patch("app.api_daily_subscription.read_edition", return_value=None):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_shuiyuan_risk_detail_requires_auth_and_returns_body_and_replies(self):
        import json as _json

        with TemporaryDirectory() as root:
            base = Path(root)
            (base / "data").mkdir()
            (base / "data" / "shuiyuan-details.json").write_text(_json.dumps({
                "updatedAt": "2026-12-12T18:15:00+08:00",
                "items": {
                    "540523": {
                        "body": "主贴正文内容",
                        "replies": [{"floor": 2, "time": "12-11 20:30", "text": "二楼回复"}],
                        "updatedAt": "2026-12-12T18:15:00+08:00",
                    }
                },
            }, ensure_ascii=False), encoding="utf-8")
            with patch("app.api_daily_subscription.BASE_DIR", base):
                self.assertEqual(self.client.get("/api/wx/daily-reports/shuiyuan-risks/540523").status_code, 401)
                self.assertEqual(self.client.get("/api/wx/daily-reports/shuiyuan-risks/abc", headers=self.owner).status_code, 404)
                self.assertEqual(self.client.get("/api/wx/daily-reports/shuiyuan-risks/999999", headers=self.owner).status_code, 404)
                res = self.client.get("/api/wx/daily-reports/shuiyuan-risks/540523", headers=self.owner)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json()["body"], "主贴正文内容")
                self.assertEqual(res.json()["replies"][0]["floor"], 2)
