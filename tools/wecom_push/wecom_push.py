#!/usr/bin/env python3
"""企业微信应用消息最小 PoC：验证「服务器 API → 微信插件收消息」这条推送链路。

只用 Python 标准库。凭证从环境变量读取，绝不写入文件：
  WECOM_CORP_ID, WECOM_CORP_SECRET, WECOM_AGENT_ID
  WECOM_TOUSER / WECOM_TOPARTY / WECOM_TOTAG（三选一，多个用 | 分隔）

用法：
  python3 wecom_push.py --token            # 只验证凭证
  python3 wecom_push.py --dry-run          # 不联网，打印请求体
  python3 wecom_push.py --send             # 真发一条测试消息
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import date

TOKEN_URL = "https://qyapi.weixin.qq.com/cgi-bin/gettoken"
SEND_URL = "https://qyapi.weixin.qq.com/cgi-bin/message/send"


def env(name: str, required: bool = False) -> str:
    value = os.getenv(name, "").strip()
    if required and not value:
        sys.exit(f"缺少环境变量 {name}（示例见 docs/企业微信推送探索.md 第三节）")
    return value


def get_token(corp_id: str, secret: str) -> str:
    url = f"{TOKEN_URL}?corpid={urllib.parse.quote(corp_id)}&corpsecret={urllib.parse.quote(secret)}"
    with urllib.request.urlopen(url, timeout=15) as response:
        payload = json.load(response)
    if payload.get("errcode") != 0:
        sys.exit(f"获取 token 失败：{payload}")
    return str(payload["access_token"])


def build_body(kind: str, title: str, content: str, url: str) -> dict:
    body: dict = {
        "touser": env("WECOM_TOUSER"),
        "toparty": env("WECOM_TOPARTY"),
        "totag": env("WECOM_TOTAG"),
        "msgtype": kind,
        "agentid": int(env("WECOM_AGENT_ID", required=True)),
    }
    if not (body["touser"] or body["toparty"] or body["totag"]):
        sys.exit("touser / toparty / totag 至少要填一个")

    if kind == "text":
        body["text"] = {"content": content}
    elif kind == "textcard":
        body["textcard"] = {
            "title": title,
            "description": content,
            "url": url or "https://example.com/daily-report",
            "btntxt": "查看日报",
        }
    else:
        sys.exit(f"不支持的消息类型：{kind}（微信插件只能可靠收 text / textcard）")
    return body


def send(token: str, body: dict) -> None:
    request = urllib.request.Request(
        f"{SEND_URL}?access_token={urllib.parse.quote(token)}",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.load(response)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if payload.get("errcode") != 0:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token", action="store_true", help="只验证凭证")
    parser.add_argument("--dry-run", action="store_true", help="只打印请求体，不联网")
    parser.add_argument("--send", action="store_true", help="真发一条消息")
    parser.add_argument("--type", choices=("text", "textcard"), default="textcard")
    parser.add_argument("--title", default=f"{date.today()} 舆情日报已生成")
    parser.add_argument("--content", default=(
        "今日要闻 3 条。\n"
        "• 科教圈：关注 AI 人才培养政策变化\n"
        "• 高校群：关注宿舍管理争议后续\n"
        "• 交大版：今日暂无敏感舆情\n"
        "建议关注：水源社区、微博热搜、科教类公众号。"
    ))
    parser.add_argument("--url", default="", help="textcard 点击跳转链接")
    args = parser.parse_args()

    if args.token:
        token = get_token(env("WECOM_CORP_ID", True), env("WECOM_CORP_SECRET", True))
        print("token 获取成功（前 8 位）：" + token[:8] + "...")
        return

    body = build_body(args.type, args.title, args.content, args.url)
    print("请求体：")
    print(json.dumps(body, ensure_ascii=False, indent=2))
    size = len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
    print(f"\n请求体约 {size} 字节（text.content 上限 2048 字节）")
    if args.dry_run or not args.send:
        if not args.send:
            print("\n未指定 --send，未真实发送。加 --send 才会推送。")
        return

    token = get_token(env("WECOM_CORP_ID", True), env("WECOM_CORP_SECRET", True))
    send(token, body)


if __name__ == "__main__":
    main()
