#!/usr/bin/env python3
"""声明问题 LLM 研判层。

规则层（check_statement.py）只能抓形式和表面问题；决定口碑的核心问题——
避重就轻(C1)、处理过轻(C3)、程序瑕疵(E2)、前后矛盾(B5)、回应迟缓(A4)、
护短(C5)——都需要事件背景，必须由大模型研判。

本模块负责这一层：输入「声明全文 + 可选事件背景/核心追问 + 历史声明」，
对 judge 类检查项逐项产出带证据的判断。

用法：
  python judge_statement.py 声明.txt --context 事件背景.txt --json
  python judge_statement.py --help

依赖：DEEPSEEK_API_KEY 环境变量（可选 DEEPSEEK_BASE_URL / DEEPSEEK_MODEL）。
未配置 key 时返回未研判提示，不报错。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
LLM_ENABLED = os.environ.get("LLM_ENABLED", "true").lower() in {"1", "true", "yes", "on"}

# judge 类检查项（需事件背景，规则层不判，交给本模块）
JUDGE_RULES = [
    {
        "id": "C1",
        "name": "避重就轻 / 答非所问",
        "severity": "high",
        "veto": True,
        "ask": "声明是否回避了舆论真正关心的核心问题？把舆论的核心追问逐条列出，逐条判断声明是否正面回答。只要有一条核心追问被回避、被一笔带过，即判为问题。",
    },
    {
        "id": "C3",
        "name": "处理过轻 / 不对称",
        "severity": "high",
        "veto": False,
        "ask": "声明的处理决定与事件的严重程度是否相称？对照同类事件的常见处理尺度（如性骚扰/学术不端通常开除、撤销职称）。处理明显偏轻、又不写从轻理由的，判为问题。",
    },
    {
        "id": "E2",
        "name": "程序瑕疵",
        "severity": "high",
        "veto": True,
        "ask": "处理程序是否合规？检查是否「先认定后处分」、是否告知当事人并保障其陈述申辩或听证权利。处分早于司法/调查结论、未给申辩机会、用公告代替当面送达的，判为问题。",
    },
    {
        "id": "B5",
        "name": "与此前说法矛盾 / 结论站不住",
        "severity": "high",
        "veto": False,
        "ask": "声明结论是否站得住？若提供了历史声明，检查新声明是否推翻旧结论却不解释、不致歉；结论是否依赖已灭失的证据或仅凭当事人单方书面说明。",
    },
    {
        "id": "A4",
        "name": "回应迟缓 / 首次回应缺位",
        "severity": "high",
        "veto": False,
        "ask": "回应是否及时？结合事件首发时间判断：获知时间与发布时间相差是否超过 24 小时，或舆情已发酵却无「已关注、正在核查」的表态。",
    },
    {
        "id": "C5",
        "name": "护短 / 只处理小人物",
        "severity": "medium",
        "veto": False,
        "ask": "处理对象是否覆盖了管理/监督责任人和单位，还是只处理了学生、临时工等「小人物」？只处理底层、不追责经手教职工和管理者的，判为问题。",
    },
]

_SYSTEM_PROMPT = """\
你是高校/企业舆情声明的专业审阅员。你的任务是对一份声明做「研判类」问题检查。
这些检查都需要结合事件背景判断，无法靠关键词机械识别。

你只做研判，不做规则层已经覆盖的检查（缺落款、套话、模糊指代、威胁用语、泄露隐私等不用你管）。

输出要求：严格输出 JSON，不要输出任何其他文字、不要用 markdown 代码块包裹。
你必须**只针对以下 6 个固定检查项**逐一判断，每个检查项输出一条记录，id/name 必须严格照抄，不得增删检查项、不得改动 id 和 name：

1. id=C1，name=避重就轻/答非所问：是否回避了舆论真正关心的核心问题？逐条判断声明是否正面回答核心追问。
2. id=C3，name=处理过轻/不对称：处理决定与事件严重程度是否相称？对照同类事件常见尺度（如性骚扰/学术不端通常开除、撤销职称）。明显偏轻又不写从轻理由的判为问题。
3. id=E2，name=程序瑕疵：处理程序是否合规？是否"先认定后处分"、是否保障当事人陈述申辩/听证。处分早于司法或调查结论、未给申辩机会、用公告代替当面送达的判为问题。
4. id=B5，name=与此前说法矛盾/结论站不住：结论是否站得住？是否推翻旧结论却不解释不致歉；是否依赖已灭失证据或仅凭当事人单方书面说明。
5. id=A4，name=回应迟缓/首次回应缺位：结合事件首发时间判断回应是否及时，是否超 24 小时，或舆情已发酵却无表态。
6. id=C5，name=护短/只处理小人物：处理对象是否覆盖管理/监督责任人和单位，还是只处理学生、临时工等"小人物"。

JSON 结构（findings 里必须恰好 6 条，按上述 id 顺序）：
{
  "findings": [
    {"id": "C1", "name": "避重就轻/答非所问", "hit": true, "severity": "high", "veto": true,
     "evidence": "引用声明原文，说明回避了哪个核心追问", "fix": "具体怎么改"}
  ],
  "summary": "一两句话概括总体判断"
}

规则：
1. hit=true 表示确实存在该问题，hit=false 表示该项无问题（evidence 写「未发现」并简述理由）。
2. evidence 必须引用声明原文，一句话说清，不超过 40 字；fix 一句话，不超过 30 字。
3. 背景信息不足无法判断时，hit 给 false，并在 evidence 注明「信息不足」。
4. 只针对提供的声明文本和背景，不得臆造事实。
5. veto 只在 C1、E2 两项允许为 true，其余一律 false。
6. 整体要精简，不要长篇大论，能命中就命中，没把握就 false。
"""


def _call_llm(user_msg: str) -> dict | None:
    """调用 DeepSeek 做研判，返回解析后的 dict；失败或无 key 返回 None。"""
    if not LLM_ENABLED or not DEEPSEEK_API_KEY:
        return None
    try:
        from openai import OpenAI  # 懒导入，未装 openai 包时不影响规则层
        client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL, timeout=40.0, max_retries=0)
        resp = client.chat.completions.create(
            model=DEEPSEEK_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.2,
            stream=False,
        )
        text = resp.choices[0].message.content or ""
        return _parse_json(text)
    except Exception as exc:  # noqa: BLE001
        print(f"[judge] LLM 研判失败：{type(exc).__name__}", file=sys.stderr)
        return None


def _parse_json(text: str) -> dict | None:
    """从 LLM 输出里稳健地提取 JSON。"""
    text = text.strip()
    # 去掉可能的 markdown 代码块包裹
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    # 截取第一个 { 到最后一个 }
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def _build_prompt(text: str, context: str = "", history: str = "", questions: str = "") -> str:
    parts = ["请研判以下声明：\n\n【声明全文】\n" + text]
    if context:
        parts.append("\n\n【事件背景】\n" + context)
    if questions:
        parts.append("\n\n【舆论核心追问】（来自热评/媒体标题，供 C1 判断参考）\n" + questions)
    if history:
        parts.append("\n\n【同一主体此前的声明/说法】\n" + history)
    parts.append("\n\n请按 system 要求输出 JSON。")
    return "\n".join(parts)


def judge(
    text: str,
    context: str = "",
    history: str = "",
    questions: str = "",
    rules: list[dict] | None = None,
) -> dict:
    """执行 LLM 研判。返回 {"available": bool, "findings": [...], "summary": str}。

    available=False 表示 LLM 未配置或调用失败，调用方应提示用户规则层结果已给、
    研判层缺失。
    """
    prompt = _build_prompt(text, context, history, questions)
    result = _call_llm(prompt)

    if not result:
        # 降级：返回未研判占位，所有 judge 项标 available=False
        return {"available": False, "findings": [], "summary": ""}

    unavailable = {"available": False, "findings": [], "summary": ""}
    if not isinstance(result, dict):
        return unavailable
    findings = result.get("findings")
    if not isinstance(findings, list) or len(findings) != len(JUDGE_RULES):
        return unavailable
    by_id = {r["id"]: r for r in JUDGE_RULES}
    seen = set()
    norm = []
    for f in findings:
        if not isinstance(f, dict) or f.get("id") not in by_id:
            return unavailable
        rid = f["id"]
        if rid in seen or type(f.get("hit")) is not bool:
            return unavailable
        if not isinstance(f.get("evidence"), str) or not isinstance(f.get("fix"), str):
            return unavailable
        seen.add(rid)
        base = by_id[rid]
        norm.append({"id": rid, "name": base["name"], "hit": f["hit"],
                     "severity": base["severity"], "veto": base["veto"] and f["hit"],
                     "evidence": f["evidence"], "fix": f["fix"], "method": "judge"})
    norm.sort(key=lambda f: list(by_id).index(f["id"]))
    summary = result.get("summary", "")
    return {"available": True, "findings": norm, "summary": summary if isinstance(summary, str) else ""}


def read_input(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        from docx import Document
        return "\n".join(p.text for p in Document(str(path)).paragraphs)
    return path.read_text(encoding="utf-8")


def _read_optional(path: str | None) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8") if p.suffix != ".docx" else read_input(p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", type=Path, help="声明文本或 .docx")
    ap.add_argument("--context", help="事件背景文件（可选）")
    ap.add_argument("--history", help="同一主体历史声明文件（可选）")
    ap.add_argument("--questions", help="舆论核心追问文件（可选）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--text", help="直接传声明文本（与 file 二选一）")
    a = ap.parse_args()

    if a.text:
        text = a.text
    elif a.file:
        text = read_input(a.file)
    else:
        ap.print_help()
        return 1

    result = judge(
        text,
        context=_read_optional(a.context),
        history=_read_optional(a.history),
        questions=_read_optional(a.questions),
    )

    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if not result["available"]:
        print("LLM 研判不可用：未配置 DEEPSEEK_API_KEY 或调用失败。")
        print("仅规则层结果可用（请用 check_statement.py）。")
        return 0

    print(f"研判结论：{result['summary']}\n")
    for f in result["findings"]:
        mark = "【命中】" if f["hit"] else "【通过】"
        if not f["hit"]:
            continue
        print(f"[{f['id']}] {f['name']}（{f['severity']}）{mark}")
        print(f"    证据：{f['evidence']}")
        print(f"    改法：{f['fix']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
