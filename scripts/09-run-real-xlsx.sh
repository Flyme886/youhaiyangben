#!/usr/bin/env bash
#
# 用一份**真实业务 Excel** 走一遍小程序同款接口，跑完整链路并盯到终态。
#
# 与 04-e2e-test.sh 的区别：
#   04 是造 2 行数据的冒烟测试；本脚本是拿真实文件（上千行、表头五花八门）
#   验证「列别名能不能认出来」「能不能真的跑完」，属于上线前的最后一次真压。
#
# 用法：bash 09-run-real-xlsx.sh <本地已传到服务器的 xlsx 路径> [任务名]
#   例：bash 09-run-real-xlsx.sh /tmp/zhu-21-22.xlsx "朱跃军(21日-22日) 全量验证"

set -uo pipefail

APP_DIR="/opt/harmful-sample-web"
PY="$APP_DIR/.venv/bin/python"
CRED="/root/harmful-sample-web-credentials.txt"
BASE_INPUT="${BASE_INPUT:-https://zhuiguang.click}"
B="${BASE_INPUT%/}/api/wx"
XLSX="${1:?用法: 09-run-real-xlsx.sh <xlsx 路径> [任务名]}"
TASK_NAME="${2:-$(basename "$XLSX" .xlsx)}"
TERMINAL="completed|partial_completed|failed|cancelled|paused_captcha|paused"

log() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m[✗]\033[0m %s\n' "$*" >&2; exit 1; }

[[ -f "$XLSX" ]] || die "找不到 $XLSX"
[[ -f "$CRED" ]] || die "找不到凭据文件 $CRED"

MD5="$(md5sum "$XLSX" | awk '{print $1}')"
log "输入文件：$XLSX
  大小：$(stat -c%s "$XLSX") 字节
  md5 ：$MD5"

# ── 登录 ──────────────────────────────────────────────────────────────
log "密码登录"
PWD_="$(grep -oP '(?<=APP_PASSWORD）：).*' "$CRED" | tr -d ' \r')"
TOKEN="$(curl -sS -m 20 -X POST "$B/login/password" \
  -H 'Content-Type: application/json' \
  -d "$("$PY" -c 'import json,sys;print(json.dumps({"password":sys.argv[1]}))' "$PWD_")" \
  | "$PY" -c 'import sys,json;print(json.load(sys.stdin).get("token",""))')"
[[ -n "$TOKEN" ]] || die "登录失败"
echo "  ✓ token 长度 ${#TOKEN}"

# ── 建任务 ────────────────────────────────────────────────────────────
log "上传建任务（入口 $BASE_INPUT）"
RESP="$(curl -sS -m 600 -X POST "$B/tasks" -H "Authorization: Bearer $TOKEN" \
  -F "name=$TASK_NAME" \
  -F "note=真实业务文件端到端验证" \
  -F "file=@$XLSX")"
echo "  $RESP"
TASK_ID="$(printf '%s' "$RESP" | "$PY" -c 'import sys,json;print(json.load(sys.stdin).get("task_id",""))')"
[[ -n "$TASK_ID" ]] || die "建任务失败"
echo "  TASK_ID=$TASK_ID"

# ── 轮询到终态 ────────────────────────────────────────────────────────
log "轮询任务 $TASK_ID（每 15 秒一次，最多约 100 分钟）"
FINAL=""
DETAIL=""
for i in $(seq 1 400); do
  DETAIL="$(curl -sS -m 30 "$B/tasks/$TASK_ID" -H "Authorization: Bearer $TOKEN")"
  ST="$(printf '%s' "$DETAIL" | "$PY" -c 'import sys,json;print(json.load(sys.stdin).get("status",""))')"
  SP="$(printf '%s' "$DETAIL" | "$PY" -c 'import sys,json;print(json.load(sys.stdin).get("current_step") or "-")')"
  printf '  [%03d] %-18s %s\n' "$i" "$ST" "$SP"
  if [[ "$ST" =~ ^($TERMINAL)$ ]]; then FINAL="$ST"; break; fi
  sleep 15
done

printf '%s' "$DETAIL" > "/tmp/run-$TASK_ID.json"

[[ -n "$FINAL" ]] || die "超时未到终态，最后状态：$ST"

# ── 结果 ──────────────────────────────────────────────────────────────
log "终态：$FINAL"
printf '%s' "$DETAIL" | "$PY" -c '
import json, sys
d = json.load(sys.stdin)
print("  status       :", d.get("status"))
print("  current_step :", d.get("current_step"))
print("  docx_count   :", d.get("docx_count"))
print("  issue_count  :", d.get("issue_count"))
print("  error_message:", (d.get("error_message") or "（无）")[:300])
s = d.get("summary") or {}
m = s.get("meta") or {}
for k in ("sheet","total_data_rows","in_range_rows","out_of_range_rows",
          "unique_records","duplicate_rows","skipped_missing_link","column_alias_map"):
    if k in m: print(f"  {k:20}: {json.dumps(m[k], ensure_ascii=False)}")
print("  docx_files   :", json.dumps(s.get("docx_files"), ensure_ascii=False))
print("  files        :", json.dumps([f.get("name") if isinstance(f,dict) else f
                                      for f in (d.get("files") or [])], ensure_ascii=False))
'

TASK_DIR="$APP_DIR/data/tasks/$TASK_ID"
log "磁盘产物"
if [[ -d "$TASK_DIR/output" ]]; then
  echo "  截图 png ：$(find "$TASK_DIR/output" -name '*.png' 2>/dev/null | wc -l) 张"
  echo "  Word docx：$(find "$TASK_DIR/output" -name '*.docx' 2>/dev/null | wc -l) 份"
  echo "  产物总大小：$(du -sh "$TASK_DIR/output" 2>/dev/null | cut -f1)"
else
  echo "  ⚠️ 找不到 $TASK_DIR/output"
fi

echo
echo "  任务详情已存：/tmp/run-$TASK_ID.json"
echo "  产物目录：$TASK_DIR"
echo "TASK_ID=$TASK_ID"
