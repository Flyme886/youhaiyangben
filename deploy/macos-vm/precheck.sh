#!/usr/bin/env bash
# dockur/macos 部署前置自检
# 用法：bash precheck.sh
# 结论只有三种：READY / NEED_BARE_METAL / NOT_VIABLE

set -u
G='\033[32m'; R='\033[31m'; Y='\033[33m'; B='\033[36m'; N='\033[0m'
ok(){   printf "  ${G}✓${N} %s\n" "$1"; }
bad(){  printf "  ${R}✗${N} %s\n" "$1"; }
warn(){ printf "  ${Y}!${N} %s\n" "$1"; }
head(){ printf "\n${B}%s${N}\n" "$1"; }

FAIL=0        # 硬阻断
SOFT=0        # 需要换机器
NOTES=""

head "1. 主机基础信息"
ARCH=$(uname -m)
CORES=$(nproc 2>/dev/null || echo "?")
MEMG=$(free -g 2>/dev/null | awk '/^Mem:/{print $2}')
DISKG=$(df -BG / 2>/dev/null | awk 'NR==2{gsub("G","",$4);print $4}')
echo "  架构 $ARCH / CPU ${CORES}核 / 内存 ${MEMG:-?}G / 根分区可用 ${DISKG:-?}G"
[ "$ARCH" = "x86_64" ] && ok "x86_64 架构（dockur 只支持 Intel 版 macOS）" \
  || { bad "架构是 $ARCH，dockur/macos 需要 x86_64 宿主"; FAIL=1; }
[ "${CORES:-0}" -ge 4 ] 2>/dev/null && ok "CPU 核数够" || warn "建议 ≥4 核，当前 ${CORES}"
[ "${MEMG:-0}" -ge 8 ] 2>/dev/null && ok "内存够" || { warn "建议 ≥8G 给 macOS，当前 ${MEMG}G"; SOFT=1; }
[ "${DISKG:-0}" -ge 80 ] 2>/dev/null && ok "磁盘够" || { warn "建议 ≥80G 可用，当前 ${DISKG}G"; SOFT=1; }

head "2. 硬件虚拟化（生死线）"
if [ -e /dev/kvm ]; then
  ok "/dev/kvm 存在"
  ls -l /dev/kvm | sed 's/^/      /'
else
  bad "/dev/kvm 不存在 —— 无法使用 KVM 加速"
  FAIL=1
fi

FLAGS=$(egrep -c '(vmx|svm)' /proc/cpuinfo 2>/dev/null || echo 0)
if [ "${FLAGS:-0}" -gt 0 ]; then
  ok "CPU 暴露虚拟化标志（vmx/svm 计数 $FLAGS）"
else
  bad "CPU 未暴露 vmx/svm —— 云厂商没开嵌套虚拟化，KVM 起不来"
  FAIL=1
fi

VIRT=$(systemd-detect-virt 2>/dev/null || echo unknown)
echo "  虚拟化环境：$VIRT"
case "$VIRT" in
  kvm|vmware|microsoft|xen|amazon) warn "宿主本身是虚拟机，依赖云厂商开启嵌套虚拟化" ;;
  none) ok "看起来是裸金属/物理机" ;;
  *) warn "无法判定虚拟化环境" ;;
esac

head "3. Docker 环境"
if command -v docker >/dev/null 2>&1; then
  ok "$(docker --version 2>/dev/null)"
  docker info >/dev/null 2>&1 && ok "Docker daemon 运行中" || { bad "Docker daemon 未运行或无权限"; FAIL=1; }
else
  bad "未安装 Docker"
  FAIL=1
fi

head "4. 端口占用"
for P in 8006 5900; do
  if (command -v ss >/dev/null && ss -lnt 2>/dev/null | grep -q ":$P ") || \
     (command -v netstat >/dev/null && netstat -lnt 2>/dev/null | grep -q ":$P "); then
    warn "端口 $P 已被占用"
  else
    ok "端口 $P 空闲"
  fi
done

head "5. 结论"
if [ "$FAIL" -eq 0 ] && [ "$SOFT" -eq 0 ]; then
  printf "  ${G}READY${N} —— 可以进入部署，执行 docker compose up -d\n"
  exit 0
elif [ "$FAIL" -eq 0 ]; then
  printf "  ${Y}READY(规格偏小)${N} —— 能跑，但会给 macOS 分很少资源，浏览器会很卡\n"
  exit 0
else
  printf "  ${R}NOT_VIABLE${N} —— 这台机器跑不了 dockur/macos\n\n"
  cat <<'EOF'
  原因：缺少 KVM 或嵌套虚拟化。普通云主机（通用型 ECS / 轻量应用服务器）
  默认不向实例暴露 vmx/svm，这是厂商虚拟化层面的限制，改配置解决不了。

  可选出路：
  A. 换裸金属 / 专属宿主实例（阿里云弹性裸金属、腾讯云黑石），月成本通常 >1000 元
  B. 放弃 macOS，改用 Linux + Xvfb + 有头 Chrome（等价效果，成本为零，见方案文档 2.1）
  C. 租真 Mac：AWS mac2.metal 约 $475/月，或二手 Mac mini 托管约 €75/月
  D. 只在你自己 Mac 上本地跑 docker 验证可行性，不部署到云端
EOF
  exit 1
fi
