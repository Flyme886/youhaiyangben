#!/usr/bin/env python3
"""声明问题规则检测（原型）。

用法：
  python check_statement.py 声明.txt            # 检测单份声明（纯文本 / .docx）
  python check_statement.py --eval              # 用 高校/企业声明案例.json 中的全文样本做对照评估

只执行《声明检测规则.json》中 method=rule/semi 的规则；judge 类（需事件背景）留给人工或 LLM。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = json.loads((HERE / "声明检测规则.json").read_text(encoding="utf-8"))
V = RULES["vocab"]

DATE_RE = re.compile(r"(\d{4}\s*年)?\s*\d{1,2}\s*月\s*\d{1,2}\s*日")
FULL_DATE_RE = re.compile(r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日")
NUM_RE = re.compile(r"\d+(\.\d+)?\s*(名|人|篇|项|份|万元|元|分|次|家|批|天|小时|%)")
ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百\d]+条")
DOC_RE = re.compile(r"《[^》]{2,40}》")
PERSON_RE = re.compile(r"[一-龥]某+|[一-龥]{1,2}XX|学生|教师|老师|员工|顾客|研究生|本科生|博士生|职工")
ORAL_RE = re.compile(r"记者|电话|工作人员表示|回应称|接线|宣传部.{0,6}(表示|称)")
ORG_TAIL_RE = re.compile(r"(大学|学院|学校|公司|集团|委员会|政府|局|部|处|中心|办公室)\s*$")
SUB_ORG_RE = re.compile(r"(处|部|中心|学院|后勤|办公室|研究生院)\s*$")
PII_RE = re.compile(r"学号\s*[:：]?\s*\d{6,}|\b1[3-9]\d{9}\b|\b\d{17}[\dXx]\b")
NAMED_ADDRESS_RE = re.compile(r"^([一-龥]{2,3})同学[：:]", re.M)
HARM_RE = re.compile(r"受害|受伤|伤亡|死亡|遇难|溺亡|骚扰|偷拍|霸凌|殴打|事故|爆燃|食品安全|异物|错误|失职|不当")
GENERIC_TITLES = {"通告", "声明", "情况通报", "通报", "情况说明", "公告", "说明"}


def count_any(text: str, words: list[str]) -> list[str]:
    hits = []
    for w in words:
        if re.search(w, text) if any(c in w for c in "\\[](){}.*+?") else (w in text):
            hits.append(w)
    return hits


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"[。！？!?\n]", text) if s.strip()]


def check(text: str, title: str = "") -> list[dict]:
    text = text.strip()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    tail = "\n".join(lines[-3:]) if lines else ""
    findings: list[dict] = []

    def add(rid: str, evidence: str) -> None:
        rule = next(r for r in RULES["rules"] if r["id"] == rid)
        if rid in ADVISORY:
            rule = {**rule, "veto": False, "severity": "low"}
        findings.append({"id": rid, "name": rule["name"], "severity": rule["severity"],
                         "method": rule["method"], "veto": rule.get("veto", False),
                         "evidence": evidence, "fix": rule["fix"]})

    has_full_date_tail = bool(FULL_DATE_RE.search(tail))
    # A1
    if ORAL_RE.search(text) and not has_full_date_tail:
        add("A1", "文本呈口头/转述形态且无落款日期")
    # A2
    t = (title or (lines[0] if lines else "")).strip("（）() ")
    if not t or t.startswith("无") or len(t) > 60:
        add("A2b", "缺少标题")
    elif t in GENERIC_TITLES:
        add("A2b", f"标题仅为「{t}」，未写明对象与事项")
    a2 = []
    if not has_full_date_tail:
        a2.append("末尾无落款日期")
    if not any(ORG_TAIL_RE.search(l) for l in lines[-3:]):
        a2.append("末尾无发布机构")
    if a2:
        add("A2", "；".join(a2))
    # A3
    sign = next((l for l in reversed(lines[-3:]) if not FULL_DATE_RE.fullmatch(l)), "")
    if sign and SUB_ORG_RE.search(sign) and not re.search(r"(大学|学校|公司|集团)\s*$", sign) \
            and re.search(r"处分|决定|认定|事故", text):
        add("A3", f"落款为内设机构「{sign[-12:]}」")
    # B1
    missing = []
    if not DATE_RE.search(text):
        missing.append("时间")
    if not PERSON_RE.search(text):
        missing.append("人物/身份")
    if len(text) < 120:
        missing.append("经过（全文过短）")
    if len(missing) >= 2:
        add("B1", "缺：" + "、".join(missing))
    # B2
    actions = count_any(text, V["调查动作"])
    subject = re.search(r"调查组|工作组|专班|委员会|调查小组|联合调查|纪委|监察", text)
    weak = re.search(r"经查|经调查|经核实", text)
    if not actions and not subject and not weak:
        add("B2", "全文没有调查主体（谁查）也没有调查动作（怎么查）")
    elif not actions and not subject:
        add("B2s", f"只有「{weak.group(0)}」，未写谁查、怎么查")
    elif not actions:
        add("B2s", f"有调查主体「{subject.group(0)}」但未写调查动作（调取/询问/鉴定/听证…）")
    # B3
    vague_basis = count_any(text, ["相关规定", "有关规定", "相关文件", "有关文件"])
    if vague_basis and not DOC_RE.search(text):
        add("B3", "依据模糊：" + "、".join(vague_basis))
    elif re.search(r"处分|决定给予|予以", text) and not DOC_RE.search(text):
        add("B3", "作出处理但未引用任何文件全称")
    # B4
    vague = [w for w in V["模糊指代"] if w not in ("相关规定", "有关规定", "相关文件", "有关文件")]
    vh = [(w, text.count(w)) for w in vague if w in text]
    if sum(c for _, c in vh) >= 2:
        add("B4", "、".join(f"{w}×{c}" for w, c in vh))
    # C2 (semi)
    c2 = count_any(text, V["偷换概念"])
    if c2:
        add("C2", "可疑：" + "、".join(c2) + "（确认是否以立场/合规回避实质质疑）")
    # C4 (semi)
    c4 = count_any(text, V["推责"])
    if c4:
        add("C4", "可疑：" + "、".join(c4))
    # D1
    cliche = count_any(text, V["套话"])
    substance = len(DATE_RE.findall(text)) + len(NUM_RE.findall(text)) + len(ARTICLE_RE.findall(text)) + len(DOC_RE.findall(text))
    sents = sentences(text)
    cliche_sents = [s for s in sents if any(w in s for w in V["套话"])]
    ratio = len(cliche_sents) / max(1, len(sents))
    if (len(cliche) >= 3 and substance <= 1) or (ratio >= 0.5 and len(sents) >= 2 and substance <= 3):
        add("D1", f"套话 {len(cliche)} 个（{'、'.join(cliche[:5])}），实质信息 {substance} 处，套话句占比 {ratio:.0%}")
    # D2 (semi)
    if re.search(r"占用.{0,6}公共资源", text):
        add("D2", "道歉对象错误：占用公共资源")
    elif HARM_RE.search(text) and not count_any(text, V["致歉"]) and not count_any(text, V["共情"]):
        add("D2", f"涉及「{HARM_RE.search(text).group(0)}」，但无致歉、无对受害者/受影响者的关切或安置")
    # D3
    d3 = count_any(text, V["威胁网民"])
    if d3:
        add("D3", "、".join(d3))
    # D4 (semi)
    d4 = count_any(text, V["自我宣传"])
    if d4:
        add("D4", "、".join(d4))
    # E1
    pii = PII_RE.findall(text)
    named = [n for n in NAMED_ADDRESS_RE.findall(text) if "某" not in n]
    if pii or named:
        add("E1", "可识别信息：" + "、".join(map(str, pii + named)))
    # E3
    if count_any(text, V["后续"]) and not count_any(text, V["时间表"]):
        add("E3", "有未结事项但无下次通报/整改时限")
    # E4
    if not count_any(text, V["渠道"]):
        add("E4", "无受理、申诉、监督渠道")
    return findings


ADVISORY = {"A2b", "B2s", "E4"}


def verdict(findings: list[dict]) -> str:
    if any(f["veto"] and f["method"] == "rule" for f in findings):
        return "需重写"
    if len([f for f in findings if f["method"] == "rule" and f["id"] not in ADVISORY]) >= 3:
        return "需修改"
    return "合格（规则层面）"


def read_input(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        from docx import Document
        return "\n".join(p.text for p in Document(str(path)).paragraphs)
    return path.read_text(encoding="utf-8")


TAG_MAP = {  # 人工标签 → 规则 id，用于评估（A2 落款检查不评估：采集的"全文"常未保留落款行）
    "事实要素缺失": "B1", "只有结论无依据": "B2", "模糊表述": "B4",
    "官腔套话": "D1", "威胁追责": "D3", "泄露隐私": "E1", "没有后续时间表": "E3",
}


def evaluate() -> None:
    data = []
    for f in ["高校声明案例.json", "企业声明案例.json"]:
        p = HERE / f
        if p.exists():
            data += json.loads(p.read_text(encoding="utf-8"))
    full = [x for x in data if str(x.get("全文获取状态", "")).startswith("全文")]
    print(f"全文样本 {len(full)} 份（摘录样本不参与评估）\n")
    stats = {rid: {"tp": 0, "fp": 0, "fn": 0} for rid in TAG_MAP.values()}
    by_eval = {}
    for x in full:
        fs = check(x["声明全文"], x.get("声明标题", ""))
        got = {f["id"] for f in fs}
        want = {rid for tag, rid in TAG_MAP.items() if any(t.startswith(tag) for t in x["问题标签"])}
        for rid in stats:
            if rid in got and rid in want: stats[rid]["tp"] += 1
            elif rid in got: stats[rid]["fp"] += 1
            elif rid in want: stats[rid]["fn"] += 1
        by_eval.setdefault(x["反响评价"], []).append(len([f for f in fs if f["method"] == "rule" and f["id"] not in ADVISORY | {"A2"}]))
        print(f"{x['id']:<22} 反响={x['反响评价']}  判定={verdict(fs):<10} 命中={','.join(sorted(got))}")
    print("\n规则  命中且人工也标(TP)  仅规则命中(FP)  人工标了规则漏(FN)")
    for rid, s in stats.items():
        print(f"{rid:<5} {s['tp']:>8} {s['fp']:>14} {s['fn']:>14}")
    print("\n各反响等级的平均规则命中数：", {k: round(sum(v) / len(v), 1) for k, v in by_eval.items()})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", type=Path)
    ap.add_argument("--title", default="")
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args()
    if a.eval:
        evaluate()
        return 0
    if not a.file:
        ap.print_help()
        return 1
    fs = check(read_input(a.file), a.title)
    if a.json:
        print(json.dumps({"verdict": verdict(fs), "findings": fs}, ensure_ascii=False, indent=2))
        return 0
    print(f"结论：{verdict(fs)}\n")
    for f in fs:
        tag = "【否决】" if f["veto"] and f["method"] == "rule" else ("【待确认】" if f["method"] == "semi" else ("【建议】" if f["id"] in ADVISORY else ""))
        print(f"[{f['id']}] {f['name']}（{f['severity']}）{tag}\n    证据：{f['evidence']}\n    改法：{f['fix']}")
    print("\n注：避重就轻(C1)、处理过轻(C3)、程序瑕疵(E2)、前后矛盾(B5)、回应迟缓(A4) 需结合事件背景人工/LLM 研判。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
