"""Send the morning edition with public news and water-source counts."""

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from hashlib import sha256
from html import escape
from pathlib import Path
from time import sleep
from urllib.request import Request, urlopen

from fastapi import HTTPException

from .colleges import college_name, normalize
from .pushplus_friends import friend_recipients
from .morning import (
    CHANNELS, WATER_CATEGORIES, morning_water, public_article_url, public_news, read_edition, save_edition,
    summarize_public_news,
)
from .push import SHANGHAI, previous_day
from .sources import get_materials


SEND_URL = "https://www.pushplus.plus/send"
TOPIC = "yujian-daily"
SEND_INTERVAL = 1.0  # 秒；逐人发送时留间隔，避开 PushPlus 频率限制
SHUIYUAN_WEB_URL = "https://zhuiguang.click/api/wx/daily-reports/shuiyuan"


def make_payload(edition: dict, token: str, colleges: list[str] | None = None, to: str | None = None) -> dict[str, str]:
    day = edition["editionDate"]
    parts = [f"<p>{escape(edition['newsDate'])} 公开新闻</p>"] if edition["news"] else []
    followed = set(colleges or ())
    mine = [item for item in edition["news"] if followed & set(item.get("colleges", ()))]
    if followed:
        names = "、".join(college_name(code) for code in normalize(followed))
        parts.append(f"<h3>你关注的学院</h3><p>{escape(names)}</p>")
        if mine:
            parts.append("<ul>" + "".join(
                f'<li><a href="{escape(item["url"], quote=True)}">{escape(item["summary"])}</a></li>'
                for item in mine
            ) + "</ul>")
        else:
            parts.append("<p>本期暂无相关学院的公开新闻。</p>")
    for channel, label in CHANNELS.items():
        articles = [
            f'<li><a href="{escape(item["url"], quote=True)}">{escape(item["summary"])}</a></li>'
            for item in edition["news"] if item["channel"] == channel and item not in mine
        ]
        if articles:
            parts.append(f"<h3>{label}</h3><ul>{''.join(articles)}</ul>")

    water = edition["shuiyuan"]
    parts.append("<h3>水源社区</h3>")
    if water is None:
        parts.append("<p>本期水源数据暂不可用。</p>")
    elif not water["items"]:
        parts.append("<p>本期暂无符合推送条件的水源线索。</p>")
    else:
        categories = Counter(
            item["category"] if item["category"] in WATER_CATEGORIES else "其他线索"
            for item in water["items"]
        )
        breakdown = "、".join(f"{label} {count} 条" for label, count in categories.most_common())
        water_mine = [item for item in water["items"] if followed & set(item.get("colleges", ()))]
        college_note = f"，其中 {len(water_mine)} 条涉及你关注的学院" if water_mine else ""
        college_query = f"&colleges={','.join(normalize(followed))}" if followed else ""
        parts.extend([
            f"<p>水源有 {len(water['items'])} 条线索更新（{breakdown}）{college_note}。</p>",
            f'<p><a href="{SHUIYUAN_WEB_URL}?date={escape(day)}{college_query}">查看水源线索</a></p>',
        ])
    payload = {
        "token": token,
        "topic": TOPIC,
        "channel": "wechat",
        "template": "html",
        "title": f"舆见晨报 · {day}",
        "content": "".join(parts),
    }
    if to is not None:
        del payload["topic"]
        payload["to"] = to
    return payload


def deliver(payload: dict, record: Path, label: str) -> bool:
    """Send once per record file. Returns False only when PushPlus explicitly rejected it."""
    try:
        with record.open("x", encoding="ascii") as handle:
            handle.write("pending\n")
    except FileExistsError:
        print(f"{label} 已有发送记录，跳过重复提交")
        return True
    request = Request(
        SEND_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # 请求超时或返回异常时保留 pending，避免接收方收到两次提醒。
    with urlopen(request, timeout=20) as response:
        reply = json.load(response)
    code = reply.get("code")
    if type(code) is int and code != 200:
        record.unlink()
        print(f"PushPlus 拒绝了{label}，业务码 {code}", file=sys.stderr)
        return False
    receipt = reply.get("data")
    if code != 200 or not isinstance(receipt, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", receipt):
        raise ValueError("PushPlus 未返回有效流水号")
    record.write_text(f"accepted {receipt}\n", encoding="ascii")
    print(f"PushPlus 已受理{label}，流水号 {receipt}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="通过 PushPlus 提醒查看昨日日报")
    parser.add_argument("--dry-run", action="store_true", help="核对素材和提醒内容，不发送")
    args = parser.parse_args()
    now = datetime.now(SHANGHAI)
    edition_day = now.date()
    day = previous_day(now)
    edition = read_edition(edition_day)
    if edition is None:
        water = morning_water(now)
        try:
            news = public_news(get_materials(day, allow_url=public_article_url))
            news_unavailable = False
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            news = []
            news_unavailable = True
        if not news and not (water and water["items"]):
            if news_unavailable or water is None:
                print(f"{edition_day} 有素材来源暂不可用，当前没有可发内容", file=sys.stderr)
                return 1
            print(f"{edition_day} 未发现新内容，跳过晨报")
            return 0
        edition = {
            "editionDate": edition_day.isoformat(), "newsDate": day.isoformat(),
            "news": summarize_public_news(news), "shuiyuan": water,
        }
    if args.dry_run:
        print(make_payload(edition, "")["content"])
        return 0

    token_path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "pushplus.token"
    token = token_path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", token):
        raise ValueError("发送令牌缺失或格式错误")

    edition = save_edition(edition_day, edition)
    state = Path(os.environ["STATE_DIRECTORY"])
    # 老群组订阅者继续收全校版；好友订阅者按各自关注的学院单独发。
    ok = deliver(make_payload(edition, token), state / str(day), f" {day} 的群组提醒")
    friends_dir = state / f"{day}.friends"
    friends_dir.mkdir(mode=0o700, exist_ok=True)
    failures = 0
    for index, friend in enumerate(friend_recipients()):
        if index:
            sleep(SEND_INTERVAL)
        record = friends_dir / sha256(friend["openid"].encode()).hexdigest()[:32]
        try:
            sent = deliver(make_payload(edition, token, friend["colleges"], to=friend["token"]),
                           record, f" {day} 的好友提醒 #{index + 1}")
        except Exception as exc:
            print(f"好友提醒 #{index + 1} 发送异常：{type(exc).__name__}", file=sys.stderr)
            sent = False
        failures += not sent
    return 0 if ok and not failures else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"PushPlus 日报提醒失败：{type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
