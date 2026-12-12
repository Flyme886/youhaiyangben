"""
小程序专用 REST 接口。

安全约定
--------
1. **绝不返回 task_dir**：那是服务器绝对路径，属于信息泄露。
   `_serialize_task` 负责白名单式输出。
2. 任务和 Word 对所有已通过微信静默登录的使用者共享可见；
   取消、补图、重跑只允许任务创建者操作。
3. 小程序交付面只暴露 Word（.doc/.docx）；ZIP 与中间产物不从小程序接口下发。
4. 下载走 `Path(name).name` 归一，挡住 `../` 穿越。
5. 上传复用与原链路一致的校验规则（.xlsx、排除 `~$` 临时锁文件）。
6. 错误信息与日志统一脱敏，不向小程序暴露服务器绝对路径。
"""

from __future__ import annotations

import re
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from .access_control import (
    AccessCodeError,
    create_access_code,
    disable_access_code,
    ensure_access_schema,
    get_user_access,
    has_feature,
    list_access_codes,
    list_users_access,
    redeem_code,
    set_user_access,
)
from .config import settings
from .db import create_task, get_task, parse_summary, update_task
from .db_wx import (
    ALL_STATUSES,
    ensure_schema,
    query_tasks,
    set_task_owner,
    task_stats,
)
from .task_runner import cancel_task, enqueue_task
from .wechat_auth import (
    WxLoginError,
    code2session,
    issue_token,
    verify_token,
)

router = APIRouter(prefix="/api/wx", tags=["miniprogram"])

API_VERSION = "1.1.0"
LOG_TAIL_LINES = 80


def on_startup() -> None:
    """在 FastAPI startup 里调用：把小程序需要的字段与权限表补齐。"""
    ensure_schema()
    ensure_access_schema()


# --------------------------------------------------------------------------
# 鉴权
# --------------------------------------------------------------------------


@dataclass
class Principal:
    openid: str
    source: str  # wechat

    @property
    def owner_scope(self) -> str:
        """“我的任务”的归属过滤值。"""
        return self.openid


def current_principal(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="缺少登录凭据")

    token = authorization.split(" ", 1)[1].strip()
    payload = verify_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="登录已过期，请重新进入")

    return Principal(openid=str(payload.get("sub") or ""), source=str(payload.get("src") or "wechat"))


def require_feature(feature: str):
    """路由级功能隔离守卫：无对应功能且非管理员一律返回 403。"""
    def _dep(principal: Principal = Depends(current_principal)) -> Principal:
        if not has_feature(principal.openid, feature, source=principal.source):
            raise HTTPException(status_code=403, detail="当前账号未开通该功能")
        return principal
    return _dep


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    access = get_user_access(principal.openid, source=principal.source)
    if not access["is_admin"]:
        raise HTTPException(status_code=403, detail="仅管理员可执行此操作")
    return principal


# --------------------------------------------------------------------------
# 序列化：白名单输出
# --------------------------------------------------------------------------

_TASK_PUBLIC_FIELDS = (
    "id",
    "name",
    "note",
    "status",
    "current_step",
    "created_at",
    "started_at",
    "finished_at",
    "input_filename",
    "docx_count",
    "issue_count",
    "error_message",
)

# 匹配「至少两段」的绝对路径，例如 /opt/app/data/tasks/abc/input.xlsx
# 前置的 (?<![\w:/]) 用来避开 URL 里的路径（https://x.com/a/b 不会被命中，
# 因为 /a 前面是字母 m）。
_ABS_PATH_RE = re.compile(r"(?<![\w:/])(/(?:[\w.\-]+/)+[\w.\-]*)")


def _scrub_paths(text: str | None) -> str:
    """把服务器绝对路径换成占位符，避免信息泄露。"""
    if not text:
        return text or ""
    return _ABS_PATH_RE.sub("<服务器路径>", text)


def _scrub_deep(value):
    """递归脱敏，统一在响应边界做一次。"""
    if isinstance(value, str):
        return _scrub_paths(value)
    if isinstance(value, dict):
        return {key: _scrub_deep(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_scrub_deep(item) for item in value]
    return value


def _serialize_task(task: dict) -> dict:
    """只输出白名单字段。task_dir / summary_json 原始串都不外泄。"""
    out = {key: task.get(key) for key in _TASK_PUBLIC_FIELDS}
    out["started_at"] = out.get("started_at") or None
    out["finished_at"] = out.get("finished_at") or None
    return _scrub_deep(out)


def _is_word_file(filename: str) -> bool:
    return filename.lower().endswith((".doc", ".docx"))


def _list_output_files(task_dir: str) -> list[dict]:
    """小程序只返回 Word 交付文件。"""
    output_dir = Path(task_dir) / "output"
    if not output_dir.exists():
        return []
    files = []
    for path in sorted(output_dir.iterdir()):
        if path.is_file() and _is_word_file(path.name):
            files.append({"name": path.name, "size": path.stat().st_size})
    return files


def _log_tail(task_dir: str) -> str:
    log_path = Path(task_dir) / "run.log"
    if not log_path.exists():
        return ""
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return "\n".join(text.splitlines()[-LOG_TAIL_LINES:])


def _load_task(task_id: str) -> dict:
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


def _can_manage(task: dict, principal: Principal) -> bool:
    owner = str(task.get("owner_openid") or "")
    return bool(principal.openid) and owner == principal.openid


# --------------------------------------------------------------------------
# 登录
# --------------------------------------------------------------------------


@router.post("/login")
def wx_login(payload: dict):
    """小程序静默登录：code → openid → 自定义 token。"""
    code = str((payload or {}).get("code") or "").strip()
    try:
        session = code2session(code)
    except WxLoginError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    token, ttl = issue_token(session["openid"], source="wechat")
    access = get_user_access(session["openid"], source="wechat")
    # session_key 不下发，需要时由服务端另行持有
    return {
        "token": token,
        "openid": session["openid"],
        "expires_in": ttl,
        "access": access,
    }


@router.get("/me")
def wx_me(principal: Principal = Depends(current_principal)):
    """返回当前身份与已开通的功能清单。"""
    access = get_user_access(principal.openid, source=principal.source)
    return {"openid": principal.openid, "source": principal.source, **access}


@router.post("/access/redeem")
def wx_redeem_access(payload: dict, principal: Principal = Depends(current_principal)):
    """输入口令或扫描专属码后解锁对应功能。"""
    code = str((payload or {}).get("code") or "").strip()
    try:
        return redeem_code(principal.openid, code, source=principal.source)
    except AccessCodeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --------------------------------------------------------------------------
# 管理员：口令 / 专属码 & 用户权限管理
# --------------------------------------------------------------------------


@router.get("/admin/codes")
def admin_list_codes(_: Principal = Depends(require_admin)):
    return {"items": list_access_codes()}


@router.post("/admin/codes")
def admin_create_code(payload: dict, _: Principal = Depends(require_admin)):
    body = payload or {}
    try:
        item = create_access_code(
            code=body.get("code"),
            label=str(body.get("label") or ""),
            features=body.get("features") or [],
            grant_admin=bool(body.get("grant_admin")),
            exclusive=bool(body.get("exclusive")),
            max_uses=int(body.get("max_uses") or 0),
            expires_at=str(body.get("expires_at") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return item


@router.delete("/admin/codes/{code}")
def admin_disable_code(code: str, _: Principal = Depends(require_admin)):
    ok = disable_access_code(code)
    if not ok:
        raise HTTPException(status_code=404, detail="口令不存在")
    return {"ok": True}


@router.get("/admin/users")
def admin_list_users(_: Principal = Depends(require_admin)):
    return {"items": list_users_access()}


@router.put("/admin/users/{openid}")
def admin_update_user(openid: str, payload: dict, _: Principal = Depends(require_admin)):
    body = payload or {}
    try:
        access = set_user_access(
            openid,
            is_admin=bool(body.get("is_admin")),
            features=body.get("features") or [],
            include_default=bool(body.get("include_default", True)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"openid": openid, **access}


# --------------------------------------------------------------------------
# 健康 / 统计
# --------------------------------------------------------------------------


@router.get("/health")
def health():
    return {
        "status": "ok",
        "server_time": datetime.now().isoformat(timespec="seconds"),
        "version": API_VERSION,
    }


@router.get("/stats")
def stats(
    scope: str = Query("mine", description="mine 或 all"),
    principal: Principal = Depends(require_feature("tasks")),
):
    owner = None if scope == "all" else principal.owner_scope
    return {
        "scope": "all" if owner is None else "mine",
        **task_stats(owner),
    }


# --------------------------------------------------------------------------
# 任务查询
# --------------------------------------------------------------------------


def _parse_statuses(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    items = [item.strip() for item in raw.split(",") if item.strip()]
    valid = [item for item in items if item in ALL_STATUSES]
    return valid or None


@router.get("/tasks")
def list_tasks(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None, description="逗号分隔，如 queued,running"),
    keyword: str | None = Query(None, max_length=60),
    principal: Principal = Depends(require_feature("tasks")),
):
    """全部任务：已登录使用者共享可见。"""
    rows, total = query_tasks(
        page=page,
        size=size,
        statuses=_parse_statuses(status),
        keyword=(keyword or "").strip(),
        owner_openid=None,
    )
    return _page_payload(rows, total, page, size)


@router.get("/tasks/mine")
def list_my_tasks(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    keyword: str | None = Query(None, max_length=60),
    principal: Principal = Depends(require_feature("tasks")),
):
    """我的任务：严格按创建者微信身份过滤。"""
    rows, total = query_tasks(
        page=page,
        size=size,
        statuses=_parse_statuses(status),
        keyword=(keyword or "").strip(),
        owner_openid=principal.owner_scope,
    )
    return _page_payload(rows, total, page, size)


def _page_payload(rows: list[dict], total: int, page: int, size: int) -> dict:
    return {
        "items": [_serialize_task(row) for row in rows],
        "total": total,
        "page": page,
        "size": size,
        "has_more": page * size < total,
    }


@router.get("/tasks/{task_id}")
def task_detail(task_id: str, principal: Principal = Depends(require_feature("tasks"))):
    task = _load_task(task_id)
    return _scrub_deep(
        {
            **_serialize_task(task),
            "can_manage": _can_manage(task, principal),
            "summary": parse_summary(task),
            "files": _list_output_files(task["task_dir"]),
            "log_tail": _log_tail(task["task_dir"]),
        }
    )


@router.get("/tasks/{task_id}/files")
def task_files(task_id: str, principal: Principal = Depends(require_feature("tasks"))):
    task = _load_task(task_id)
    return _list_output_files(task["task_dir"])


# --------------------------------------------------------------------------
# 任务创建 / 操作
# --------------------------------------------------------------------------


@router.post("/tasks")
async def create_task_api(
    name: str = Form(""),
    note: str = Form(""),
    file: UploadFile = File(...),
    principal: Principal = Depends(require_feature("tasks")),
):
    """上传 .xlsx 建任务。任务名缺省时使用去掉扩展名的文件名。"""
    filename = Path(file.filename or "").name
    if not filename.lower().endswith(".xlsx") or filename.startswith("~$"):
        raise HTTPException(status_code=400, detail="请上传正常的 .xlsx 文件")

    task_id = uuid.uuid4().hex[:12]
    task_dir = settings.task_root / task_id
    (task_dir / "output").mkdir(parents=True, exist_ok=True)
    with (task_dir / "input.xlsx").open("wb") as dst:
        shutil.copyfileobj(file.file, dst)

    task_name = name.strip() or Path(filename).stem
    create_task(task_id, task_name, note.strip(), task_dir, filename)
    set_task_owner(task_id, principal.openid, principal.source)
    enqueue_task(task_id)

    return {"task_id": task_id, "name": task_name}


_RESUMABLE = {"paused_captcha", "partial_completed", "failed", "cancelled"}


@router.post("/tasks/{task_id}/resume")
def resume_task(task_id: str, principal: Principal = Depends(require_feature("tasks"))):
    task = _load_task(task_id)
    if not _can_manage(task, principal):
        raise HTTPException(status_code=404, detail="任务不存在")
    if task["status"] not in _RESUMABLE:
        return {"ok": True, "resumed": False, "status": task["status"]}

    update_task(task_id, status="queued", current_step="小程序端重新排队", error_message="")
    enqueue_task(task_id)
    return {"ok": True, "resumed": True}


@router.post("/tasks/{task_id}/cancel")
def cancel_task_api(task_id: str, principal: Principal = Depends(require_feature("tasks"))):
    task = _load_task(task_id)
    if not _can_manage(task, principal):
        raise HTTPException(status_code=404, detail="任务不存在")
    ok = cancel_task(task_id)
    current = get_task(task_id)
    return {"ok": ok, "status": current["status"] if current else ""}


# --------------------------------------------------------------------------
# 文件下载
# --------------------------------------------------------------------------


@router.get("/tasks/{task_id}/download/{filename}")
def download(task_id: str, filename: str, principal: Principal = Depends(require_feature("tasks"))):
    task = _load_task(task_id)

    # Path(...).name 归一，`../../etc/passwd` 会被压成 `passwd`
    safe_name = Path(filename).name
    if not _is_word_file(safe_name):
        raise HTTPException(status_code=404, detail="文件不存在")

    path = Path(task["task_dir"]) / "output" / safe_name
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")

    return FileResponse(path, filename=safe_name)
