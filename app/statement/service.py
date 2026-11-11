from . import check_statement, judge_statement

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
