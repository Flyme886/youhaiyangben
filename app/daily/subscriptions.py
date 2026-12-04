"""Store server-verified WeCom recipients and their mini-program opt-in state."""

import argparse
import re
import sqlite3

from ..db import connect


def ensure_schema() -> None:
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_push_subscriptions (
                openid TEXT NOT NULL PRIMARY KEY,
                wecom_userid TEXT NOT NULL COLLATE NOCASE UNIQUE,
                enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1))
            )
            """
        )


def get_subscription(openid: str) -> dict[str, bool]:
    with connect() as conn:
        row = conn.execute(
            "SELECT enabled FROM daily_push_subscriptions WHERE openid = ?", (openid,)
        ).fetchone()
    return {"bound": row is not None, "enabled": bool(row and row["enabled"])}


def set_subscription(openid: str, enabled: bool) -> dict[str, bool]:
    with connect() as conn:
        updated = conn.execute(
            "UPDATE daily_push_subscriptions SET enabled = ? WHERE openid = ?",
            (int(enabled), openid),
        ).rowcount
    return {"bound": bool(updated), "enabled": bool(updated and enabled)}


def bind_recipient(openid: str, wecom_userid: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", openid):
        raise ValueError("微信 OpenID 格式无效")
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{1,64}", wecom_userid) or wecom_userid.lower() == "@all":
        raise ValueError("请指定单个企业微信成员账号")

    with connect() as conn:
        conn.execute(
            """
            INSERT INTO daily_push_subscriptions (openid, wecom_userid)
            VALUES (?, ?)
            ON CONFLICT(openid) DO UPDATE SET wecom_userid = excluded.wecom_userid, enabled = 0
            WHERE daily_push_subscriptions.wecom_userid <> excluded.wecom_userid COLLATE NOCASE
            """,
            (openid, wecom_userid),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在服务器上绑定已人工核验为同一人的微信和企业微信账号")
    parser.add_argument("openid", help="小程序登录用户的 OpenID")
    parser.add_argument("wecom_userid", help="企业微信通讯录成员账号")
    args = parser.parse_args()
    ensure_schema()
    try:
        bind_recipient(args.openid, args.wecom_userid)
    except ValueError as exc:
        parser.error(str(exc))
    except sqlite3.IntegrityError:
        parser.error("该企业微信成员已绑定其他微信账号")
    print("账号绑定成功。由本人在小程序会话中开启订阅。")
