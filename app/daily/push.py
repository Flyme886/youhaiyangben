"""Send one text digest for the previous Shanghai calendar day."""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..db import connect
from .sources import get_materials
from .subscriptions import ensure_schema


SHANGHAI = ZoneInfo("Asia/Shanghai")
API_ROOT = "https://qyapi.weixin.qq.com/cgi-bin"


def previous_day(now: datetime) -> date:
    return now.astimezone(SHANGHAI).date() - timedelta(days=1)


def excerpt(text: str, max_bytes: int) -> str:
    compact = " ".join(text.split())
    raw = compact.encode("utf-8")
    if len(raw) <= max_bytes:
        return compact
    return raw[:max_bytes - 3].decode("utf-8", errors="ignore").rstrip() + "…"


def build_digest(report_date: date, materials: dict) -> str:
    stats = materials["selectionStats"]
    if not any(channel["candidates"] for channel in stats.values()):
        raise ValueError(f"{report_date} 素材库没有当日记录")
    items = materials["items"]
    science = [item for item in items if item["channel"] == "science_edu"]
    university = [item for item in items if item["channel"] == "university"]
    lines = [
        f"【样本任务台】{report_date} 舆情日报",
        "",
        f"科教圈｜共 {stats['science_edu']['eligible']} 条，正文摘要 {len(science)} 条",
    ]
    for item in science:
        sentences = re.split(r"(?<=[。！？])", item["text"], maxsplit=2)
        lines.append("• " + excerpt("".join(sentences[:2]), 360))
    lines.extend(("", f"高校群｜共 {stats['university']['eligible']} 条，精选标题 {len(university)} 条"))
    lines.extend("• " + excerpt(item["title"], 210) for item in university)
    lines.extend(("", f"交大版｜共 {stats['sjtu']['eligible']} 条"))
    content = "\n".join(lines)
    if len(content.encode("utf-8")) > 2048:
        raise ValueError("日报超过企业微信文本消息字节限制")
    return content


def ensure_delivery_schema() -> None:
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_push_deliveries (
                report_date TEXT NOT NULL,
                wecom_userid TEXT NOT NULL COLLATE NOCASE,
                status TEXT NOT NULL CHECK (status IN ('pending', 'sent')),
                PRIMARY KEY (report_date, wecom_userid)
            )
            """
        )


def recipients() -> list[str]:
    with connect() as conn:
        return [
            row["wecom_userid"]
            for row in conn.execute(
                "SELECT wecom_userid FROM daily_push_subscriptions WHERE enabled = 1 ORDER BY wecom_userid"
            )
        ]


def reserve_delivery(report_date: date, recipient: str) -> bool:
    with connect() as conn:
        inserted = conn.execute(
            """
            INSERT INTO daily_push_deliveries (report_date, wecom_userid, status)
            SELECT ?, wecom_userid, 'pending' FROM daily_push_subscriptions
            WHERE enabled = 1 AND wecom_userid = ?
            ON CONFLICT(report_date, wecom_userid) DO NOTHING
            """,
            (str(report_date), recipient),
        ).rowcount
    return bool(inserted)


def finish_delivery(report_date: date, recipient: str, *, accepted: bool) -> None:
    query = (
        "UPDATE daily_push_deliveries SET status = 'sent' WHERE report_date = ? AND wecom_userid = ?"
        if accepted else
        "DELETE FROM daily_push_deliveries WHERE report_date = ? AND wecom_userid = ?"
    )
    with connect() as conn:
        conn.execute(query, (str(report_date), recipient))


def call_api(path: str, params: dict, body: dict | None = None) -> dict:
    url = f"{API_ROOT}/{path}?{urllib.parse.urlencode(params)}"
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def send_digest(report_date: date, content: str, users: list[str]) -> int:
    agent_id = int(os.environ["WECOM_AGENT_ID"])
    reply = call_api("gettoken", {
        "corpid": os.environ["WECOM_CORP_ID"],
        "corpsecret": os.environ["WECOM_CORP_SECRET"],
    })
    if reply.get("errcode") != 0 or not reply.get("access_token"):
        print(f"获取企业微信 token 失败，错误码 {reply.get('errcode')}", file=sys.stderr)
        return 1
    token = reply["access_token"]
    counts = {"sent": 0, "skipped": 0, "rejected": 0, "pending": 0}
    for user in users:
        if not reserve_delivery(report_date, user):
            counts["skipped"] += 1
            continue
        try:
            reply = call_api("message/send", {"access_token": token}, {
                "touser": user,
                "msgtype": "text",
                "agentid": agent_id,
                "text": {"content": content},
            })
            code = reply.get("errcode")
            if type(code) is not int:
                raise ValueError("接口缺少有效状态码")
        except (OSError, ValueError) as exc:
            # 对结果未知的请求保留占位，避免重跑后向同一成员重复发送。
            counts["pending"] += 1
            print(f"发送结果待核对，{type(exc).__name__}", file=sys.stderr)
            continue
        accepted = code == 0 and not reply.get("invaliduser")
        finish_delivery(report_date, user, accepted=accepted)
        counts["sent" if accepted else "rejected"] += 1
        if not accepted:
            print(f"企业微信拒绝发送，错误码 {code}", file=sys.stderr)
    print(f"{report_date} 推送统计 {counts}")
    return int(bool(counts["rejected"] or counts["pending"]))


def main() -> int:
    parser = argparse.ArgumentParser(description="发送昨日舆情日报")
    parser.add_argument("--dry-run", action="store_true", help="只验证素材与排版，不调用企业微信接口")
    args = parser.parse_args()
    report_date = previous_day(datetime.now(SHANGHAI))
    ensure_schema()
    users = recipients()
    if not users and not args.dry_run:
        print(f"{report_date} 无已开启订阅的收件人")
        return 0
    content = build_digest(report_date, get_materials(report_date))
    if args.dry_run:
        print(f"{report_date} 日报校验通过，{len(content.encode('utf-8'))} 字节，已开启订阅 {len(users)} 人")
        return 0
    ensure_delivery_schema()
    return send_digest(report_date, content, users)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # 网络异常可能包含带凭证的请求 URL，日志只记录异常类型。
        print(f"日报推送失败，{type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
