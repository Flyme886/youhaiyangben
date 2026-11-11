#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一 Word 生成器（样本制作器 · 主体系，参数化可多平台复用）

每条样本严格三段：N.标题 / 原始链接 / 页面截图，每条独立一页。
版式标准（2026-11-11 定稿）：
- 纸张 A4 21×29.7cm，左右边距 3.175cm，上下 2.54cm
- 标题 10.5pt 不加粗，格式 `N.标题`
- 链接 9pt 蓝色 #0563C1
- 截图段居中：横图（宽≥高）固定宽 14.6cm，竖图（高>宽）固定高 21cm，绝不溢出页面
- 每条样本插分页符，保证「一条样本正好一页」
- 截图缺失则该位置留空白段落，不写任何说明文字

用法：
  python build_docx.py --manifest <清单.json> --shots <截图目录> \
      [--results <抓取结果.jsonl 或目录...>] --outdir <输出目录> \
      [--prefix 第] [--batch 50] [--separate-page] [--no-separate-page]

清单（manifest）格式：{"items": [{"title": "...", "link": "...", "shot_key": "...", ...}, ...]}
截图文件命名：<shot_key>.png（在 --shots 目录下）
抓取结果（可选）：jsonl 或目录，记录 status；ok/deleted 均视为有效（deleted 页也是证据）。
"""
import argparse
import json
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.image.image import Image as DocxImage
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

COLOR_LINK = RGBColor(0x05, 0x63, 0xC1)
MAX_W, MAX_H = 14.6, 21.0  # 横图限宽 / 竖图限高（cm），A4 可用宽 14.65cm、可用高 24.62cm
DELETED_HINT = ("不存在", "已删除", "已被删除", "无法查看", "帖子可能已被删除", "内容已失效", "视频不存在")


def usable(shot: dict | None) -> bool:
    """ok = 抓到正文；deleted = 页面明说已删除，同样是有效证据。"""
    if not shot:
        return False
    if shot.get("status") in ("ok", "deleted"):
        return True
    text = (shot.get("page_text") or "") + " " + (shot.get("page_title") or "")
    return any(h in text for h in DELETED_HINT)


def load_shots(dirs: list[Path]) -> dict:
    """从抓取结果（jsonl 或目录）加载 shot_key -> 结果。"""
    out = {}
    for d in dirs:
        if not d.exists():
            continue
        files = [d] if d.is_file() else sorted(d.glob("results_*.jsonl"))
        if d.is_file():
            files = [d]
        for f in files:
            if not f.exists():
                continue
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    o = json.loads(line)
                except json.JSONDecodeError:
                    continue
                k = str(o.get("shot_key"))
                if k not in out or o.get("status") == "ok":
                    out[k] = o
    return out


def new_doc() -> Document:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.get_or_add_rFonts()
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        fonts.set(qn(attr), "微软雅黑")
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)  # A4
    sec.left_margin = sec.right_margin = Cm(3.175)
    sec.top_margin = sec.bottom_margin = Cm(2.54)
    return doc


def add_item(doc, n: int, item: dict, shot: dict | None, shots_dir: Path) -> bool:
    """写一条样本（三段），返回是否成功附图。"""
    # 1. 标题
    p = doc.add_paragraph()
    r = p.add_run(f"{n}.{item['title']}")
    r.font.size = Pt(10.5)

    # 2. 链接
    p2 = doc.add_paragraph()
    r2 = p2.add_run(item["link"])
    r2.font.size = Pt(9)
    r2.font.color.rgb = COLOR_LINK

    # 3. 截图（居中，按横/竖屏限宽或限高）
    p3 = doc.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    img = shots_dir / f"{item['shot_key']}.png"
    # 无抓取结果时，只要截图文件存在就直接插图；有抓取结果时按 usable 判断
    should_use = (shot is None and img.exists()) or (shot is not None and usable(shot) and img.exists())
    if should_use:
        try:
            info = DocxImage.from_file(str(img))
            w_px, h_px = info.px_width, info.px_height
            if h_px > w_px:
                # 竖屏：限高，宽度按比例（并保证不超 MAX_W）
                p3.add_run().add_picture(
                    str(img), width=Cm(min(MAX_W, MAX_H * w_px / h_px)), height=Cm(MAX_H)
                )
            else:
                # 横屏：限宽
                p3.add_run().add_picture(str(img), width=Cm(MAX_W))
            return True
        except Exception as e:
            print(f"  ! 插图失败 {img.name}: {e}")
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, help="清单 json，含 items[{title,link,shot_key}]")
    ap.add_argument("--shots", required=True, help="截图目录（<shot_key>.png）")
    ap.add_argument("--results", nargs="+", default=[], help="抓取结果 jsonl 或目录（可选）")
    ap.add_argument("--outdir", required=True, help="输出目录")
    ap.add_argument("--prefix", default="第", help="文件名前缀，默认「第」")
    ap.add_argument("--batch", type=int, default=50, help="每批条数，默认 50")
    ap.add_argument("--no-separate-page", action="store_true", help="不强制一条一页（默认每条独立一页）")
    args = ap.parse_args()

    items = json.loads(Path(args.manifest).read_text(encoding="utf-8"))["items"]
    shots_dir = Path(args.shots)
    shots = load_shots([Path(p) for p in args.results])
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    separate = not args.no_separate_page

    nb = (len(items) + args.batch - 1) // args.batch
    missing = []
    for b in range(nb):
        chunk = items[b * args.batch : (b + 1) * args.batch]
        doc = new_doc()
        got = 0
        for i, item in enumerate(chunk):
            idx = b * args.batch + i + 1
            if separate and i > 0:
                doc.add_page_break()
            shot = shots.get(str(item.get("shot_key")))
            if add_item(doc, idx, item, shot, shots_dir):
                got += 1
            else:
                missing.append((idx, item.get("platform_name") or item.get("platform"), item.get("author", "")))
        name = f"{args.prefix}{b + 1:02d}批.docx"
        doc.save(outdir / name)
        print(f"{name}: {len(chunk)} 条，附图 {got}")

    print(f"合计 {len(items)} 条 / 缺图 {len(missing)} 条")
    for idx, plat, author in missing:
        print(f"  缺图 {idx}. [{plat}] {author}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
