#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取队列表维护：团队只认这一张表，记录每条样本抓没抓、哪天抓的。

队列表（xlsx，单 sheet「抓取队列」）列：
  新序号 / 是否建议保留 / 原标题序号 / 标题 / URL / 来源网站 / 作者 / 发布时间 / 攻击对象 / 攻击词 /
  内容类型 / 重复次数 / 文章类型 / 原序号 / 摘要 / 是否抓取 / 抓取时间
「是否抓取」取值：未抓 / 已抓（有可用截图或已交付）/ 失效（确认抓不到：视频删除、找不到评论等，不必再抓）

子命令：
  init   预筛表 → 新队列表（「搜索结果」在前标「保留」，「待复核」在后标「待复核」，全部「未抓」）
  todo   导出下一批未抓条目为 links_manifest.json，直接喂给 capture_multi_platform_ego.sh
  sync   用抓取结果清单 / 已交付 Word 回写「已抓」（写前自动备份到 _backup/）
  stats  看进度：已抓 / 未抓 / 失效，按来源和保留类型拆分

用法：
  python queue_table.py init  <预筛.xlsx> <队列.xlsx>
  python queue_table.py todo  <队列.xlsx> <links_manifest.json> [--limit 300] [--source 抖音] [--from-seq N]
  python queue_table.py sync  <队列.xlsx> <screenshots_manifest.json|交付.docx ...> [--date 2026-11-12] [--mark-invalid] [--dry-run]
  python queue_table.py stats <队列.xlsx>

对账口径（sample_common.url_key）：抖音按 19 位视频 ID，其他平台按完整 URL。
- todo 导出的清单 item_id = 新序号，sync 时按新序号精确回写（同视频的其他评论不受影响）。
- 其他来源（旧清单、队友交付的 Word）按链接回写：同一链接/视频下的所有行一起标「已抓」（团队惯例）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_common import (  # noqa: E402
    INVALID_STATUSES, USABLE_STATUSES, docx_links, douyin_capture_url, load_manifest, manifest_meta,
    norm_title, url_key,
)

COLUMNS = ["新序号", "是否建议保留", "原标题序号", "标题", "URL", "来源网站", "作者", "发布时间",
           "攻击对象", "攻击词", "内容类型", "重复次数", "文章类型", "原序号", "摘要", "是否抓取", "抓取时间"]
PREFILTER_COLS = ["序号", "标题", "URL", "来源网站", "作者", "发布时间", "攻击对象", "攻击词",
                  "内容类型", "重复次数", "文章类型", "原序号", "摘要"]
DONE, TODO, INVALID = "已抓", "未抓", "失效"
WIDTHS = {"A": 8, "B": 12, "C": 10, "D": 60, "E": 45, "F": 8, "O": 40, "P": 10, "Q": 12}
QUEUE_SOURCE = "queue_table"


# ---------------- 读写 ----------------

class Queue:
    """队列表的薄封装：按表头名取列，保留原表格式，只改单元格值。"""

    def __init__(self, path: Path):
        self.path = path
        self.wb = load_workbook(path)
        self.ws = self.wb.active
        header = [c.value for c in self.ws[1]]
        missing = [c for c in ("新序号", "标题", "URL", "是否抓取", "抓取时间") if c not in header]
        if missing:
            raise SystemExit(f"{path} 不是队列表，缺列：{missing}")
        self.col = {name: i for i, name in enumerate(header)}
        self.rows = [r for r in self.ws.iter_rows(min_row=2) if r[self.col["新序号"]].value is not None]

    def get(self, row, name):
        return row[self.col[name]].value if name in self.col else None

    def set(self, row, name, value):
        row[self.col[name]].value = value

    def status(self, row) -> str:
        return str(self.get(row, "是否抓取") or TODO).strip()

    def backup(self) -> Path:
        bdir = self.path.parent / "_backup"
        bdir.mkdir(exist_ok=True)
        dst = bdir / f"{self.path.stem}_备份_{dt.datetime.now():%Y%m%d_%H%M%S}{self.path.suffix}"
        shutil.copy2(self.path, dst)
        return dst

    def save(self):
        self.wb.save(self.path)


def style_header(ws):
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E79")
    for col, w in WIDTHS.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = ws.dimensions


# ---------------- init ----------------

def cmd_init(a) -> int:
    out = Path(a.queue)
    if out.exists() and not a.force:
        raise SystemExit(f"{out} 已存在；确实要重建请加 --force（旧表会先备份）")
    src = load_workbook(a.prefilter, read_only=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "抓取队列"
    ws.append(COLUMNS)
    seq = 0
    for sheet, label in ((a.keep_sheet, "保留"), (a.review_sheet, "待复核")):
        if sheet not in src.sheetnames:
            print(f"  跳过：预筛表里没有 sheet「{sheet}」")
            continue
        it = src[sheet].iter_rows(values_only=True)
        header = [str(h or "").strip() for h in next(it)]
        idx = {c: header.index(c) for c in PREFILTER_COLS if c in header}
        if "URL" not in idx or "标题" not in idx:
            raise SystemExit(f"sheet「{sheet}」缺 标题/URL 列")
        n = 0
        for r in it:
            if not r or not r[idx["URL"]]:
                continue
            g = lambda c: r[idx[c]] if c in idx else None  # noqa: E731
            seq += 1
            n += 1
            ws.append([seq, label, g("序号"), g("标题"), g("URL"), g("来源网站"), g("作者"), g("发布时间"),
                       g("攻击对象"), g("攻击词"), g("内容类型"), g("重复次数"), g("文章类型"), g("原序号"),
                       g("摘要"), TODO, None])
        print(f"  {sheet} → {n} 行（{label}）")
    style_header(ws)
    if out.exists():
        bdir = out.parent / "_backup"
        bdir.mkdir(exist_ok=True)
        shutil.copy2(out, bdir / f"{out.stem}_备份_{dt.datetime.now():%Y%m%d_%H%M%S}{out.suffix}")
    wb.save(out)
    print(f"已生成 {out}：共 {seq} 行，全部「未抓」")
    return 0


# ---------------- todo ----------------

def cmd_todo(a) -> int:
    q = Queue(Path(a.queue))
    wanted = {TODO} | ({INVALID} if a.include_invalid else set())
    items = []
    for r in q.rows:
        seq = int(q.get(r, "新序号"))
        if seq < a.from_seq or q.status(r) not in wanted:
            continue
        if a.source and str(q.get(r, "来源网站") or "") not in a.source:
            continue
        if a.keep_only and q.get(r, "是否建议保留") != "保留":
            continue
        link = str(q.get(r, "URL") or "").strip()
        items.append({
            "item_id": seq,
            "title": str(q.get(r, "标题") or "").strip(),
            "link": douyin_capture_url(link),  # 抓取用链接（抖音统一 /video/<id>）
            "orig_link": link,                  # 队列表原始链接，交付 Word 里写这个
            "source": q.get(r, "来源网站") or "",
            "keep": q.get(r, "是否建议保留") or "",
        })
        if a.limit and len(items) >= a.limit:
            break
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"source": QUEUE_SOURCE, "queue": str(Path(a.queue).resolve()),
            "exported_at": dt.datetime.now().isoformat(timespec="seconds"), "count": len(items)}
    out.write_text(json.dumps({"meta": meta, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    if items:
        print(f"导出 {len(items)} 条（新序号 {items[0]['item_id']}–{items[-1]['item_id']}）→ {out}")
        print("  来源：" + "，".join(f"{k} {v}" for k, v in Counter(i["source"] for i in items).most_common()))
    else:
        print("没有符合条件的未抓条目")
    return 0


# ---------------- sync ----------------

# 只说明「这一条评论」找不到的失效状态：按链接对账时也只能落到同链接 + 同标题的那一行，
# 不能把同一视频下其他评论一起标失效（视频删除这类整条链接失效的状态才按链接整体标）
PER_COMMENT_INVALID = {"not_found", "no_text"}


def read_source(path: Path, match: str):
    """返回 (口径说明, [(匹配模式, 键, 新状态, 抓取状态)])。键：新序号(int) / url_key / (url_key, 标题)。"""
    if path.suffix.lower() == ".docx":
        return "链接", [("url", url_key(u), DONE, "交付Word") for u in docx_links(path)]
    meta = manifest_meta(path)
    mode = match
    if mode == "auto":
        mode = "id" if meta.get("source") == QUEUE_SOURCE else "url"
    out = []
    for it in load_manifest(path):
        st = str(it.get("status") or "")
        new = DONE if st in USABLE_STATUSES else INVALID if st in INVALID_STATUSES else None
        if new is None:
            continue  # error / captcha / login_required 等：下次还要重试，不回写
        link = it.get("orig_link") or it.get("link") or ""
        m = mode
        if m == "url" and new == INVALID and st in PER_COMMENT_INVALID:
            m = "url+title"
        if m == "id":
            key = int(it["item_id"])
        elif m == "url+title":
            key = (url_key(link), norm_title(it.get("title")))
        else:
            key = url_key(link)
        out.append((m, key, new, st))
    return {"id": "新序号", "url": "链接", "url+title": "链接+标题"}[mode], out


def cmd_sync(a) -> int:
    q = Queue(Path(a.queue))
    date = a.date or dt.date.today().isoformat()
    by = {"id": defaultdict(list), "url": defaultdict(list), "url+title": defaultdict(list)}
    for r in q.rows:
        k = url_key(q.get(r, "URL"))
        by["id"][int(q.get(r, "新序号"))].append(r)
        by["url"][k].append(r)
        by["url+title"][(k, norm_title(q.get(r, "标题")))].append(r)

    changed = Counter()
    for src in a.sources:
        label, entries = read_source(Path(src), a.match)
        stat = Counter()
        for mode, key, new, _st in entries:
            rows = by[mode].get(key)
            if not rows:
                stat["表中无此条"] += 1
                continue
            for r in rows:
                cur = q.status(r)
                if new == DONE and cur != DONE:
                    q.set(r, "是否抓取", DONE)
                    q.set(r, "抓取时间", date)
                    stat["新标已抓"] += 1
                elif new == INVALID and a.mark_invalid and cur == TODO:
                    q.set(r, "是否抓取", INVALID)
                    q.set(r, "抓取时间", date)
                    stat["新标失效"] += 1
                else:
                    stat["无需改动"] += 1
        changed.update({k: v for k, v in stat.items() if k.startswith("新标")})
        print(f"{Path(src).name}（按{label}对账，{len(entries)} 条）："
              + "，".join(f"{k} {v}" for k, v in stat.items()))

    if not changed:
        print("没有需要回写的行")
        return 0
    if a.dry_run:
        print(f"[dry-run] 将改动 {sum(changed.values())} 行，未写入")
        return 0
    print(f"已备份 → {q.backup()}")
    q.save()
    print(f"已写入 {q.path}（{dict(changed)}，抓取时间 {date}）")
    return cmd_stats(a)


# ---------------- stats ----------------

def cmd_stats(a) -> int:
    q = Queue(Path(a.queue))
    total = Counter(q.status(r) for r in q.rows)
    print(f"\n{q.path.name}：共 {len(q.rows)} 行 · " + " · ".join(f"{k} {total.get(k, 0)}" for k in (DONE, TODO, INVALID)))
    for col in ("是否建议保留", "来源网站"):
        if col not in q.col:
            continue
        grid = defaultdict(Counter)
        for r in q.rows:
            grid[q.get(r, col) or "（空）"][q.status(r)] += 1
        print(f"按{col}：")
        for k, c in sorted(grid.items(), key=lambda kv: -sum(kv[1].values())):
            print(f"  {k:<8} 已抓 {c[DONE]:>4}  未抓 {c[TODO]:>4}  失效 {c[INVALID]:>4}")
    dates = Counter(q.get(r, "抓取时间") for r in q.rows if q.status(r) != TODO)
    if dates:
        print("按抓取时间：" + "，".join(f"{k} {v}" for k, v in sorted(dates.items(), key=lambda kv: str(kv[0]))))
    nxt = next((int(q.get(r, "新序号")) for r in q.rows if q.status(r) == TODO), None)
    print(f"下一条未抓：新序号 {nxt}" if nxt else "全部处理完")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="抓取队列表维护", formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="预筛表 → 新队列表")
    p.add_argument("prefilter")
    p.add_argument("queue")
    p.add_argument("--keep-sheet", default="搜索结果")
    p.add_argument("--review-sheet", default="待复核")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("todo", help="导出未抓条目为 links_manifest.json")
    p.add_argument("queue")
    p.add_argument("out")
    p.add_argument("--limit", type=int, default=0, help="最多导出几条（0=全部）")
    p.add_argument("--from-seq", type=int, default=1, help="从哪个新序号开始")
    p.add_argument("--source", nargs="*", help="只导出这些来源网站，如 抖音 微头条")
    p.add_argument("--keep-only", action="store_true", help="只导出「保留」类")
    p.add_argument("--include-invalid", action="store_true", help="连「失效」的也重抓")
    p.set_defaults(fn=cmd_todo)

    p = sub.add_parser("sync", help="用抓取结果 / 交付 Word 回写已抓")
    p.add_argument("queue")
    p.add_argument("sources", nargs="+", help="screenshots_manifest.json 或 交付 .docx")
    p.add_argument("--date", help="抓取时间，默认今天（YYYY-MM-DD）")
    p.add_argument("--match", choices=["auto", "id", "url", "url+title"], default="auto",
                   help="清单的对账口径：auto=todo 导出的按新序号，其余按链接")
    p.add_argument("--mark-invalid", action="store_true", help="视频删除/找不到评论等确认失效的，标「失效」")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_sync)

    p = sub.add_parser("stats", help="进度统计")
    p.add_argument("queue")
    p.set_defaults(fn=cmd_stats)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
