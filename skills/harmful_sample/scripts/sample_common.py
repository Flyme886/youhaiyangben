# -*- coding: utf-8 -*-
"""样本链路共用的小工具：链接唯一键、标题归一化、读取各种清单 / 已交付 Word 里的链接。

queue_table.py 和 build_docx.py 共用，保证「同一条样本」在各处的判定口径一致。
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

# 抖音视频 ID 固定 19 位；share/video、video、iesdouyin 都归到同一个键
_DOUYIN_RE = re.compile(r"(?:douyin|iesdouyin)\.com/(?:share/)?(?:video|note)/(\d{19})")
_TITLE_DROP = re.compile(r"[\s\W_]+", re.UNICODE)
_EMOJI_TAG = re.compile(r"\[[^\[\]]{1,8}\]")
_AT_PREFIX = re.compile(r"^@[^:：]{1,30}[:：]\s*")

# 抓取状态：哪些算「有效样本」，哪些算「确认失效」（不必再抓）
# not_douyin_video / unsupported 只说明「这个脚本不支持这个链接」，换脚本还能抓，不算失效
USABLE_STATUSES = {"ok", "deleted", "usable", "needs_review"}
INVALID_STATUSES = {"video_deleted", "not_found", "no_comment_panel", "no_text"}


def url_key(url) -> str:
    """链接唯一键：抖音用 dy:<19 位视频 ID>，其余用去掉首尾空白和末尾斜杠的完整 URL。"""
    u = str(url or "").strip()
    m = _DOUYIN_RE.search(u)
    if m:
        return "dy:" + m.group(1)
    return u.rstrip("/")


def douyin_capture_url(url) -> str:
    """抓取用的抖音链接：share/video 会先跳验证码中间页，统一改成 www.douyin.com/video/<id>。"""
    m = _DOUYIN_RE.search(str(url or ""))
    return f"https://www.douyin.com/video/{m.group(1)}" if m else str(url or "").strip()


def norm_title(text, limit: int = 24) -> str:
    """标题归一化（与 ego 抓取脚本的 norm 一致）：去 @前缀、[表情]、空白和标点，取前 limit 字。"""
    s = _AT_PREFIX.sub("", str(text or ""))
    s = _EMOJI_TAG.sub("", s)
    s = _TITLE_DROP.sub("", s)
    return s[:limit]


def load_manifest(path: Path) -> list[dict]:
    """读 links_manifest / screenshots_manifest（{"items": [...]} 或直接是列表）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("items", []) if isinstance(data, dict) else data


def manifest_meta(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("meta", {}) if isinstance(data, dict) else {}


def docx_links(path: Path) -> list[str]:
    """按出现顺序取出 Word 正文里的所有 http 链接（已交付批次用它做对账）。"""
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    text = re.sub(r"<[^>]+>", "\n", xml)
    return re.findall(r"https?://[^\s<>\"']+", text)


def docx_keys(paths) -> set[str]:
    keys: set[str] = set()
    for p in paths:
        keys.update(url_key(u) for u in docx_links(Path(p)))
    return keys
