#!/usr/bin/env python3
"""多平台截图后处理：根据 manifest 里记录的 crop 字段，用 PIL 裁剪全视口截图为目标评论区域。

用法：
  python crop_screenshots.py <screenshots_manifest.json> [--output-manifest 输出路径]

说明：
  ego 的 page.screenshot({clip}) 在 body 滚动页有 bug（截出空白），
  多平台脚本改为全视口截图 + 记录 crop 字段，本脚本据此裁剪出干净的目标评论区域。
  裁剪会原地覆盖 screenshots/*.png（备份到 screenshots_full/ 保留全图）。
"""
import json
import os
import sys
import shutil
from pathlib import Path

from PIL import Image


def main():
    manifest_path = Path(sys.argv[1])
    out_dir = manifest_path.parent
    shot_dir = out_dir / "screenshots"
    full_dir = out_dir / "screenshots_full"

    data = json.load(open(manifest_path, encoding="utf-8"))
    items = data.get("items", [])

    try:
        full_dir.mkdir(exist_ok=True)
    except FileExistsError:
        pass

    cropped = 0
    for it in items:
        if it.get("status") != "ok":
            continue
        crop = it.get("crop")
        rel_path = it.get("screenshot_path", "")
        png_path = out_dir / rel_path
        if not crop or not png_path.exists():
            continue
        try:
            # 可重复运行：首次先把全图备份到 screenshots_full/，之后一律从全图备份裁剪，
            # 避免重跑时对已裁过的小图再裁一次、并用小图覆盖全图备份
            full_path = full_dir / png_path.name
            if not full_path.exists():
                shutil.copy2(png_path, full_path)
            img = Image.open(full_path)
            # crop 坐标是 CSS 像素，截图是设备像素。用 img.width / viewportWidth 计算比例
            vw = crop.get("viewportWidth", 1280)
            scale = img.width / max(1, vw)
            x = int(crop["x"] * scale)
            y = int(crop["y"] * scale)
            w = int(crop["width"] * scale)
            h = int(crop["height"] * scale)
            # 边界保护
            x = max(0, min(x, img.width - 1))
            y = max(0, min(y, img.height - 1))
            w = max(1, min(w, img.width - x))
            h = max(1, min(h, img.height - y))
            box = (x, y, x + w, y + h)

            cropped_img = img.crop(box)
            cropped_img.save(png_path)
            cropped += 1
        except Exception as e:
            print(f"  裁剪失败 item {it.get('item_id')}: {e}", file=sys.stderr)

    print(f"裁剪完成：{cropped} 张（全图备份在 {full_dir}）")


if __name__ == "__main__":
    main()
