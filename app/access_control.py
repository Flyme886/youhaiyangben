"""
小程序功能积木权限与口令/专属码管理。

设计原则
--------
1. 每个用户（openid）只存两样状态：`is_admin` + `features` 列表。
2. 未绑定过的新用户（含微信审核员）默认拥有 DEFAULT_FEATURE（订阅日报），
   避免空壳页导致审核被拒。
3. 管理员（is_admin=True、WX_ADMIN_OPENIDS 环境变量、或网页端 password 登录）
   自动拥有全部功能（含未来新增的功能）。
4. 扫码（scene）与小程序内输口令共用同一套 redeem_code 通道：
   校验数据库表 `wx_access_codes` 或环境变量 `WX_ACCESS_CODES_JSON`。
   绝不在代码里硬编码任何真实口令。
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from datetime import datetime
from typing import Any

from .db import connect

# --------------------------------------------------------------------------
# 功能注册表（顺序即 TabBar 展示顺序；未来新增功能直接追加一条即可）
# --------------------------------------------------------------------------

FEATURE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "key": "tasks",
        "label": "有害样本",
        "page": "pages/tasks/tasks",
        "default": False,
    },
    {
        "key": "statement",
        "label": "声明研判",
        "page": "pages/statement/statement",
        "default": False,
    },
    {
        "key": "daily",
        "label": "舆情日报",
        "page": "pages/daily/daily",
        "default": False,
    },
    {
        "key": "daily_subscription",
        "label": "订阅日报",
        "page": "pages/daily-subscription/daily-subscription",
        "default": True,
    },
)

FEATURE_KEYS: tuple[str, ...] = tuple(item["key"] for item in FEATURE_CATALOG)
FEATURE_BY_KEY: dict[str, dict[str, Any]] = {item["key"]: item for item in FEATURE_CATALOG}
DEFAULT_FEATURES: tuple[str, ...] = tuple(item["key"] for item in FEATURE_CATALOG if item.get("default"))
DEFAULT_PAGE: str = FEATURE_BY_KEY["daily_subscription"]["page"]


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _normalize_features(raw: Any) -> list[str]:
    """过滤未知 key 并按注册表顺序去重。"""
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = [part.strip() for part in raw.split(",") if part.strip()]
    if not isinstance(raw, (list, tuple, set)):
        return []
    wanted = {str(item).strip() for item in raw if str(item).strip()}
    if "*" in wanted or "all" in wanted:
        return list(FEATURE_KEYS)
    return [key for key in FEATURE_KEYS if key in wanted]


def _env_admin_openids() -> set[str]:
    raw = os.environ.get("WX_ADMIN_OPENIDS", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def _env_access_codes() -> dict[str, dict[str, Any]]:
    """
    支持通过环境变量 WX_ACCESS_CODES_JSON 配置静态口令，格式例如：
      {"CODE_A": ["tasks"], "CODE_ADMIN": ["*"]}
    或带详情：
      {"CODE_A": {"features": ["tasks"], "label": "有害样本", "grant_admin": false}}
    """
    raw = os.environ.get("WX_ACCESS_CODES_JSON", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for code, spec in parsed.items():
        clean_code = str(code).strip()
        if not clean_code:
            continue
        if isinstance(spec, list):
            grant_admin = "*" in spec or "admin" in spec
            features = list(FEATURE_KEYS) if grant_admin else _normalize_features(spec)
            out[clean_code] = {
                "code": clean_code,
                "label": "",
                "grant_admin": grant_admin,
                "features": features,
            }
        elif isinstance(spec, dict):
            grant_admin = bool(spec.get("grant_admin")) or "*" in (spec.get("features") or [])
            features = list(FEATURE_KEYS) if grant_admin else _normalize_features(spec.get("features"))
            out[clean_code] = {
                "code": clean_code,
                "label": str(spec.get("label") or ""),
                "grant_admin": grant_admin,
                "features": features,
            }
    return out


# --------------------------------------------------------------------------
# 数据库初始化（幂等）
# --------------------------------------------------------------------------


def ensure_access_schema() -> None:
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wx_user_access (
                openid TEXT PRIMARY KEY,
                is_admin INTEGER NOT NULL DEFAULT 0,
                features_json TEXT NOT NULL DEFAULT '[]',
                include_default INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """
        )
        # 兼容早期无 include_default 列
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(wx_user_access)").fetchall()}
        if "include_default" not in columns:
            conn.execute("ALTER TABLE wx_user_access ADD COLUMN include_default INTEGER NOT NULL DEFAULT 1")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wx_access_codes (
                code TEXT PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                grant_admin INTEGER NOT NULL DEFAULT 0,
                features_json TEXT NOT NULL DEFAULT '[]',
                exclusive INTEGER NOT NULL DEFAULT 0,
                max_uses INTEGER NOT NULL DEFAULT 0,
                used_count INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        code_cols = {row["name"] for row in conn.execute("PRAGMA table_info(wx_access_codes)").fetchall()}
        if "exclusive" not in code_cols:
            conn.execute("ALTER TABLE wx_access_codes ADD COLUMN exclusive INTEGER NOT NULL DEFAULT 0")


# --------------------------------------------------------------------------
# 权限读取与判定
# --------------------------------------------------------------------------


def _pick_default_page(features: list[str], is_admin: bool) -> str:
    if not features:
        return DEFAULT_PAGE
    # 管理员或只开通了订阅日报时，优先落订阅日报（若存在）或首个功能
    if is_admin:
        return FEATURE_BY_KEY["tasks"]["page"] if "tasks" in features else FEATURE_BY_KEY[features[0]]["page"]
    if len(features) == 1:
        return FEATURE_BY_KEY[features[0]]["page"]
    if "daily_subscription" in features:
        return FEATURE_BY_KEY["daily_subscription"]["page"]
    return FEATURE_BY_KEY[features[0]]["page"]


def get_user_access(openid: str, source: str = "wechat") -> dict[str, Any]:
    """计算指定身份的最终权限快照。"""
    # 网页端管理员登录后签发的 password token 视为全权限管理员
    if source == "password":
        features = list(FEATURE_KEYS)
        return {
            "is_admin": True,
            "features": features,
            "default_page": _pick_default_page(features, True),
            "catalog": list(FEATURE_CATALOG),
        }

    clean_openid = (openid or "").strip()
    if clean_openid and clean_openid in _env_admin_openids():
        features = list(FEATURE_KEYS)
        return {
            "is_admin": True,
            "features": features,
            "default_page": _pick_default_page(features, True),
            "catalog": list(FEATURE_CATALOG),
        }

    row = None
    if clean_openid:
        try:
            with connect() as conn:
                row = conn.execute(
                    "SELECT openid, is_admin, features_json, include_default FROM wx_user_access WHERE openid = ?",
                    (clean_openid,),
                ).fetchone()
        except sqlite3.OperationalError:
            ensure_access_schema()
            row = None

    if row and int(row["is_admin"] or 0) == 1:
        features = list(FEATURE_KEYS)
        return {
            "is_admin": True,
            "features": features,
            "default_page": _pick_default_page(features, True),
            "catalog": list(FEATURE_CATALOG),
        }

    stored_features = _normalize_features(row["features_json"]) if row else []
    include_default = True if row is None else bool(int(row["include_default"]))

    merged = set(stored_features)
    if include_default:
        merged.update(DEFAULT_FEATURES)

    ordered = [key for key in FEATURE_KEYS if key in merged]
    if not ordered:
        # 兜底：避免出现零功能死锁
        ordered = list(DEFAULT_FEATURES)

    return {
        "is_admin": False,
        "features": ordered,
        "default_page": _pick_default_page(ordered, False),
        "catalog": list(FEATURE_CATALOG),
    }


def has_feature(openid: str, feature: str, source: str = "wechat") -> bool:
    access = get_user_access(openid, source=source)
    return bool(access["is_admin"] or feature in access["features"])


# --------------------------------------------------------------------------
# 权限修改 & 口令/专属码兑换
# --------------------------------------------------------------------------


def set_user_access(
    openid: str,
    *,
    is_admin: bool = False,
    features: list[str] | None = None,
    include_default: bool = True,
) -> dict[str, Any]:
    clean_openid = (openid or "").strip()
    if not clean_openid:
        raise ValueError("openid 不能为空")
    norm = _normalize_features(features or [])
    now = _now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO wx_user_access (openid, is_admin, features_json, include_default, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(openid) DO UPDATE SET
                is_admin = excluded.is_admin,
                features_json = excluded.features_json,
                include_default = excluded.include_default,
                updated_at = excluded.updated_at
            """,
            (
                clean_openid,
                1 if is_admin else 0,
                json.dumps(norm, ensure_ascii=False),
                1 if include_default else 0,
                now,
            ),
        )
    return get_user_access(clean_openid)


def list_users_access() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT openid, is_admin, features_json, include_default, updated_at "
            "FROM wx_user_access ORDER BY updated_at DESC"
        ).fetchall()
    result = []
    for row in rows:
        result.append(
            {
                "openid": row["openid"],
                "is_admin": bool(int(row["is_admin"] or 0)),
                "features": _normalize_features(row["features_json"]),
                "include_default": bool(int(row["include_default"])),
                "updated_at": row["updated_at"],
            }
        )
    return result


def create_access_code(
    *,
    code: str | None = None,
    label: str = "",
    features: list[str] | None = None,
    grant_admin: bool = False,
    exclusive: bool = False,
    max_uses: int = 0,
    expires_at: str = "",
) -> dict[str, Any]:
    """创建口令或专属二维码 scene。exclusive=True 表示扫码后只看这组功能（不叠加默认功能）。"""
    clean_code = (code or "").strip() or secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
    norm = list(FEATURE_KEYS) if grant_admin else _normalize_features(features or [])
    if not grant_admin and not norm:
        raise ValueError("请至少选择一个功能")
    now = _now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO wx_access_codes
                (code, label, grant_admin, features_json, exclusive, max_uses, used_count, expires_at, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, 1, ?)
            ON CONFLICT(code) DO UPDATE SET
                label = excluded.label,
                grant_admin = excluded.grant_admin,
                features_json = excluded.features_json,
                exclusive = excluded.exclusive,
                max_uses = excluded.max_uses,
                expires_at = excluded.expires_at,
                enabled = 1
            """,
            (
                clean_code,
                label.strip(),
                1 if grant_admin else 0,
                json.dumps(norm, ensure_ascii=False),
                1 if exclusive else 0,
                max(0, int(max_uses or 0)),
                (expires_at or "").strip(),
                now,
            ),
        )
    return {
        "code": clean_code,
        "label": label.strip(),
        "grant_admin": bool(grant_admin),
        "features": norm,
        "exclusive": bool(exclusive),
        "max_uses": max(0, int(max_uses or 0)),
        "used_count": 0,
        "expires_at": (expires_at or "").strip(),
        "enabled": True,
        "created_at": now,
    }


def list_access_codes() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT code, label, grant_admin, features_json, exclusive, max_uses, used_count, expires_at, enabled, created_at "
            "FROM wx_access_codes ORDER BY created_at DESC"
        ).fetchall()
    return [
        {
            "code": row["code"],
            "label": row["label"],
            "grant_admin": bool(int(row["grant_admin"] or 0)),
            "features": _normalize_features(row["features_json"]),
            "exclusive": bool(int(row["exclusive"] or 0)),
            "max_uses": int(row["max_uses"] or 0),
            "used_count": int(row["used_count"] or 0),
            "expires_at": row["expires_at"] or "",
            "enabled": bool(int(row["enabled"] or 0)),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def disable_access_code(code: str) -> bool:
    clean_code = (code or "").strip()
    if not clean_code:
        return False
    with connect() as conn:
        cur = conn.execute("UPDATE wx_access_codes SET enabled = 0 WHERE code = ?", (clean_code,))
    return cur.rowcount > 0


class AccessCodeError(ValueError):
    """口令无效、过期或次数耗尽。"""


def redeem_code(openid: str, raw_code: str, *, source: str = "wechat") -> dict[str, Any]:
    """
    校验并兑换口令（或专属码 scene），将对应功能追加（或按 exclusive 模式设定）给该 openid。
    返回 {"access": ..., "newly_unlocked": [...], "target_page": ...}。
    """
    clean_openid = (openid or "").strip()
    clean_code = (raw_code or "").strip()
    if not clean_openid:
        raise AccessCodeError("当前身份暂不支持绑定")
    if not clean_code:
        raise AccessCodeError("口令无效")

    before = get_user_access(clean_openid, source=source)
    before_set = set(before["features"])

    grant_admin = False
    grant_features: list[str] = []
    exclusive = False
    from_db = False

    with connect() as conn:
        row = conn.execute(
            "SELECT code, grant_admin, features_json, exclusive, max_uses, used_count, expires_at, enabled "
            "FROM wx_access_codes WHERE code = ?",
            (clean_code,),
        ).fetchone()

        if row is not None:
            from_db = True
            if int(row["enabled"] or 0) != 1:
                raise AccessCodeError("口令已失效")
            expires_at = (row["expires_at"] or "").strip()
            if expires_at:
                try:
                    if datetime.fromisoformat(expires_at) < datetime.now():
                        raise AccessCodeError("口令已过期")
                except ValueError:
                    pass
            max_uses = int(row["max_uses"] or 0)
            used_count = int(row["used_count"] or 0)
            if max_uses > 0 and used_count >= max_uses:
                raise AccessCodeError("口令已达到使用上限")

            grant_admin = bool(int(row["grant_admin"] or 0))
            grant_features = _normalize_features(row["features_json"])
            exclusive = bool(int(row["exclusive"] or 0))
        else:
            env_codes = _env_access_codes()
            # 常量时间比对，避免通过响应时间猜测口令
            matched_spec = None
            for candidate, spec in env_codes.items():
                if secrets.compare_digest(candidate, clean_code):
                    matched_spec = spec
                    break
            if matched_spec is None:
                raise AccessCodeError("口令无效")
            grant_admin = bool(matched_spec.get("grant_admin"))
            grant_features = _normalize_features(matched_spec.get("features"))
            exclusive = bool(matched_spec.get("exclusive"))

        # 读取现有用户记录，合并权限
        user_row = conn.execute(
            "SELECT is_admin, features_json, include_default FROM wx_user_access WHERE openid = ?",
            (clean_openid,),
        ).fetchone()

        existing_admin = bool(int(user_row["is_admin"] or 0)) if user_row else False
        existing_features = _normalize_features(user_row["features_json"]) if user_row else []
        existing_include_default = True if user_row is None else bool(int(user_row["include_default"]))

        new_admin = existing_admin or grant_admin
        if exclusive and not existing_admin and not existing_features:
            # 首次扫独占型专属码：只开放该码指定的功能，不叠加默认功能
            new_include_default = False
            new_features = list(grant_features)
        else:
            new_include_default = existing_include_default
            new_features = _normalize_features(list(set(existing_features) | set(grant_features)))

        now = _now_iso()
        conn.execute(
            """
            INSERT INTO wx_user_access (openid, is_admin, features_json, include_default, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(openid) DO UPDATE SET
                is_admin = excluded.is_admin,
                features_json = excluded.features_json,
                include_default = excluded.include_default,
                updated_at = excluded.updated_at
            """,
            (
                clean_openid,
                1 if new_admin else 0,
                json.dumps(new_features, ensure_ascii=False),
                1 if new_include_default else 0,
                now,
            ),
        )

        if from_db:
            conn.execute(
                "UPDATE wx_access_codes SET used_count = used_count + 1 WHERE code = ?",
                (clean_code,),
            )

    after = get_user_access(clean_openid, source=source)
    newly_unlocked = [key for key in after["features"] if key not in before_set]

    # 若本次解锁了特定功能，优先跳去刚解锁的第一个功能；否则跳默认页
    if newly_unlocked:
        target_page = FEATURE_BY_KEY[newly_unlocked[0]]["page"]
    elif grant_features and grant_features[0] in FEATURE_BY_KEY:
        target_page = FEATURE_BY_KEY[grant_features[0]]["page"]
    else:
        target_page = after["default_page"]

    return {
        "ok": True,
        "newly_unlocked": newly_unlocked,
        "target_page": target_page,
        "access": after,
    }
