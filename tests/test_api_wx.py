#!/usr/bin/env python3
"""
/api/wx/* 接口集成自检。

用法（在仓库根目录，即 app/ 所在的那一层执行）：

    # 1. 确认 app/ 下已存在 api_wx.py / db_wx.py / wechat_auth.py，并确保 .env 里配好：
    #    WX_TOKEN_SECRET
    # 2. 跑测试（会用独立的临时数据库，不碰 data/app.db）
    python tests/test_api_wx.py

设计说明
--------
- 用独立的临时目录做 DATABASE_PATH / TASK_ROOT，**不会污染生产库**。
- 打桩两处：enqueue_task（不启动真实 worker）、code2session（不真的调微信）。
- 覆盖新的共享读模型：任务和 Word 共享可见；“我的任务”和写操作按创建者隔离。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = next(
    parent for parent in Path(__file__).resolve().parents if (parent / "app" / "api_wx.py").exists()
)
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_SANDBOX = Path(tempfile.mkdtemp(prefix="wx-api-test-"))
os.environ.setdefault("WX_TOKEN_SECRET", "integration-test-secret")
os.environ["DATABASE_PATH"] = str(_SANDBOX / "app.db")
os.environ["TASK_ROOT"] = str(_SANDBOX / "tasks")

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
except ImportError:
    sys.exit("缺少依赖，请先 pip install fastapi httpx python-multipart")

from app import api_wx  # noqa: E402
from app.api_wx import on_startup, router  # noqa: E402
from app.db import create_task, get_task, init_db, update_task  # noqa: E402
from app import db_wx  # noqa: E402

# ---- 打桩：不启动真实 worker，不真调微信 ----
api_wx.enqueue_task = lambda task_id: None
api_wx.code2session = lambda code: {
    "openid": f"o{code}",
    "session_key": "stub-session-key",
    "unionid": "",
}

app = FastAPI()
init_db()
on_startup()
app.include_router(router)
client = TestClient(app)

_OK: list[str] = []
_FAIL: list[str] = []


def check(name: str, condition: bool, extra: object = "") -> None:
    if condition:
        _OK.append(name)
        print(f"  \033[32m[PASS]\033[0m {name}")
    else:
        _FAIL.append(name)
        print(f"  \033[31m[FAIL]\033[0m {name}  {extra}")


def section(title: str) -> None:
    print(f"\n\033[1m=== {title} ===\033[0m")


def headers_for(code: str) -> dict:
    r = client.post("/api/wx/login", json={"code": code})
    return {"Authorization": "Bearer " + r.json()["token"]}


A = headers_for("ALICE")
B = headers_for("BOB")
XLSX = ("t.xlsx", b"PK\x03\x04fake", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

try:
    section("1 · 鉴权边界")
    r = client.get("/api/wx/health")
    check("health 免鉴权且返回 ok", r.status_code == 200 and r.json()["status"] == "ok")
    check("health 字段最小化", set(r.json()) == {"status", "server_time", "version"})
    check("无 token → 401", client.get("/api/wx/tasks/mine").status_code == 401)
    check("伪造 token → 401",
          client.get("/api/wx/tasks/mine", headers={"Authorization": "Bearer a.b"}).status_code == 401)
    check("非 Bearer 头 → 401",
          client.get("/api/wx/tasks/mine", headers={"Authorization": "Basic x"}).status_code == 401)
    check("无 token 访问全部任务 → 401", client.get("/api/wx/tasks").status_code == 401)

    section("2 · 登录")
    r = client.post("/api/wx/login", json={"code": "ALICE"})
    check("微信登录返回 openid", r.json()["openid"] == "oALICE")
    check("登录响应不下发 session_key", "session_key" not in r.text)
    check("登录响应字段恰好为 token/openid/expires_in",
          set(r.json()) == {"token", "openid", "expires_in"})

    section("3 · 上传校验与自动命名")
    check("非 xlsx → 400",
          client.post("/api/wx/tasks", files={"file": ("a.pdf", b"x", "application/pdf")},
                      data={}, headers=A).status_code == 400)
    check("~$ 临时锁文件 → 400",
          client.post("/api/wx/tasks", files={"file": ("~$a.xlsx", b"x", "application/octet-stream")},
                      data={}, headers=A).status_code == 400)
    check("无扩展名 → 400",
          client.post("/api/wx/tasks", files={"file": ("noext", b"x", "application/octet-stream")},
                      data={}, headers=A).status_code == 400)
    r = client.post("/api/wx/tasks", files={"file": XLSX},
                    data={"name": "Alice 的批次"}, headers=A)
    A_TASK = r.json()["task_id"]
    check("合法上传返回 task_id", r.status_code == 200 and bool(A_TASK))
    check("任务名被保留", r.json()["name"] == "Alice 的批次")
    r = client.post("/api/wx/tasks", files={"file": ("监测数据.xlsx", b"PK", "application/octet-stream")},
                    data={}, headers=B)
    check("name 留空时使用无扩展名文件名", r.json()["name"] == "监测数据", r.text)
    B_TASK = r.json()["task_id"]
    check("B 任务归属写入成功", (db_wx.get_task_owner(B_TASK) or {}).get("owner_openid") == "oBOB",
          db_wx.get_task_owner(B_TASK))

    section("4 · 共享读与创建者写")
    all_ids = [x["id"] for x in client.get("/api/wx/tasks", headers=A).json()["items"]]
    check("A 能看到自己的任务", A_TASK in all_ids, all_ids)
    check("A 能看到 B 的任务", B_TASK in all_ids)
    check("B 也能看到全部任务",
          A_TASK in [x["id"] for x in client.get("/api/wx/tasks", headers=B).json()["items"]])
    check("共享读详情", client.get(f"/api/wx/tasks/{B_TASK}", headers=A).status_code == 200)
    check("共享读文件列表", client.get(f"/api/wx/tasks/{B_TASK}/files", headers=A).status_code == 200)
    check("共享读不存在任务的 Word → 404",
          client.get(f"/api/wx/tasks/{B_TASK}/download/not-here.docx", headers=A).status_code == 404)
    check("非创建者取消 → 404", client.post(f"/api/wx/tasks/{B_TASK}/cancel", headers=A).status_code == 404)
    check("非创建者重试 → 404", client.post(f"/api/wx/tasks/{B_TASK}/resume", headers=A).status_code == 404)
    check("不存在的任务 → 404", client.get("/api/wx/tasks/nope123", headers=A).status_code == 404)

    section("5 · 信息泄露")
    body = client.get(f"/api/wx/tasks/{A_TASK}", headers=A).text
    check("响应无 task_dir", "task_dir" not in body)
    check("响应无服务器绝对路径", str(_SANDBOX) not in body and "/data/tasks" not in body)
    check("响应无 summary_json 原串", "summary_json" not in body)
    check("响应无 owner_openid", "owner_openid" not in body)
    check("列表响应同样干净", "task_dir" not in client.get("/api/wx/tasks", headers=A).text)

    section("6 · 我的任务 / 全部任务 / 筛选 / 分页 / 统计")
    for tid, owner, status in [
        ("seed1", "oALICE", "completed"),
        ("seed2", "oALICE", "running"),
        ("seed3", "oALICE", "failed"),
        ("legacy", "", "queued"),
    ]:
        create_task(tid, f"历史{tid}", "", Path(os.environ["TASK_ROOT"]) / tid, "a.xlsx")
        db_wx.set_task_owner(tid, owner, "wechat")
        update_task(tid, status=status)
    # A 名下 4 条；legacy 只属于全部任务；B_TASK 属于 B。

    mine_ids = [x["id"] for x in client.get("/api/wx/tasks/mine", headers=A).json()["items"]]
    check("A 的我的任务不含 B", B_TASK not in mine_ids, mine_ids)
    check("A 的我的任务不含无归属历史任务", "legacy" not in mine_ids)
    all_ids = [x["id"] for x in client.get("/api/wx/tasks", headers=A).json()["items"]]
    check("全部任务包含无归属历史任务", "legacy" in all_ids)

    got = sorted(x["id"] for x in client.get("/api/wx/tasks/mine?status=queued,running", headers=A).json()["items"])
    check("多状态筛选 queued,running → 2 条", got == sorted([A_TASK, "seed2"]), got)
    check("单状态 running → 1 条",
          [x["id"] for x in client.get("/api/wx/tasks/mine?status=running", headers=A).json()["items"]] == ["seed2"])
    check("已完成族 → 1 条",
          [x["id"] for x in client.get("/api/wx/tasks/mine?status=completed,partial_completed",
                                       headers=A).json()["items"]] == ["seed1"])
    check("非法状态值被丢弃且不报错",
          client.get("/api/wx/tasks/mine?status=' OR 1=1--", headers=A).json()["total"] == 4)
    check("合法与非法混合只取合法",
          client.get("/api/wx/tasks/mine?status=running,hack", headers=A).json()["total"] == 1)
    check("关键词搜索任务名",
          [x["id"] for x in client.get("/api/wx/tasks/mine?keyword=Alice", headers=A).json()["items"]] == [A_TASK])

    p1 = client.get("/api/wx/tasks/mine?page=1&size=2", headers=A).json()
    p2 = client.get("/api/wx/tasks/mine?page=2&size=2", headers=A).json()
    check("分页 size=2 返回 2 条", len(p1["items"]) == 2)
    check("首页 has_more=true", p1["has_more"] is True)
    check("page/size/total 正确回显", (p1["page"], p1["size"], p1["total"]) == (1, 2, 4))
    check("末页 has_more=false", len(p2["items"]) == 2 and p2["has_more"] is False, p2)
    check("翻页无重叠", set(x["id"] for x in p1["items"]).isdisjoint({x["id"] for x in p2["items"]}))
    check("size 超上限被拒 422", client.get("/api/wx/tasks/mine?size=999", headers=A).status_code == 422)
    check("page=0 被拒 422", client.get("/api/wx/tasks/mine?page=0", headers=A).status_code == 422)

    s = client.get("/api/wx/stats", headers=A).json()
    check("A 统计 total=4", s["total"] == 4, s)
    check("queued=1 / running=1 / completed=1 / failed=1",
          (s["queued"], s["running"], s["completed"], s["failed"]) == (1, 1, 1, 1), s)
    check("聚合字段 active=2 / done=1 / issue=1",
          (s["active"], s["done"], s["issue"]) == (2, 1, 1), s)
    check("统计自洽（各分项之和 = total）",
          s["active"] + s["done"] + s["issue"] + s["cancelled"] == s["total"], s)
    check("全部任务总数为 6", client.get("/api/wx/tasks?size=100", headers=A).json()["total"] == 6)

    section("7 · 详情结构")
    d = client.get(f"/api/wx/tasks/{A_TASK}", headers=A).json()
    check("必需字段齐备",
          {"id", "name", "note", "status", "current_step", "created_at",
           "files", "summary", "can_manage"} <= set(d))
    check("创建者 can_manage=true", d["can_manage"] is True)
    check("他人任务 can_manage=false",
          client.get(f"/api/wx/tasks/{A_TASK}", headers=B).json()["can_manage"] is False)
    check("新建任务状态为 queued", d["status"] == "queued")
    check("初始 files 为空", d["files"] == [])
    check("未运行时 log_tail 为空串", d["log_tail"] == "")
    check("空时间序列化为 null", d["started_at"] is None and d["finished_at"] is None)

    section("8 · 重试与取消")
    check("queued 任务 resume → resumed=false",
          client.post(f"/api/wx/tasks/{A_TASK}/resume", headers=A).json()
          == {"ok": True, "resumed": False, "status": "queued"})
    check("failed 任务 resume → resumed=true",
          client.post("/api/wx/tasks/seed3/resume", headers=A).json() == {"ok": True, "resumed": True})
    check("重试后落库为 queued", get_task("seed3")["status"] == "queued")

    create_task("seedcancel", "已取消样例", "", Path(os.environ["TASK_ROOT"]) / "seedcancel", "a.xlsx")
    db_wx.set_task_owner("seedcancel", "oALICE", "wechat")
    update_task("seedcancel", status="cancelled")
    check("cancelled 任务可重新处理",
          client.post("/api/wx/tasks/seedcancel/resume", headers=A).json() == {"ok": True, "resumed": True})
    check("cancelled 重试后为 queued", get_task("seedcancel")["status"] == "queued")

    r = client.post(f"/api/wx/tasks/{A_TASK}/cancel", headers=A)
    check("取消 → status=cancelled", r.json()["status"] == "cancelled", r.text)
    check("取消已持久化", get_task(A_TASK)["status"] == "cancelled")
    check("current_step 记为已取消", get_task(A_TASK)["current_step"] == "已取消")
    check("error_message 留痕", get_task(A_TASK)["error_message"] == "用户取消任务")
    check("重复取消 → ok=false 且状态不变",
          client.post(f"/api/wx/tasks/{A_TASK}/cancel", headers=A).json()
          == {"ok": False, "status": "cancelled"})

    section("9 · Word 下载与路径穿越")
    out = Path(os.environ["TASK_ROOT"]) / A_TASK / "output"
    out.mkdir(parents=True, exist_ok=True)
    (out / "第01批.docx").write_bytes(b"DOCX-CONTENT")
    (out / "Word结果.zip").write_bytes(b"ZIP-CONTENT")
    files = client.get(f"/api/wx/tasks/{A_TASK}/files", headers=A).json()
    check("文件列表只含 Word", [f["name"] for f in files] == ["第01批.docx"], files)
    check("共享下载 B 可读",
          client.get(f"/api/wx/tasks/{A_TASK}/download/第01批.docx", headers=B).content == b"DOCX-CONTENT")
    check("下载内容一致",
          client.get(f"/api/wx/tasks/{A_TASK}/download/第01批.docx", headers=A).content == b"DOCX-CONTENT")
    check("以附件形式返回",
          "attachment" in client.get(f"/api/wx/tasks/{A_TASK}/download/第01批.docx",
                                     headers=A).headers.get("content-disposition", ""))
    check("ZIP 不从小程序下发 → 404",
          client.get(f"/api/wx/tasks/{A_TASK}/download/Word结果.zip", headers=A).status_code == 404)
    check("路径穿越 ../ → 404",
          client.get(f"/api/wx/tasks/{A_TASK}/download/..%2F..%2F..%2Fetc%2Fpasswd",
                     headers=A).status_code == 404)
    check("绝对路径注入 → 404",
          client.get(f"/api/wx/tasks/{A_TASK}/download/%2Fetc%2Fpasswd", headers=A).status_code == 404)
    check("不存在的文件 → 404",
          client.get(f"/api/wx/tasks/{A_TASK}/download/zzz.docx", headers=A).status_code == 404)

    section("10 · 服务器路径脱敏")
    leaky = (
        "can't open file '/opt/harmful-sample-web/data/tasks/abc123/"
        "skills/harmful_sample/scripts/excel_to_word.py': [Errno 2] No such file"
    )
    update_task(A_TASK, error_message=leaky, current_step="失败")
    log = Path(os.environ["TASK_ROOT"]) / A_TASK / "run.log"
    log.write_text(
        "[2026-01-01 00:00:00] STEP 预检 Excel\n"
        "/opt/harmful-sample-web/.venv/bin/python "
        "/opt/harmful-sample-web/skills/harmful_sample/scripts/excel_to_word.py\n",
        encoding="utf-8",
    )

    d = client.get(f"/api/wx/tasks/{A_TASK}", headers=A).json()
    check("error_message 里的服务器路径已脱敏",
          "/opt/harmful-sample-web" not in d["error_message"], d["error_message"])
    check("error_message 保留了可读的报错原文",
          "No such file" in d["error_message"], d["error_message"])
    check("log_tail 里的服务器路径已脱敏",
          "/opt/harmful-sample-web" not in d["log_tail"], d["log_tail"])
    check("log_tail 仍保留步骤信息",
          "STEP 预检 Excel" in d["log_tail"], d["log_tail"])
    check("列表接口同样脱敏",
          all("/opt/harmful-sample-web" not in (t.get("error_message") or "")
              for t in client.get("/api/wx/tasks", headers=A).json()["items"]))

    # 反向断言：相对路径、普通中文文案、URL 都不该被误伤
    check("相对路径不被误伤", api_wx._scrub_paths("data/tasks/abc/output") == "data/tasks/abc/output")
    check("中文文案不被误伤", api_wx._scrub_paths("没有产出任何 Word，需要排查后重试")
          == "没有产出任何 Word，需要排查后重试")
    check("URL 不被误伤",
          api_wx._scrub_paths("https://example.com/a/b/c") == "https://example.com/a/b/c")

    nested = api_wx._scrub_deep(
        {"summary": {"cmd": "/opt/app/skills/x/y.py", "n": 3},
         "log_tail": ["/opt/app/data/tasks/t1/run.log"]}
    )
    check("嵌套 dict 被脱敏", nested["summary"]["cmd"] == "<服务器路径>", nested)
    check("嵌套 list 被脱敏", nested["log_tail"][0] == "<服务器路径>", nested)
    check("非字符串值原样保留", nested["summary"]["n"] == 3, nested)

finally:
    shutil.rmtree(_SANDBOX, ignore_errors=True)

print("\n" + "=" * 52)
print(f"结果：{len(_OK)} 通过 / {len(_FAIL)} 失败")
if _FAIL:
    print("失败项：")
    for name in _FAIL:
        print(f"  - {name}")
print("=" * 52)
sys.exit(1 if _FAIL else 0)
