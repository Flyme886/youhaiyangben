import json
from pathlib import Path

from . import check_statement, judge_statement

_HERE = Path(__file__).resolve().parent


def _load_cases() -> list[dict]:
    """加载真实案例（高校 + 企业/政府），保留全文、摘录及无声明研究记录，明确资料类型。"""
    cases = []
    for name in ("高校声明案例.json", "企业声明案例.json"):
        p = _HERE / name
        if not p.exists():
            continue
        for x in json.loads(p.read_text(encoding="utf-8")):
            status = str(x.get("全文获取状态", ""))
            kind = "full" if status.startswith("全文") else ("excerpt" if status == "摘录" else "no_statement")
            cases.append({
                "id": x.get("id", ""),
                "资料类型": kind,
                "资料状态": status,
                "出处文件": name,
                "主体": x.get("主体", ""),
                "事件": x.get("事件", ""),
                "标题": x.get("声明标题", ""),
                "全文": x.get("声明全文", ""),
                "反响": x.get("反响评价", ""),
                "事件简述": x.get("事件简述", ""),
                "问题标签": x.get("问题标签", []),
                "亮点标签": x.get("亮点标签", []),
                "原文URL": x.get("原文URL", ""),
                "反响证据": x.get("反响证据", []),
            })
    report_path = _HERE / "风险研判_案例.json"
    if report_path.exists():
        import hashlib
        for x in json.loads(report_path.read_text(encoding="utf-8")):
            identity = json.dumps(x, ensure_ascii=False, sort_keys=True)
            cases.append({"id": "REPORT-" + hashlib.sha256(identity.encode()).hexdigest()[:16],
                "资料类型": "report", "资料状态": "风险报告摘录（非声明原文）",
                "出处文件": x.get("出处文件", ""), "主体": x.get("主体", ""),
                "事件": x.get("事件", ""), "标题": "风险研判报告摘录",
                "全文": x.get("报告原文摘录", ""), "反响": x.get("评价", "未评价"),
                "问题标签": x.get("问题标签", []), "亮点标签": [],
                "原文URL": "", "反响证据": []})
    return cases


def get_cases() -> list[dict]:
    return _load_cases()


def _combine_verdict(rule_findings: list[dict], judge_findings: list[dict]) -> dict:
    """合并规则层与研判层，给出综合评级。"""
    # 规则层结论
    rule_verdict = check_statement.verdict(rule_findings)

    veto = [f for f in rule_findings if f.get("veto") and f.get("method") == "rule"]
    veto += [f for f in judge_findings if f.get("veto") and f.get("hit")]

    hit_judge = [f for f in judge_findings if f.get("hit")]

    # 综合评级
    if veto:
        overall = "需重写"
    elif rule_verdict == "需重写":
        overall = "需重写"
    elif rule_verdict == "需修改" or len(hit_judge) >= 1:
        overall = "需修改"
    else:
        overall = "合格"

    return {
        "overall": overall,
        "rule_verdict": rule_verdict,
        "veto_count": len(veto),
        "judge_hit_count": len(hit_judge),
    }


def detect(payload):
    rules = check_statement.check(payload.text, payload.title)
    judge = judge_statement.judge(payload.text, context=payload.context, history=payload.history, questions=payload.questions)
    return {"verdict": _combine_verdict(rules, judge["findings"]), "rule": rules, "judge": judge}
