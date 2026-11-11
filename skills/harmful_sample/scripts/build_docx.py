#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一 Word 生成器：样本制作器唯一的交付 Word 入口。

每条样本严格三段：N.标题 / 原始链接 / 页面截图，每条独立一页。
版式标准（2026-11-11 定稿）：
- 纸张 A4 21×29.7cm，左右边距 3.175cm，上下 2.54cm
- 标题 10.5pt 不加粗，格式 `N.标题`
- 链接 9pt 蓝色 #0563C1
- 截图段居中：横图（宽≥高）固定宽 14.6cm，竖图（高>宽）固定高 21cm，绝不溢出页面
- 每条样本插分页符，保证「一条样本正好一页」
- 截图缺失则该位置留空白段落，不写任何说明文字（或用 --skip-missing 直接不收录）

输入（--manifest，可给多个，按顺序合并）支持两种清单：
1. 抓取结果清单 screenshots_manifest.json（capture_multi_platform_ego.sh / capture_links.py 的产出）：
   items[{title, link, status, screenshot_path}]，screenshot_path 相对清单所在目录。
2. 旧式清单 items[{title, link, shot_key}] + --shots <目录>（截图为 <shot_key>.png），
   可选 --results 抓取结果 jsonl（legacy mp 链路）。

常用：
  # 把一次或多次抓取里的有效截图出成交付批次（排除已交付过的链接）
  python build_docx.py --manifest 批次A/screenshots_manifest.json 批次B/screenshots_manifest.json \
      --skip-missing --exclude-docx 已交付/*.docx \
      --outdir 交付Word --name "11月12日-抖音-第{cn}批"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.image.image import Image as DocxImage
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_common import USABLE_STATUSES, docx_keys, load_manifest, norm_title, url_key  # noqa: E402

COLOR_LINK = RGBColor(0x05, 0x63, 0xC1)
MAX_W, MAX_H = 14.6, 21.0  # 横图限宽 / 竖图限高（cm），A4 可用宽 14.65cm、可用高 24.62cm
DELETED_HINT = ("不存在", "已删除", "已被删除", "无法查看", "帖子可能已被删除", "内容已失效", "视频不存在")
CN_NUM = "零一二三四五六七八九"


def cn_number(n: int) -> str:
    """1→一，10→十，12→十二，20→二十，35→三十五（批次号够用）。"""
    if n < 10:
        return CN_NUM[n]
    tens, ones = divmod(n, 10)
    return (CN_NUM[tens] if tens > 1 else "") + "十" + (CN_NUM[ones] if ones else "")


def usable(shot: dict | None) -> bool:
    """ok = 抓到正文；deleted = 页面明说已删除，同样是有效证据。"""
    if not shot:
        return False
    if shot.get("status") in USABLE_STATUSES:
        return True
    text = (shot.get("page_text") or "") + " " + (shot.get("page_title") or "")
    return any(h in text for h in DELETED_HINT)


def load_results(paths: list[Path]) -> dict:
    """legacy：从抓取结果（jsonl 或含 results_*.jsonl 的目录）加载 shot_key -> 结果。"""
    out = {}
    for d in paths:
        if not d.exists():
            continue
        files = [d] if d.is_file() else sorted(d.glob("results_*.jsonl"))
        for f in files:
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


def collect(args) -> list[dict]:
    """把所有清单统一成 [{title, link, image(Path|None)}]。"""
    results = load_results([Path(p) for p in args.results])
    shots_dir = Path(args.shots) if args.shots else None
    rows = []
    for mpath in args.manifest:
        mpath = Path(mpath)
        for it in load_manifest(mpath):
            link = it.get("orig_link") or it.get("link") or ""
            img = None
            if it.get("screenshot_path"):
                # 抓取结果清单：status 决定是否可用
                p = Path(it["screenshot_path"])
                p = p if p.is_absolute() else mpath.parent / p
                if usable(it) and p.exists():
                    img = p
            elif it.get("shot_key") is not None and shots_dir:
                p = shots_dir / f"{it['shot_key']}.png"
                shot = results.get(str(it["shot_key"]))
                if p.exists() and (shot is None or usable(shot)):
                    img = p
            rows.append({"title": str(it.get("title") or "").strip(), "link": str(link).strip(), "image": img,
                         "platform": it.get("platform") or it.get("source") or ""})
    return rows


def filter_rows(rows: list[dict], args) -> list[dict]:
    excluded = docx_keys(args.exclude_docx) if args.exclude_docx else set()
    seen, out = set(), []
    stat = {"缺图跳过": 0, "已交付排除": 0, "重复合并": 0}
    for r in rows:
        if args.skip_missing and r["image"] is None:
            stat["缺图跳过"] += 1
            continue
        k = url_key(r["link"])
        if k in excluded:
            stat["已交付排除"] += 1
            continue
        if args.dedupe != "none":
            dk = k if args.dedupe == "url" else (k, norm_title(r["title"]))
            if dk in seen:
                stat["重复合并"] += 1
                continue
            seen.add(dk)
        out.append(r)
    print("筛选：" + "，".join(f"{k} {v}" for k, v in stat.items()) + f"，收录 {len(out)}")
    return out


def new_doc() -> Document:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)
    fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        fonts.set(qn(attr), "微软雅黑")
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)  # A4
    sec.left_margin = sec.right_margin = Cm(3.175)
    sec.top_margin = sec.bottom_margin = Cm(2.54)
    return doc


def add_item(doc, n: int, row: dict) -> bool:
    """写一条样本（三段），返回是否成功附图。"""
    doc.add_paragraph().add_run(f"{n}.{row['title']}").font.size = Pt(10.5)

    r2 = doc.add_paragraph().add_run(row["link"])
    r2.font.size = Pt(9)
    r2.font.color.rgb = COLOR_LINK

    p3 = doc.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    img = row["image"]
    if img is None:
        return False
    try:
        info = DocxImage.from_file(str(img))
        w_px, h_px = info.px_width, info.px_height
        if h_px > w_px:  # 竖屏：限高，宽度按比例（且不超 MAX_W）
            p3.add_run().add_picture(str(img), width=Cm(min(MAX_W, MAX_H * w_px / h_px)), height=Cm(MAX_H))
        else:  # 横屏：限宽
            p3.add_run().add_picture(str(img), width=Cm(MAX_W))
        return True
    except Exception as e:  # 坏图不阻断整批
        print(f"  ! 插图失败 {img.name}: {e}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="清单 + 截图 → 50 条一批的交付 Word")
    ap.add_argument("--manifest", nargs="+", required=True, help="一个或多个清单 json（按顺序合并）")
    ap.add_argument("--outdir", required=True, help="输出目录")
    ap.add_argument("--name", default="第{n:02d}批",
                    help="文件名模板（不含 .docx）：{n}=批次号，{cn}=中文批次号。默认「第{n:02d}批」，"
                         "例：「11月12日-抖音-第{cn}批」")
    ap.add_argument("--batch", type=int, default=50, help="每批条数，默认 50")
    ap.add_argument("--start-num", type=int, default=1, help="样本起始编号，默认 1（编号跨批连续）")
    ap.add_argument("--skip-missing", action="store_true", help="没有可用截图的条目直接不收录（交付时推荐）")
    ap.add_argument("--exclude-docx", nargs="*", default=[], help="已交付的 Word：其中出现过的链接不再收录")
    ap.add_argument("--dedupe", choices=["url", "url+title", "none"], default="url",
                    help="去重口径：url=同一链接/抖音视频只收一条（团队交付惯例，默认）；url+title=同视频不同评论都收")
    ap.add_argument("--no-separate-page", action="store_true", help="不强制一条一页（默认每条独立一页）")
    ap.add_argument("--shots", help="旧式清单（shot_key）用：截图目录")
    ap.add_argument("--results", nargs="*", default=[], help="旧式清单用：抓取结果 jsonl 或目录")
    ap.add_argument("--dry-run", action="store_true", help="只打印筛选结果，不写 Word")
    args = ap.parse_args()

    rows = filter_rows(collect(args), args)
    if args.dry_run or not rows:
        return 0
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    missing = []
    nb = (len(rows) + args.batch - 1) // args.batch
    for b in range(nb):
        chunk = rows[b * args.batch:(b + 1) * args.batch]
        doc = new_doc()
        got = 0
        for i, row in enumerate(chunk):
            idx = args.start_num + b * args.batch + i
            if not args.no_separate_page and i > 0:
                doc.add_page_break()
            if add_item(doc, idx, row):
                got += 1
            else:
                missing.append((idx, row["platform"], row["link"]))
        name = args.name.format(n=b + 1, cn=cn_number(b + 1)) + ".docx"
        doc.save(outdir / name)
        first = args.start_num + b * args.batch
        print(f"{name}: 编号 {first}-{first + len(chunk) - 1}，{len(chunk)} 条，附图 {got}")

    print(f"合计 {len(rows)} 条 / 缺图 {len(missing)} 条")
    for idx, plat, link in missing:
        print(f"  缺图 {idx}. [{plat}] {link}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
