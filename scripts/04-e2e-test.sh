#!/usr/bin/env bash
#
# 阶段四：真实链路端到端验证
#
# 这不是「接口通不通」的验证，而是「这条链路真能不能干活」的验证：
# 真造一份 Excel → 真上传 → 真过 nginx → 真起 chromium → 真出截图 → 真出 Word。
# 项目准则里明确要求：改了真实抓取/LLM/任务进度相关的东西，必须做一次真实小样本验证。
#
# 用法：bash 04-e2e-test.sh [入口地址]
#   入口地址默认 http://127.0.0.1:8787（直连后端）
#   传 https://zhuiguang.click 就变成走公网 + Cloudflare Tunnel 的完整链路

set -euo pipefail

APP_DIR="/opt/harmful-sample-web"
BASE_INPUT="${1:-http://127.0.0.1:8787}"
BASE="${BASE_INPUT%/}/api/wx"
PY="$APP_DIR/.venv/bin/python"
CRED="/root/harmful-sample-web-credentials.txt"
WORK="$(mktemp -d /tmp/hs-e2e-XXXXXX)"
TERMINAL="completed|partial_completed|failed|cancelled|paused_captcha|paused"

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[✗]\033[0m %s\n' "$*" >&2; exit 1; }

[[ -f "$CRED" ]] || die "找不到凭据文件 $CRED，先跑 02-service.sh"

# ────────────────────────────────────────── 1. 造测试 Excel
log "生成测试 Excel（2 条完全无害的公网链接）"
"$PY" - "$WORK/test.xlsx" <<'PYEOF'
import sys
from openpyxl import Workbook

wb = Workbook()
ws = wb.active
ws.append(["序号", "标题/微博内容", "原文/评论链接", "原文作者"])
ws.append([1, "部署冒烟测试 A", "https://example.com", "smoke-test"])
ws.append([2, "部署冒烟测试 B", "https://www.iana.org/help/example-domains", "smoke-test"])
wb.save(sys.argv[1])
PYEOF
ls -l "$WORK/test.xlsx" | sed 's/^/  /'

# ────────────────────────────────────────── 2. 登录
log "密码登录（密码只在管道中流转，不进 argv / env / 日志）"
LOGIN_BODY="$("$PY" - "$CRED" <<'PYEOF'
import json
import re
import sys

text = open(sys.argv[1], encoding="utf-8").read()
match = re.search(r"APP_PASSWORD）：(.+)", text)
if not match:
    raise SystemExit("凭据文件里找不到 APP_PASSWORD")
print(json.dumps({"password": match.group(1).strip()}))
PYEOF
)"
TOKEN="$(printf '%s' "$LOGIN_BODY" | curl -sS -m 20 -X POST "$BASE/login/password" \
  -H 'Content-Type: application/json' -d @- \
  | "$PY" -c 'import sys,json; print(json.load(sys.stdin).get("token",""))')"
[[ -n "$TOKEN" ]] || die "密码登录失败"
echo "  ✓ 已取得令牌（长度 ${#TOKEN}）"
AUTH="Authorization: Bearer $TOKEN"

# ────────────────────────────────────────── 3. 建任务
log "上传 Excel 建任务（入口：$BASE_INPUT）"
CREATE="$(curl -sS -m 180 -X POST "$BASE/tasks" -H "$AUTH" \
  -F "name=部署冒烟测试 $(date +%H%M%S)" \
  -F "note=部署完成后的真实链路验证" \
  -F "file=@$WORK/test.xlsx")"
printf '  %s\n' "$CREATE"
TASK_ID="$(printf '%s' "$CREATE" | "$PY" -c 'import sys,json; print(json.load(sys.stdin)["task_id"])')"

# ────────────────────────────────────────── 4. 轮询到终态
log "轮询任务 $TASK_ID"
FINAL=""
DETAIL=""
for i in $(seq 1 90); do
  DETAIL="$(curl -sS -m 30 "$BASE/tasks/$TASK_ID" -H "$AUTH")"
  ST="$(printf '%s' "$DETAIL" | "$PY" -c 'import sys,json; print(json.load(sys.stdin).get("status",""))')"
  SP="$(printf '%s' "$DETAIL" | "$PY" -c 'import sys,json; print(json.load(sys.stdin).get("current_step") or "-")')"
  printf '  [%02d] status=%-18s step=%s\n' "$i" "$ST" "$SP"
  if [[ "$ST" =~ ^($TERMINAL)$ ]]; then FINAL="$ST"; break; fi
  sleep 5
done
[[ -n "$FINAL" ]] || die "5 分钟内未到终态，最后状态：$ST"

# ────────────────────────────────────────── 5. 详情 + 脱敏检查
log "任务详情（已经过响应层脱敏）"
printf '%s' "$DETAIL" | "$PY" -c '
import json
import sys

d = json.load(sys.stdin)
print("  status       :", d.get("status"))
print("  current_step :", d.get("current_step"))
print("  error_message:", d.get("error_message") or "（无）")
print("  summary      :", json.dumps(d.get("summary"), ensure_ascii=False)[:400])
files = d.get("files") or []
names = [f.get("name") if isinstance(f, dict) else str(f) for f in files]
print("  files        :", json.dumps(names, ensure_ascii=False))
blob = json.dumps(d, ensure_ascii=False)
leaked = [p for p in ("/opt/", "/Users/", "/root/", "/home/", "/tmp/hs-e2e") if p in blob]
print("  ★ 服务器路径残留:", leaked if leaked else "无（脱敏生效）")
tail = (d.get("log_tail") or "").strip().splitlines()[-12:]
print("  --- log_tail 尾部 ---")
for line in tail:
    print("    " + line)
'

# ────────────────────────────────────────── 6. 磁盘产物
log "磁盘产物"
TASK_DIR="$APP_DIR/data/tasks/$TASK_ID"
if [[ -d "$TASK_DIR/output" ]]; then
  find "$TASK_DIR/output" -maxdepth 2 -type f -printf '  %-10s %p\n' 2>/dev/null | sed "s#$APP_DIR/data/tasks/$TASK_ID/##" | head -25
  SHOTS="$(find "$TASK_DIR/output" -name '*.png' 2>/dev/null | wc -l)"
  DOCX="$(find "$TASK_DIR/output" -name '*.docx' 2>/dev/null | wc -l)"
  echo "  --- 统计 ---"
  echo "  截图 png 数量：$SHOTS"
  echo "  Word docx 数量：$DOCX"
else
  warn "找不到 $TASK_DIR/output"
  SHOTS=0; DOCX=0
fi

log "数据库里的任务记录"
DATABASE_PATH="$APP_DIR/data/app.db"
sqlite3 "$DATABASE_PATH" \
  "select id, status, review_mode, substr(coalesce(error_message,''),1,60) from tasks where id='$TASK_ID';" 2>/dev/null \
  | sed 's/^/  /' || echo "  （sqlite3 查询跳过）"

# ────────────────────────────────────────── 7. 判定
log "判定"
echo "  终态：$FINAL"
if [[ "$FINAL" == "completed" || "$FINAL" == "partial_completed" ]]; then
  if [[ "${SHOTS:-0}" -gt 0 ]]; then
    echo "  ✓ 真实链路跑通：截图 $SHOTS 张"
  else
    warn "任务到终态但没有截图，需人工看 log_tail"
  fi
else
  warn "终态为 $FINAL，请查看上方 log_tail 与 error_message"
fi

echo
echo "  产物目录：$TASK_DIR"
echo "  可下载：curl -H \"Authorization: Bearer <token>\" \\"
echo "          \"$BASE_INPUT/api/wx/tasks/$TASK_ID/download/<文件名>\""
