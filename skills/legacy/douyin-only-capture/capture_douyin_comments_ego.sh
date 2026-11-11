#!/usr/bin/env bash
# 抖音评论定位截图（ego lite）。先在 ego lite 里登录抖音，再运行：
#   bash capture_douyin_comments_ego.sh <links_manifest.json> <输出目录> [--limit N] [--start N] [--chunk 20]
# 中断后重跑同一命令即可续跑（已成功 / 已删 的条目跳过）。
# 产出 <输出目录>/screenshots_manifest.json，交给：
#   excel_to_word.py <预筛.xlsx> --output-dir <目录> --screenshots-manifest <输出目录>/screenshots_manifest.json
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
MANIFEST="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
mkdir -p "$2"; OUT="$(cd "$2" && pwd)"; shift 2
LIMIT=0; START=1; CHUNK=20
while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT="$2"; shift 2;;
    --start) START="$2"; shift 2;;
    --chunk) CHUNK="$2"; shift 2;;
    *) echo "未知参数 $1"; exit 2;;
  esac
done
RUN_ID="$(date +%s)"
CFG=$(python3 -c 'import json,sys; print(json.dumps(dict(manifest=sys.argv[1], outDir=sys.argv[2], limit=int(sys.argv[3]), start=int(sys.argv[4]), chunk=int(sys.argv[5]), runId=sys.argv[6], spaceName="douyin comment capture", maxScrolls=40, delayMin=2000, delayMax=4500)))' \
  "$MANIFEST" "$OUT" "$LIMIT" "$START" "$CHUNK" "$RUN_ID")

FAILS=0
while true; do
  LOG="$( { echo "const CFG = $CFG;"; cat "$DIR/capture_douyin_comments_ego.js"; } | ego-browser nodejs 2>&1 | tee /dev/stderr )" || true
  case "$LOG" in
    *"[ego-capture] CONTINUE"*) FAILS=0; sleep 3;;
    *"[ego-capture] DONE"*) echo "完成 -> $OUT/screenshots_manifest.json"; exit 0;;
    *"[ego-capture] STOP"*) exit 3;;
    *) FAILS=$((FAILS+1)); [ "$FAILS" -ge 3 ] && { echo "ego-browser 连续 3 次异常退出，停止"; exit 4; }
       echo "ego-browser 异常退出，10 秒后重试本批"; sleep 10;;
  esac
done
