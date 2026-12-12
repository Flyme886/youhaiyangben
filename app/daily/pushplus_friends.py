"""PushPlus friend subscriptions: one QR scan binds a user's chosen colleges to their friend token.

Flow: the mini program saves colleges -> we ask PushPlus for a friend QR code carrying a one-time
bind code -> the user scans it -> PushPlus calls back `add_friend` with that code and the friend
token -> the morning job sends each friend a personalised edition with `to=<friend token>`.
"""

import json
import os
import re
import secrets
import threading
from time import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..db import connect
from .colleges import normalize

API = "https://www.pushplus.plus"
BIND_TTL = 7 * 24 * 3600
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,128}")
CODE_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")

_key_lock = threading.Lock()
_key_cache: dict[str, float | str] = {"key": "", "expires": 0.0}


class PushPlusUnavailable(RuntimeError):
    pass


def ensure_schema() -> None:
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pushplus_friends (
                openid TEXT NOT NULL PRIMARY KEY,
                colleges TEXT NOT NULL DEFAULT '[]',
                friend_token TEXT,
                bind_code TEXT UNIQUE,
                bind_expires INTEGER NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
            )
            """
        )


def _row(openid: str) -> dict | None:
    ensure_schema()
    with connect() as conn:
        return conn.execute("SELECT * FROM pushplus_friends WHERE openid = ?", (openid,)).fetchone()


def get_preferences(openid: str) -> dict:
    row = _row(openid)
    return {
        "colleges": normalize(json.loads(row["colleges"])) if row else [],
        "bound": bool(row and row["friend_token"]),
    }


def set_colleges(openid: str, colleges: list[str]) -> dict:
    codes = normalize(colleges)
    ensure_schema()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO pushplus_friends (openid, colleges) VALUES (?, ?)
            ON CONFLICT(openid) DO UPDATE SET colleges = excluded.colleges
            """,
            (openid, json.dumps(codes)),
        )
    return get_preferences(openid)


def issue_bind_code(openid: str) -> str:
    code = secrets.token_urlsafe(24)
    ensure_schema()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO pushplus_friends (openid, bind_code, bind_expires) VALUES (?, ?, ?)
            ON CONFLICT(openid) DO UPDATE SET bind_code = excluded.bind_code, bind_expires = excluded.bind_expires
            """,
            (openid, code, int(time()) + BIND_TTL),
        )
    return code


def bind_friend(code: str, friend_token: str) -> bool:
    """Attach a friend token to whoever owns the (unexpired) bind code. One code binds once."""
    if not CODE_RE.fullmatch(code or "") or not TOKEN_RE.fullmatch(friend_token or ""):
        return False
    ensure_schema()
    with connect() as conn:
        # 同一个好友令牌只归属一个小程序用户，换号扫码时从旧记录上摘掉。
        conn.execute(
            "UPDATE pushplus_friends SET friend_token = NULL WHERE friend_token = ? AND bind_code IS NOT ?",
            (friend_token, code),
        )
        return bool(conn.execute(
            """
            UPDATE pushplus_friends SET friend_token = ?, bind_code = NULL, bind_expires = 0, enabled = 1
            WHERE bind_code = ? AND bind_expires > ?
            """,
            (friend_token, code, int(time())),
        ).rowcount)


def friend_recipients() -> list[dict]:
    ensure_schema()
    with connect() as conn:
        rows = conn.execute(
            "SELECT openid, friend_token, colleges FROM pushplus_friends "
            "WHERE enabled = 1 AND friend_token IS NOT NULL ORDER BY openid"
        ).fetchall()
    return [{"openid": r["openid"], "token": r["friend_token"], "colleges": normalize(json.loads(r["colleges"]))}
            for r in rows]


# ── PushPlus open API ────────────────────────────────────────────────────────

def configured() -> bool:
    return bool(os.environ.get("PUSHPLUS_TOKEN") and os.environ.get("PUSHPLUS_SECRET_KEY"))


def _call(request: Request) -> dict:
    with urlopen(request, timeout=15) as response:
        reply = json.load(response)
    if reply.get("code") != 200:
        raise PushPlusUnavailable(f"PushPlus 业务码 {reply.get('code')}")
    return reply.get("data") or {}


def access_key() -> str:
    with _key_lock:
        if _key_cache["key"] and float(_key_cache["expires"]) > time() + 60:
            return str(_key_cache["key"])
        if not configured():
            raise PushPlusUnavailable("未配置 PUSHPLUS_TOKEN / PUSHPLUS_SECRET_KEY")
        data = _call(Request(
            f"{API}/api/common/openApi/getAccessKey",
            data=json.dumps({"token": os.environ["PUSHPLUS_TOKEN"],
                             "secretKey": os.environ["PUSHPLUS_SECRET_KEY"]}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        ))
        ttl = int(data.get("expireIn") or data.get("expiresIn") or 7200)
        _key_cache.update(key=data["accessKey"], expires=time() + ttl)
        return str(_key_cache["key"])


def friend_qr_png(bind_code: str) -> bytes:
    """Ask PushPlus for a friend QR carrying the bind code and return the PNG bytes."""
    query = urlencode({"content": bind_code, "second": BIND_TTL, "scanCount": 1})
    data = _call(Request(f"{API}/api/open/friend/getQrCode?{query}", headers={"access-key": access_key()}))
    url = data.get("qrCodeImgUrl") or data.get("qrCodeUrl") or ""
    if not url.startswith("https://"):
        raise PushPlusUnavailable("PushPlus 未返回二维码地址")
    with urlopen(url, timeout=15) as response:
        return response.read()
