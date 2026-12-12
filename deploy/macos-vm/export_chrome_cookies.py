#!/usr/bin/env python3
"""
从本机 Chrome 导出指定站点的登录态（Playwright storage_state 格式）。

用途：把本机已登录的 Chrome 会话搬到云上环境（macOS 虚拟机 / Windows 云主机），
避免在远端重新扫码、过验证码。

原理（macOS）：
  Chrome 用 Keychain 里名为 "Chrome Safe Storage" 的密码加密 cookie：
    key = PBKDF2-HMAC-SHA1(password, salt=b"saltysalt", iterations=1003, dklen=16)
    cipher = AES-128-CBC，IV = 16 字节 0x20，密文前缀 "v10"
  Chrome 130+ 又加了一层：明文前 32 字节是 SHA256(host_key)，需要剥掉。

依赖：只用标准库 + 系统 openssl，无需 pip 安装。

用法：
  python3 export_chrome_cookies.py --domain xiaohongshu.com --domain weibo.com
  python3 export_chrome_cookies.py --all --output /tmp/state.json

注意：输出文件含明文凭据，脚本会在结束时打印文件权限提醒，别提交进 git。
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CHROME_DIR = Path.home() / "Library/Application Support/Google/Chrome"
KEYCHAIN_SERVICE = "Chrome Safe Storage"
SALT = b"saltysalt"
ITERATIONS = 1003
IV = b" " * 16


def get_safe_storage_password() -> bytes:
    """从 Keychain 读取 Chrome 的加密口令。首次调用系统可能弹窗要求授权。"""
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, check=True, text=True,
        )
        return out.stdout.strip().encode()
    except subprocess.CalledProcessError as e:
        sys.exit(f"[×] 无法从 Keychain 读取 {KEYCHAIN_SERVICE}：{e.stderr.strip()}")


def derive_key(password: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha1", password, SALT, ITERATIONS, 16)


def decrypt_value(enc: bytes, key: bytes) -> str:
    """解密单条 encrypted_value，返回明文；失败返回空串。"""
    if not enc:
        return ""
    prefix, body = enc[:3], enc[3:]
    if prefix not in (b"v10", b"v11"):
        # v20 是 Chrome 的后量子实验格式，暂不支持
        return ""
    try:
        proc = subprocess.run(
            ["openssl", "enc", "-d", "-aes-128-cbc",
             "-K", key.hex(), "-iv", IV.hex(), "-nopad"],
            input=body, capture_output=True, check=True,
        )
        raw = proc.stdout
    except subprocess.CalledProcessError:
        return ""

    # 去掉 PKCS7 padding
    if raw and 1 <= raw[-1] <= 16:
        raw = raw[:-raw[-1]]

    # Chrome 130+：明文前 32 字节是 SHA256(host_key)
    if len(raw) > 32:
        try:
            return raw[32:].decode("utf-8")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def load_cookies(profile: str, key: bytes, domains: list[str], want_all: bool):
    db = CHROME_DIR / profile / "Cookies"
    if not db.exists():
        sys.exit(f"[×] 找不到 Cookies 数据库：{db}\n    确认 Chrome 已安装并至少启动过一次。")

    # 复制到临时目录，避免 Chrome 运行时的数据库锁
    tmp = Path(tempfile.mkdtemp(prefix="chrome-cookie-")) / "Cookies"
    shutil.copy2(db, tmp)
    conn = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT host_key, name, encrypted_value, path, expires_utc, "
        "is_secure, is_httponly, samesite FROM cookies"
    ).fetchall()
    conn.close()
    shutil.rmtree(tmp.parent, ignore_errors=True)

    cookies, skipped, matched = [], 0, 0
    for r in rows:
        host = r["host_key"]
        if not want_all and not any(d in host for d in domains):
            continue
        matched += 1
        value = decrypt_value(r["encrypted_value"], key)
        if not value:
            skipped += 1
            continue
        # Chrome 时间戳：1601-01-01 起的微秒 → Unix 秒
        exp = r["expires_utc"] or 0
        expires = (exp / 1_000_000 - 11644473600) if exp else -1
        cookies.append({
            "name": r["name"],
            "value": value,
            "domain": host,
            "path": r["path"] or "/",
            "expires": expires if expires > 0 else -1,
            "httpOnly": bool(r["is_httponly"]),
            "secure": bool(r["is_secure"]),
            "sameSite": {-1: "Lax", 0: "None", 1: "Lax", 2: "Strict"}.get(r["samesite"], "Lax"),
        })
    return cookies, matched, skipped


def main():
    ap = argparse.ArgumentParser(description="导出 Chrome 登录态为 Playwright storage_state")
    ap.add_argument("--domain", action="append", default=[],
                    help="域名关键词，可重复。例如 --domain xiaohongshu.com")
    ap.add_argument("--all", action="store_true", help="导出全部 cookie（危险，含所有站点）")
    ap.add_argument("--profile", default="Default", help="Chrome 配置文件目录名")
    ap.add_argument("--output", default="storage_state.json", help="输出文件路径")
    args = ap.parse_args()

    if not args.all and not args.domain:
        sys.exit("请用 --domain 指定目标站点，或加 --all 导出全部。")

    print(f"[·] 读取 Keychain 口令…")
    key = derive_key(get_safe_storage_password())
    print(f"[·] 解析 {CHROME_DIR / args.profile / 'Cookies'} …")
    cookies, matched, skipped = load_cookies(args.profile, key, args.domain, args.all)

    state = {"cookies": cookies, "origins": []}
    out = Path(args.output)
    out.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    os.chmod(out, 0o600)

    hosts = sorted({c["domain"] for c in cookies})
    print(f"[✓] 命中 {matched} 条，成功解密 {len(cookies)} 条，跳过 {skipped} 条")
    print(f"[✓] 覆盖 {len(hosts)} 个域名：{', '.join(hosts[:8])}{' …' if len(hosts) > 8 else ''}")
    print(f"[✓] 已写入 {out.resolve()}（权限 600）")
    if skipped:
        print(f"[!] {skipped} 条解密失败，多为 v20 格式或空值，通常不影响登录")
    print("[!] 该文件含明文凭据，不要提交进 git，用完删除")


if __name__ == "__main__":
    main()
