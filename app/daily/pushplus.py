"""Send the morning edition with public news and water-source counts."""

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.request import Request, urlopen

from fastapi import HTTPException

from .morning import (
    CHANNELS, WATER_CATEGORIES, morning_water, public_article_url, public_news, read_edition, save_edition,
    summarize_public_news,
)
from .push import SHANGHAI, previous_day
from .sources import get_materials


SEND_URL = "https://www.pushplus.plus/send"
TOPIC = "yujian-daily"
SHUIYUAN_WEB_URL = "https://zhuiguang.click/api/wx/daily-reports/shuiyuan"


def make_payload(edition: dict, token: str) -> dict[str, str]:
    day = edition["editionDate"]
    parts = [f"<p>{escape(edition['newsDate'])} 公开新闻</p>"] if edition["news"] else []
    for channel, label in CHANNELS.items():
        articles = [
            f'<li><a href="{escape(item["url"], quote=True)}">{escape(item["summary"])}</a></li>'
            for item in edition["news"] if item["channel"] == channel
        ]
        if articles:
            parts.append(f"<h3>{label}</h3><ul>{''.join(articles)}</ul>")

    water = edition["shuiyuan"]
    if water and water["items"]:
        categories = Counter(
            item["category"] if item["category"] in WATER_CATEGORIES else "其他线索"
            for item in water["items"]
        )
        breakdown = "、".join(f"{label} {count} 条" for label, count in categories.most_common())
        parts.extend([
            f"<p>水源有 {len(water['items'])} 条线索更新（{breakdown}）。</p>",
            f'<p><a href="{SHUIYUAN_WEB_URL}?date={escape(day)}">查看水源线索</a></p>',
        ])
    return {
        "token": token,
        "topic": TOPIC,
        "channel": "wechat",
        "template": "html",
        "title": f"舆见晨报 · {day}",
        "content": "".join(parts),
    }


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
    delivery = Path(os.environ["STATE_DIRECTORY"]) / str(day)
    try:
        with delivery.open("x", encoding="ascii") as record:
            record.write("pending\n")
    except FileExistsError:
        print(f"{day} 已有发送记录，跳过重复提交")
        return 0

    request = Request(
        SEND_URL,
        data=json.dumps(make_payload(edition, token)).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # 请求超时或返回异常时保留 pending，避免接收方收到两次提醒。
    with urlopen(request, timeout=20) as response:
        reply = json.load(response)
    code = reply.get("code")
    if type(code) is int and code != 200:
        delivery.unlink()
        print(f"PushPlus 拒绝了 {day} 的提醒，业务码 {code}", file=sys.stderr)
        return 1
    receipt = reply.get("data")
    if code != 200 or not isinstance(receipt, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", receipt):
        raise ValueError("PushPlus 未返回有效流水号")
    delivery.write_text(f"accepted {receipt}\n", encoding="ascii")
    print(f"PushPlus 已受理 {day} 的提醒，流水号 {receipt}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"PushPlus 日报提醒失败：{type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
