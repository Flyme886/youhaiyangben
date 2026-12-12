"""功能积木权限隔离、口令/专属码解锁与管理员接口测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dataclasses import replace
from fastapi.testclient import TestClient

from app.access_control import (
    FEATURE_KEYS,
    create_access_code,
    ensure_access_schema,
    set_user_access,
)
from app.config import settings
from app.daily.subscriptions import ensure_schema as ensure_daily_subscription_schema
from app.db import init_db
from app.db_wx import ensure_schema
from app.main import app
from app.wechat_auth import issue_token


class AccessControlTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db_path = Path(self._tmp.name) / "test.db"
        self._patch_db = patch("app.db.settings", replace(settings, database_path=self._db_path))
        self._patch_db.start()
        init_db()
        ensure_schema()
        ensure_access_schema()
        ensure_daily_subscription_schema()
        self.client = TestClient(app)

    def tearDown(self):
        self._patch_db.stop()
        self._tmp.cleanup()

    def _auth(self, openid: str, source: str = "wechat") -> dict[str, str]:
        token, _ = issue_token(openid, source=source)
        return {"Authorization": f"Bearer {token}"}

    def test_default_user_only_sees_daily_subscription(self):
        headers = self._auth("user_default")
        me = self.client.get("/api/wx/me", headers=headers)
        self.assertEqual(me.status_code, 200)
        body = me.json()
        self.assertFalse(body["is_admin"])
        self.assertEqual(body["features"], ["daily_subscription"])
        self.assertEqual(body["default_page"], "pages/daily-subscription/daily-subscription")

        # 订阅日报接口允许访问
        self.assertEqual(self.client.get("/api/wx/daily-reports/subscription", headers=headers).status_code, 200)

        # 未开通的功能全部返回 403
        self.assertEqual(self.client.get("/api/wx/tasks", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/wx/statements/cases", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/wx/daily-reports/materials?date=2026-12-12", headers=headers).status_code, 403)

    def test_redeem_code_unlocks_new_feature_incrementally(self):
        create_access_code(code="UNLOCK_STMT", label="声明研判口令", features=["statement"])
        headers = self._auth("user_inc")

        # 解锁前 403
        self.assertEqual(self.client.get("/api/wx/statements/cases", headers=headers).status_code, 403)

        # 输入口令解锁
        res = self.client.post("/api/wx/access/redeem", json={"code": "UNLOCK_STMT"}, headers=headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["newly_unlocked"], ["statement"])
        self.assertEqual(data["target_page"], "pages/statement/statement")
        self.assertEqual(data["access"]["features"], ["statement", "daily_subscription"])

        # 解锁后声明研判可访问，样本抓取仍 403
        self.assertEqual(self.client.get("/api/wx/statements/cases", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/api/wx/tasks", headers=headers).status_code, 403)

    def test_exclusive_qr_code_isolates_single_feature(self):
        create_access_code(
            code="QR_ONLY_TASKS",
            label="样本抓取专属码",
            features=["tasks"],
            exclusive=True,
            max_uses=1,
        )
        headers = self._auth("user_exclusive")
        res = self.client.post("/api/wx/access/redeem", json={"code": "QR_ONLY_TASKS"}, headers=headers)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["access"]["features"], ["tasks"])
        self.assertEqual(body["access"]["default_page"], "pages/tasks/tasks")
        self.assertEqual(self.client.get("/api/wx/tasks", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/api/wx/daily-reports/subscription", headers=headers).status_code, 403)

        # 次数上限生效：第二人再扫被拒绝
        headers2 = self._auth("user_second")
        res2 = self.client.post("/api/wx/access/redeem", json={"code": "QR_ONLY_TASKS"}, headers=headers2)
        self.assertEqual(res2.status_code, 400)

    def test_admin_has_all_features_and_can_manage_codes(self):
        set_user_access("admin_openid", is_admin=True)
        admin_headers = self._auth("admin_openid")
        user_headers = self._auth("normal_user")

        me = self.client.get("/api/wx/me", headers=admin_headers).json()
        self.assertTrue(me["is_admin"])
        self.assertEqual(me["features"], list(FEATURE_KEYS))

        # 普通用户访问管理接口被拒
        self.assertEqual(self.client.get("/api/wx/admin/codes", headers=user_headers).status_code, 403)

        # 管理员创建、查看、禁用口令
        created = self.client.post(
            "/api/wx/admin/codes",
            json={"code": "DAILY_PASS", "label": "日报口令", "features": ["daily"]},
            headers=admin_headers,
        )
        self.assertEqual(created.status_code, 200)
        codes = self.client.get("/api/wx/admin/codes", headers=admin_headers).json()["items"]
        self.assertTrue(any(c["code"] == "DAILY_PASS" for c in codes))

        # 禁用后无法兑换
        self.assertEqual(self.client.delete("/api/wx/admin/codes/DAILY_PASS", headers=admin_headers).status_code, 200)
        redeem = self.client.post("/api/wx/access/redeem", json={"code": "DAILY_PASS"}, headers=user_headers)
        self.assertEqual(redeem.status_code, 400)

    def test_env_access_code_and_web_password_admin(self):
        with patch.dict(os.environ, {"WX_ACCESS_CODES_JSON": '{"ENV_ADMIN": ["*"]}'}):
            headers = self._auth("user_env")
            res = self.client.post("/api/wx/access/redeem", json={"code": "ENV_ADMIN"}, headers=headers)
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json()["access"]["is_admin"])

        # 网页端 password 登录签发的 token 保持全权限兼容
        web_headers = self._auth("", source="password")
        self.assertEqual(self.client.get("/api/wx/statements/cases", headers=web_headers).status_code, 200)


if __name__ == "__main__":
    unittest.main()
