#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""舆情导出表预筛：倾向性 + 可处置对象 + 恶意攻击词 → 可直接喂给样本系统的小表。

流程：
  1. 只取「倾向性」在配置 sentiment 里的行（默认 负面）
  2. 正文（标题；标题为空/No Title 时用摘要）命中任一 targets 才入选
  3. 按归一化正文去重（复制粘贴刷屏的同一句只留首条，记重复次数）
  4. 命中 attack 词 →「搜索结果」表（建议保留）；没命中 →「待复核」表

输出 xlsx 的首个 sheet 叫「搜索结果」，表头含 序号/标题/URL，excel_to_word.py 可直接读取。
人工复核时把「待复核」里要保留的行剪切到「搜索结果」即可（序号不必连续，生成 Word 时按行重新编号）。

用法：
  python prefilter_excel.py <输入.xlsx> <输出.xlsx> --case ../assets/cases/朱跃军事件.json [--no-dedupe]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

ALIASES = {
    "序号": ["序号"],
    "标题": ["标题", "标题/微博内容", "内容", "正文"],
    "URL": ["URL", "url", "原文/评论链接", "链接", "原链接"],
    "倾向性": ["倾向性", "情感倾向", "倾向"],
    "摘要": ["摘要"],
    "来源网站": ["来源网站", "平台"],
    "作者": ["作者", "原文作者", "发布人"],
    "发布时间": ["发布时间", "日期", "时间"],
    "文章类型": ["文章类型"],
}
PLACEHOLDER = {"", "no title", "无", "无标题", "（无标题）", "(无标题)", "none", "-"}
OCR_RE = re.compile(r"(Title)?OCR:IMG:?")
# 「文章类型」必须保留：excel_to_word.py 见到 评论 时按「链接+正文」去重，
# 否则同一视频下的多条评论会被当成重复链接合并掉。
OUT_COLUMNS = ["序号", "标题", "URL", "来源网站", "作者", "发布时间",
               "攻击对象", "攻击词", "内容类型", "重复次数", "文章类型", "原序号", "摘要"]


def text(v) -> str:
    return "" if v is None else str(v).strip()


def map_header(header: list[str]) -> dict[str, int]:
    idx = {}
    for key, names in ALIASES.items():
        for n in names:
            if n in header:
                idx[key] = header.index(n)
                break
    missing = [k for k in ("标题", "URL") if k not in idx]
    if missing:
        sys.exit(f"缺少列 {missing}，表头为：{header}")
    return idx


def compile_groups(groups: dict[str, list[str]]) -> list[tuple[str, re.Pattern]]:
    return [(name, re.compile("|".join(f"(?:{p})" for p in pats))) for name, pats in groups.items()]


def body_of(title: str, summary: str) -> str:
    """评论正文：标题优先，占位标题时退回摘要。"""
    return summary if title.lower() in PLACEHOLDER else title


def split_ocr(body: str) -> tuple[str, str]:
    """拆出评论文字和配图 OCR 文字（平台把 OCR 拼在正文后面）。"""
    m = OCR_RE.search(body)
    if not m:
        return body, ""
    return body[:m.start()].strip(), body[m.end():].strip()


def dedupe_key(s: str) -> str:
    s = re.sub(r"^@[^:：]{1,30}[:：]\s*", "", s)      # 回复前缀「@某人: 」
    s = re.sub(r"\[[^\[\]]{1,8}\]", "", s)             # 表情 [玫瑰]
    s = re.sub(r"[\W_]+", "", s)                        # 空白与标点
    return s[:80]


def find_hits(groups, s: str) -> list[tuple[str, str]]:
    """返回 [(组名, 命中词)]，每组只记首个命中。"""
    out = []
    for name, pat in groups:
        m = pat.search(s)
        if m:
            out.append((name, m.group(0)))
    return out


def run(src: Path, dst: Path, case: dict, dedupe: bool = True) -> dict:
    sentiments = set(case.get("sentiment") or ["负面"])
    targets = compile_groups(case["targets"])
    attacks = compile_groups(case["attack"])
    excludes = compile_groups(case.get("exclude") or {})

    wb = load_workbook(src, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    idx = map_header([text(h) for h in next(rows)])
    get = lambda r, k: text(r[idx[k]]) if k in idx and idx[k] < len(r) else ""

    stats = Counter()
    target_counter, attack_counter = Counter(), Counter()
    exclude_counter = Counter()
    kept: dict[str, dict] = {}
    order: list[str] = []

    for r in rows:
        if not r or all(v is None for v in r):
            continue
        stats["总行数"] += 1
        if "倾向性" in idx and get(r, "倾向性") not in sentiments:
            continue
        stats["倾向性命中"] += 1
        body = body_of(get(r, "标题"), get(r, "摘要"))
        words, ocr = split_ocr(body)
        # 排除词：正文命中任一涉政/巡视举报类词，整条直接剔除，不进 keep/review。
        # 只看评论文字本身（与 attack 判定口径一致），避免配图 OCR 杂字误排除。
        e_hits = find_hits(excludes, words or body)
        if e_hits:
            stats["排除(涉政词)"] += 1
            for n, w in e_hits:
                exclude_counter[w] += 1
            continue
        t_hits = find_hits(targets, body)
        if not t_hits:
            continue
        stats["对象命中(未去重)"] += 1
        key = dedupe_key(body) if dedupe else f"#{stats['对象命中(未去重)']}"
        if key in kept:
            kept[key]["重复次数"] += 1
            continue
        # 判定只看评论文字本身；纯图片评论才看 OCR。配图 OCR 常是搜索页/截图里的杂字，
        # 对象或攻击词只出现在配图里的，一律进「待复核」。
        basis = words or ocr
        a_hits = find_hits(attacks, basis) if find_hits(targets, basis) else []
        kind = "文字" if not ocr else ("图片OCR" if not words else "文字+图片")
        if ocr and words and not find_hits(targets, words):
            kind += "(对象仅见于配图)"
        title = words or ocr or body
        kept[key] = {
            "标题": re.sub(r"\s+", " ", title).lstrip("，,。.、；;：:！!？? "),
            "URL": get(r, "URL"),
            "来源网站": get(r, "来源网站"),
            "作者": get(r, "作者"),
            "发布时间": get(r, "发布时间"),
            "攻击对象": "、".join(n for n, _ in t_hits),
            "攻击词": "、".join(w for _, w in a_hits),
            "内容类型": kind,
            "重复次数": 1,
            "文章类型": get(r, "文章类型") or "评论",
            "原序号": get(r, "序号"),
            "摘要": get(r, "摘要")[:500],
        }
        order.append(key)

    keep = [kept[k] for k in order if kept[k]["攻击词"]]
    review = [kept[k] for k in order if not kept[k]["攻击词"]]
    review.sort(key=lambda x: -x["重复次数"])
    for rec in kept.values():
        for n in rec["攻击对象"].split("、"):
            target_counter[n] += 1
        for a in rec["攻击词"].split("、") if rec["攻击词"] else []:
            attack_counter[a] += 1
    stats["去重后"] = len(order)
    stats["建议保留"] = len(keep)
    stats["待复核"] = len(review)

    write_xlsx(dst, keep, review, stats, target_counter, attack_counter,
               exclude_counter, src.name)
    return dict(stats)


def write_sheet(ws, records: list[dict]) -> None:
    ws.append(OUT_COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E79")
    for i, rec in enumerate(records, 1):
        ws.append([i] + [rec[k] for k in OUT_COLUMNS[1:]])
    widths = {"A": 6, "B": 60, "C": 45, "D": 10, "E": 14, "F": 19, "G": 18, "H": 16, "I": 12, "J": 8, "K": 8, "L": 8, "M": 40}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions


def write_xlsx(dst, keep, review, stats, tc, ac, ec, src_name) -> None:
    wb = Workbook()
    write_sheet(wb.active, keep)
    wb.active.title = "搜索结果"
    write_sheet(wb.create_sheet("待复核"), review)
    st = wb.create_sheet("统计")
    st.append(["来源文件", src_name])
    for k, v in stats.items():
        st.append([k, v])
    st.append([])
    st.append(["攻击对象（去重后条数）", ""])
    for k, v in tc.most_common():
        st.append([k, v])
    st.append([])
    st.append(["攻击词（去重后条数）", ""])
    for k, v in ac.most_common():
        st.append([k, v])
    st.append([])
    st.append(["排除词（命中条数）", ""])
    for k, v in ec.most_common():
        st.append([k, v])
    st.column_dimensions["A"].width = 28
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dst)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--case", type=Path, required=True, help="案件配置 JSON（targets / attack / sentiment）")
    ap.add_argument("--no-dedupe", action="store_true", help="不按正文去重（同一句话在不同视频下各算一条）")
    args = ap.parse_args()
    case = json.loads(args.case.read_text(encoding="utf-8"))
    stats = run(args.xlsx, args.out, case, dedupe=not args.no_dedupe)
    for k, v in stats.items():
        print(f"{k}: {v}")
    print(f"已输出 -> {args.out}")


if __name__ == "__main__":
    main()
