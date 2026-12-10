#!/usr/bin/env bash
# 多平台评论定位截图（ego lite）。先在 ego lite 里登录各平台（抖音/头条/微博/快手），再运行：
#   bash capture_multi_platform_ego.sh <links_manifest.json> <输出目录> [--limit N] [--start N] [--chunk 20] [--max-scrolls 20]
# 中断后重跑同一命令即可续跑（已成功 / 已删 / 需登录 的条目跳过）。
# --max-scrolls：抖音评论区最多翻几屏。默认 20（速度/命中折中）；要深挖命中率可设 40（旧抖音专用脚本的默认值）。
# 产出 <输出目录>/screenshots_manifest.json，下一步：
#   python3 crop_screenshots.py <输出目录>/screenshots_manifest.json      # 非抖音平台按 crop 字段裁剪
#   python3 queue_table.py sync <队列表.xlsx> <输出目录>/screenshots_manifest.json
#   python3 build_docx.py ...                                              # 见 SKILL.md
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
MANIFEST="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
mkdir -p "$2"; OUT="$(cd "$2" && pwd)"; shift 2
LIMIT=0; START=1; CHUNK=20; MAX_SCROLLS=20
while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT="$2"; shift 2;;
    --start) START="$2"; shift 2;;
    --chunk) CHUNK="$2"; shift 2;;
    --max-scrolls) MAX_SCROLLS="$2"; shift 2;;
    *) echo "未知参数 $1"; exit 2;;
  esac
done
RUN_ID="$(date +%s)"
CFG=$(python3 -c 'import json,sys; print(json.dumps(dict(manifest=sys.argv[1], outDir=sys.argv[2], limit=int(sys.argv[3]), start=int(sys.argv[4]), chunk=int(sys.argv[5]), runId=sys.argv[6], spaceName="douyin comment capture", maxScrolls=int(sys.argv[7]), delayMin=1500, delayMax=3000)))' \
  "$MANIFEST" "$OUT" "$LIMIT" "$START" "$CHUNK" "$RUN_ID" "$MAX_SCROLLS")

FAILS=0
while true; do
  LOG="$( { echo "const CFG = $CFG;"; cat "$DIR/capture_multi_platform_ego.js"; } | ego-browser nodejs 2>&1 )" || true
  echo "$LOG" | tail -6
  case "$LOG" in
    *"[ego-capture] CONTINUE"*) FAILS=0; sleep 3;;
    *"[ego-capture] DONE"*) echo "完成 -> $OUT/screenshots_manifest.json"; exit 0;;
    *"[ego-capture] STOP"*) exit 3;;
    *) FAILS=$((FAILS+1)); [ "$FAILS" -ge 3 ] && { echo "ego-browser 连续 3 次异常退出，停止"; exit 4; }
       echo "ego-browser 异常退出，10 秒后重试本批"; sleep 10;;
  esac
done
