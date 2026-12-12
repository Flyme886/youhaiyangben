import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api_daily_subscription import router
from app.daily import morning, pushplus
from app.daily import pushplus_friends as friends
from app.daily.colleges import tag_colleges
from app.wechat_auth import issue_token


class CollegeSubscriptionTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.temp = Path(temp)
        self.enterContext(patch("app.db.settings", SimpleNamespace(database_path=self.temp / "app.db")))
        self.enterContext(patch.dict(os.environ, {"PUSHPLUS_CALLBACK_SECRET": "s" * 32}))
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app))
        token, _ = issue_token("openid_one")
        self.auth = {"Authorization": f"Bearer {token}"}

    def test_tagging_only_for_sjtu_channel(self):
        self.assertEqual(tag_colleges("电院与安泰联合举办论坛"), ["seiee", "acem"])
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            items = morning.summarize_public_news([
                {"channel": "sjtu", "title": "瑞金医院新进展", "text": "", "url": "u1"},
                {"channel": "university", "title": "某大学医学院", "text": "", "url": "u2"},
            ])
        self.assertEqual([i["colleges"] for i in items], [["med"], []])

    def test_preferences_and_callback_binding(self):
        url = "/api/wx/daily-reports/colleges"
        self.assertEqual(self.client.put(url, headers=self.auth, json={"colleges": ["nope"]}).status_code, 422)
        state = self.client.put(url, headers=self.auth, json={"colleges": ["med", "seiee", "med"]}).json()
        self.assertEqual(state, {"colleges": ["seiee", "med"], "bound": False})
        code = friends.issue_bind_code("openid_one")
        event = {"event": "add_friend", "qrCode": code, "friendInfo": {"token": "f" * 32}}
        cb = "/api/wx/daily-reports/pushplus-callback/"
        self.assertEqual(self.client.post(cb + "wrong", json=event).status_code, 404)
        self.assertEqual(self.client.post(cb + "s" * 32, json=event).json()["code"], 200)
        self.assertTrue(self.client.get(url, headers=self.auth).json()["bound"])
        # 绑定码只能用一次
        self.assertFalse(friends.bind_friend(code, "g" * 32))
        self.assertEqual(friends.friend_recipients(),
                         [{"openid": "openid_one", "token": "f" * 32, "colleges": ["seiee", "med"]}])

    def test_college_groups_and_corrected_names(self):
        data = self.client.get("/api/wx/daily-reports/colleges", headers=self.auth).json()
        self.assertEqual(
            [g["name"] for g in data["groups"]],
            ["工科", "理科", "生命科学", "人文社科", "国际化办学", "交叉学科", "研究院·基础研究"],
        )
        flat = [opt for group in data["groups"] for opt in group["options"]]
        self.assertEqual(flat, data["options"])
        self.assertEqual(len(flat), 50)
        by_code = {opt["code"]: opt["name"] for opt in flat}
        self.assertEqual(by_code["umji"], "浦江国际学院")
        self.assertEqual(by_code["icci"], "国际文化创意产业学院")
        self.assertEqual(by_code["cs"], "计算机学院（网络空间安全学院、密码学院）")
        self.assertEqual(by_code["ic"], "集成电路学院（信息与电子工程学院）")
        self.assertEqual(tag_colleges("中英国际低碳学院与李政道研究所合作"), ["lcc", "tdli"])
        self.assertEqual(tag_colleges("密西根学院校友返校"), ["umji"])

    def test_personalised_payload(self):
        edition = {"editionDate": "2026-12-12", "newsDate": "2026-12-11", "shuiyuan": {"items": []}, "news": [
            {"channel": "sjtu", "summary": "电院新闻", "url": "https://a/1", "colleges": ["seiee"]},
            {"channel": "sjtu", "summary": "全校新闻", "url": "https://a/2", "colleges": []},
        ]}
        payload = pushplus.make_payload(edition, "t", ["seiee"], to="f" * 32)
        self.assertNotIn("topic", payload)
        self.assertEqual(payload["to"], "f" * 32)
        content = payload["content"]
        self.assertLess(content.index("电院新闻"), content.index("全校新闻"))
        self.assertEqual(content.count("电院新闻"), 1)
        self.assertNotIn("你关注的学院", pushplus.make_payload(edition, "t")["content"])

    def test_main_sends_group_then_each_friend_once(self):
        friends.set_colleges("openid_one", ["seiee"])
        friends.bind_friend(friends.issue_bind_code("openid_one"), "f" * 32)
        creds = self.temp / "creds"
        creds.mkdir()
        (creds / "pushplus.token").write_text("t" * 32)
        state = self.temp / "state"
        state.mkdir()
        edition = {"editionDate": "2026-12-12", "newsDate": "2026-12-11", "shuiyuan": {"items": []}, "news": []}
        sent = []

        def fake_urlopen(request, timeout):
            sent.append(json.loads(request.data))
            response = MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = json.dumps({"code": 200, "data": f"receipt{len(sent):04d}"}).encode()
            return response

        with (
            patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(creds), "STATE_DIRECTORY": str(state)}),
            patch.object(pushplus, "read_edition", return_value=edition),
            patch.object(pushplus, "save_edition", side_effect=lambda d, e: e),
            patch.object(pushplus, "urlopen", side_effect=fake_urlopen),
            patch.object(pushplus.sys, "argv", ["pushplus"]),
        ):
            self.assertEqual(pushplus.main(), 0)
            self.assertEqual(pushplus.main(), 0)
        self.assertEqual(len(sent), 2)
        self.assertIn("topic", sent[0])
        self.assertEqual(sent[1]["to"], "f" * 32)

    def test_water_colleges_in_pushplus_and_h5_page(self):
        edition = {
            "editionDate": "2026-12-12", "newsDate": "2026-12-11", "news": [],
            "shuiyuan": {"updatedAt": "2026-12-12T08:00:00+08:00", "items": [
                {"id": "101", "category": "校园服务", "preview": "全校线索", "reason": "一般", "publishedAt": "12-12 08:00", "colleges": []},
                {"id": "102", "category": "科研合规", "preview": "电院线索", "reason": "关注", "publishedAt": "12-12 08:00", "colleges": ["seiee"]},
            ]},
        }
        content = pushplus.make_payload(edition, "t", ["seiee"], to="f" * 32)["content"]
        self.assertIn("其中 1 条涉及你关注的学院", content)
        self.assertIn("?date=2026-12-12&colleges=seiee", content)
        with patch("app.api_daily_subscription.read_shuiyuan_snapshot", return_value=edition["shuiyuan"]):
            page = self.client.get("/api/wx/daily-reports/shuiyuan?colleges=seiee")
        self.assertEqual(page.status_code, 200)
        self.assertIn("已置顶关注学院：电子信息与电气工程学院", page.text)
        self.assertLess(page.text.index("电院线索"), page.text.index("全校线索"))


if __name__ == "__main__":
    unittest.main()
