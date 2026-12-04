#!/usr/bin/env bash
# 07 · 配置微信 AppSecret（启用「微信一键登录」）
#
# 用法（secret 从 stdin 读，不进 argv / 不落 shell history）：
#   printf '%s' '<APP_SECRET>' | bash 07-set-wx-secret.sh
#   或交互式：  bash 07-set-wx-secret.sh   （提示后手动粘贴 + 回车）
#
# 做的事：校验格式 → 备份 .env → 只改 WX_APP_SECRET 一行 → 重启服务 →
#        健康检查 → 用「伪造 code」打微信接口，用返回码证明凭据真伪。
set -euo pipefail

ENV_FILE=/opt/harmful-sample-web/.env
SERVICE=harmful-sample-web
APP_ID_EXPECT=wx163f957c85ceff4b

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 root 跑（或用 sudo）"

# ── 1. 取 secret ────────────────────────────────────────────────
if [[ -t 0 ]]; then
  printf '粘贴 AppSecret 后回车（输入不回显）：'
  read -rs SECRET
  printf '\n'
else
  IFS= read -r SECRET || true
fi
SECRET="${SECRET//[[:space:]]/}"          # 去掉可能被带进来的空白/换行
[[ -n "$SECRET" ]] || die "没读到任何内容"

# 微信 AppSecret：32 位十六进制
if [[ ! "$SECRET" =~ ^[0-9a-fA-F]{32}$ ]]; then
  die "格式不对：AppSecret 应为 32 位十六进制，实际长度 ${#SECRET}（别把 AppID 贴上来了）"
fi

# ── 2. 备份 + 改 .env ───────────────────────────────────────────
[[ -f "$ENV_FILE" ]] || die "找不到 $ENV_FILE"
BAK="${ENV_FILE}.bak.$(date +%Y%m%d%H%M%S)"
cp -a "$ENV_FILE" "$BAK"
say "已备份 .env → $BAK"

if grep -qE '^WX_APP_SECRET=' "$ENV_FILE"; then
  # 只替换这一行；用 | 作分隔符避免 secret 里的 / 出问题
  sed -i -E "s|^WX_APP_SECRET=.*|WX_APP_SECRET=${SECRET}|" "$ENV_FILE"
else
  printf '\nWX_APP_SECRET=%s\n' "$SECRET" >> "$ENV_FILE"
fi
chmod 600 "$ENV_FILE"

APP_ID_NOW=$(grep -E '^WX_APP_ID=' "$ENV_FILE" | head -1 | cut -d= -f2-)
say "WX_APP_ID     = ${APP_ID_NOW}"
say "WX_APP_SECRET = 已写入（长度 ${#SECRET}，不打印明文）"
[[ "$APP_ID_NOW" == "$APP_ID_EXPECT" ]] || say "⚠️ AppID 与预期 ${APP_ID_EXPECT} 不一致，请确认没搞错小程序"

# ── 3. 重启 ─────────────────────────────────────────────────────
systemctl restart "$SERVICE"
sleep 3
STATUS=$(systemctl is-active "$SERVICE" || true)
say "服务状态：$STATUS"
[[ "$STATUS" == "active" ]] || { journalctl -u "$SERVICE" -n 30 --no-pager; die "服务没起来，.env 已备份在 $BAK"; }

# ── 4. 健康检查 ─────────────────────────────────────────────────
HC=$(curl -s --noproxy '*' -m 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:8787/api/wx/health || echo 000)
say "本机健康检查：HTTP $HC"
[[ "$HC" == "200" ]] || die "健康检查没过"

# ── 5. 用伪造 code 证明凭据真伪 ─────────────────────────────────
# code2session 对「凭据正确 + code 无效」返回 errcode 40029（invalid code）；
# 对「appid/secret 错误」返回 40013 / 40125。所以这一步能真正验证凭据。
say ""
say "── 凭据验证（向微信发一个伪造 code）──"
RESP=$(curl -s --noproxy '*' -m 15 \
  "https://api.weixin.qq.com/sns/jscode2session?appid=${APP_ID_NOW}&secret=${SECRET}&js_code=PROBE_INVALID&grant_type=authorization_code")
say "微信返回：$RESP"
case "$RESP" in
  *'"errcode":40029'*|*'"errcode": 40029'*)
    say "✓ 凭据有效（40029 = invalid code，正是「密钥对但 code 假」的预期结果）" ;;
  *'"errcode":40013'*|*'errcode": 40013'*)
    die "✗ AppID 无效（40013）。检查 WX_APP_ID" ;;
  *'"errcode":40125'*|*'errcode": 40125'*)
    die "✗ AppSecret 无效（40125）。可能已被重置，请回后台重新取" ;;
  *openid*)
    say "⚠️ 意外拿到了 openid，说明这个 code 真的有效——脚本逻辑需复核" ;;
  *)
    say "⚠️ 未识别的返回，请人工判断上面的原文" ;;
esac

say ""
say "完成。接下来在手机上：打开体验版 → 打开调试 → 点「微信一键登录」，应直接进入任务页。"
