#!/usr/bin/env bash
# 向 macOS 虚拟机的 QEMU monitor 发送命令（宿主机上执行）
#
#   bash qemu-mon.sh 'sendkey ret'              回车，选中 OpenCore 启动项
#   bash qemu-mon.sh 'sendkey kp_enter'         小键盘回车
#   bash qemu-mon.sh 'screendump /tmp/s.ppm'    截图
#   bash qemu-mon.sh 'info status'              运行状态
#
# 原理：dockur 的 QEMU 用 -monitor unix:/run/shm/monitor.sock 暴露控制台，
# 宿主 VNC 5900 转发不通时，这条通道仍然可用。

CMD="${1:?用法: qemu-mon.sh '<monitor 命令>'}"

# 不用 docker exec -i / heredoc：后台（nohup/cron）无终端时会因 stdin 挂起
docker exec macos python3 -c '
import socket, sys, time
cmd = sys.argv[1]
s = socket.socket(socket.AF_UNIX)
s.connect("/run/shm/monitor.sock")
s.settimeout(3)
time.sleep(0.3)
try:
    s.recv(8192)
except Exception:
    pass
s.send((cmd + "\n").encode())
time.sleep(2)
try:
    out = s.recv(8192).decode(errors="replace")
    print(out[-400:])
except Exception:
    pass
' "$CMD"
