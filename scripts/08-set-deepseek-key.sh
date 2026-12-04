#!/usr/bin/env bash
# 08 · 配置 DeepSeek API Key（启用 LLM 研判 / 播报）
#
# 用法（key 从 stdin 读，不进 argv / 不落 shell history）：
#   printf '%s' '<DEEPSEEK_KEY>' | bash 08-set-deepseek-key.sh
#   或交互式：  bash 08-set-deepseek-key.sh
#
# 本脚本同时修掉两个会导致「配了 key 也不生效」的真实缺陷：
#   ① openai 包没装 —— llm_reporter.py 用的是 `from openai import OpenAI` 懒导入，
#      没装就抛异常被 catch，静默降级成模板文字。requirements.txt 里也漏了。
#   ② llm_reporter.py 没关「思考模式」——本模型是推理模型，
#      默认思考会吃掉 336~398 token，而 max_tokens 只有 350，正文必被截断。
#      修法：extra_body={"thinking": {"type": "disabled"}}（已在 API 上实测有效）。
set -euo pipefail

APP_DIR=/opt/harmful-sample-web
ENV_FILE=$APP_DIR/.env
REQ_FILE=$APP_DIR/requirements.txt
REPORTER=$APP_DIR/llm_reporter.py
VENV_PY=$APP_DIR/.venv/bin/python
VENV_PIP=$APP_DIR/.venv/bin/pip
SERVICE=harmful-sample-web
STAMP=$(date +%Y%m%d%H%M%S)

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 root 跑（或用 sudo）"
[[ -x "$VENV_PY" ]] || die "找不到 $VENV_PY"

# ── 1. 取 key ───────────────────────────────────────────────────
if [[ -t 0 ]]; then
  printf '粘贴 DeepSeek API Key 后回车（输入不回显）：'
  read -rs DKEY
  printf '\n'
else
  IFS= read -r DKEY || true
fi
DKEY="${DKEY//[[:space:]]/}"
[[ -n "$DKEY" ]] || die "没读到任何内容"
[[ "$DKEY" =~ ^sk-[A-Za-z0-9_-]{16,}$ ]] || die "格式不对：DeepSeek key 形如 sk-...（实际长度 ${#DKEY}）"

# ── 2. 写 .env ──────────────────────────────────────────────────
[[ -f "$ENV_FILE" ]] || die "找不到 $ENV_FILE"
cp -a "$ENV_FILE" "$ENV_FILE.bak.$STAMP"
say "已备份 .env → $ENV_FILE.bak.$STAMP"

if grep -qE '^DEEPSEEK_API_KEY=' "$ENV_FILE"; then
  sed -i -E "s|^DEEPSEEK_API_KEY=.*|DEEPSEEK_API_KEY=${DKEY}|" "$ENV_FILE"
else
  printf '\nDEEPSEEK_API_KEY=%s\n' "$DKEY" >> "$ENV_FILE"
fi
chmod 600 "$ENV_FILE"
say "DEEPSEEK_API_KEY 已写入（长度 ${#DKEY}，不打印明文）"

# ── 3. 补 openai 依赖 ───────────────────────────────────────────
if "$VENV_PY" -c "import openai" 2>/dev/null; then
  say "openai 已安装：$("$VENV_PY" -c 'import openai; print(openai.__version__)')"
else
  say "openai 缺失，正在安装…"
  "$VENV_PIP" install --quiet "openai>=1.40,<3" || die "openai 安装失败"
  say "已安装 openai：$("$VENV_PY" -c 'import openai; print(openai.__version__)')"
fi
if ! grep -qE '^openai' "$REQ_FILE" 2>/dev/null; then
  cp -a "$REQ_FILE" "$REQ_FILE.bak.$STAMP"
  VER=$("$VENV_PY" -c 'import openai; print(openai.__version__)')
  printf 'openai==%s\n' "$VER" >> "$REQ_FILE"
  say "已把 openai==$VER 补进 requirements.txt（原文件备份为 .bak.$STAMP）"
fi

# ── 4. 修 llm_reporter.py 的思考模式截断（幂等）────────────────
cp -a "$REPORTER" "$REPORTER.bak.$STAMP"
set +e
"$VENV_PY" - "$REPORTER" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1])
src = p.read_text(encoding="utf-8")

if "thinking" in src:
    print("· llm_reporter.py 已包含 thinking 参数，跳过")
    raise SystemExit(0)

old = "            max_tokens=350,\n            temperature=0.3,\n            stream=False,\n"
new = (
    "            max_tokens=350,\n"
    "            temperature=0.3,\n"
    '            # 本模型是推理模型：不关思考时 reasoning 会占满 max_tokens，正文被截断。\n'
    '            extra_body={"thinking": {"type": "disabled"}},\n'
    "            stream=False,\n"
)
if old not in src:
    print("! 未匹配到目标代码块，未修改（请人工检查 llm_reporter.py 的调用体）", file=sys.stderr)
    raise SystemExit(3)
p.write_text(src.replace(old, new, 1), encoding="utf-8")
print("· 已为 llm_reporter.py 加入 extra_body=thinking:disabled")
PY
PATCH_RC=$?
set -e
if [[ $PATCH_RC -eq 3 ]]; then
  say "⚠️ 代码块未匹配，已跳过补丁（key 仍已配置）。请人工检查 $REPORTER"
fi

# ── 5. 语法自检，坏了就回滚 ─────────────────────────────────────
if ! "$VENV_PY" -m py_compile "$REPORTER"; then
  cp -a "$REPORTER.bak.$STAMP" "$REPORTER"
  die "llm_reporter.py 语法检查失败，已回滚。key 已写入 .env，可先只启用 excel_to_word 的分类路径"
fi
say "llm_reporter.py 语法检查通过"

# ── 6. 重启 + 健康检查 ──────────────────────────────────────────
systemctl restart "$SERVICE"
sleep 3
STATUS=$(systemctl is-active "$SERVICE" || true)
say "服务状态：$STATUS"
[[ "$STATUS" == "active" ]] || { journalctl -u "$SERVICE" -n 30 --no-pager; die "服务没起来"; }
HC=$(curl -s --noproxy '*' -m 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:8787/api/wx/health || echo 000)
say "健康检查：HTTP $HC"
[[ "$HC" == "200" ]] || die "健康检查没过"

# ── 7. 真实调用验证（加载真实 .env，跑模块自身的 _call_llm）──────
say ""
say "── 真实调用验证：用部署环境跑 llm_reporter._call_llm ──"
cd "$APP_DIR"
# shellcheck disable=SC1091
set -a; source .env; set +a
"$VENV_PY" - <<'PY'
import llm_reporter as r
print("模块读取到的配置：model=%s base=%s key长度=%d enabled=%s"
      % (r.DEEPSEEK_MODEL, r.DEEPSEEK_BASE_URL, len(r.DEEPSEEK_API_KEY), r.LLM_ENABLED))
out = r._call_llm(
    "任务已处理完成，以下是结果数据，请生成播报：\n"
    "文件：test.xlsx\n总链接：10 条\n截图成功：6 条\n需要登录（未采集）：3 条\n"
    "被拦截或空白：1 条\n验证码阻断：0 条\n步骤报错：无"
)
if not out:
    print("✗ _call_llm 返回 None —— 仍在降级。检查上面的报错日志")
    raise SystemExit(1)
print("✓ 返回非空，长度 %d：" % len(out))
print(out)
PY
say ""
say "完成。LLM 研判（excel_to_word.classify_harm）与飞书播报（llm_reporter）两条路径均已具备生效条件。"
