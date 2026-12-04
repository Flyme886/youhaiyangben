import json
import re
import secrets
from datetime import date, datetime, timedelta
from time import time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, StrictBool

from .api_wx import Principal, current_principal
from .config import BASE_DIR
from .daily.morning import read_edition, water_preview
from .daily.sources import get_materials
from .daily.subscriptions import get_subscription, set_subscription

router = APIRouter(prefix="/api/wx/daily-reports", tags=["daily-reports"])
templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")


class SubscriptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


def subscription_openid(principal: Principal = Depends(current_principal)) -> str:
    if principal.source != "wechat" or not principal.openid:
        raise HTTPException(status_code=403, detail="请使用微信登录后操作")
    return principal.openid


@router.get("/subscription")
def subscription_status(openid: str = Depends(subscription_openid)):
    return get_subscription(openid)


@router.put("/subscription")
def update_subscription(data: SubscriptionUpdate, openid: str = Depends(subscription_openid)):
    state = set_subscription(openid, data.enabled)
    if data.enabled and not state["bound"]:
        raise HTTPException(status_code=409, detail="请联系管理员绑定企业微信成员账号")
    return state


@router.get("/pushplus-invite")
def pushplus_invite(_: str = Depends(subscription_openid)) -> FileResponse:
    # Each private PNG is named after its expiration timestamp (Unix seconds).
    now = time()
    folder = BASE_DIR / "data" / "pushplus-invite"
    valid = [
        path for path in folder.glob("*.png")
        if len(path.stem) == 10 and path.stem.isascii() and path.stem.isdigit()
        and int(path.stem) > now and path.is_file()
    ]
    if not valid:
        raise HTTPException(status_code=404, detail="暂无有效的日报订阅二维码")
    return FileResponse(max(valid), media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.get("/latest-sections")
def latest_sections(_: str = Depends(subscription_openid)) -> dict:
    channels = {"sjtu": "交大版", "science_edu": "科教圈", "university": "高校群"}
    sections = {key: {"key": key, "label": label, "date": "", "items": []} for key, label in channels.items()}
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    for days_ago in range(14):
        day = today - timedelta(days=days_ago)
        for item in get_materials(day)["items"]:
            section = sections[item["channel"]]
            if not section["date"]:
                section["date"] = str(day)
            if section["date"] == str(day):
                section["items"].append(item)
        if all(section["items"] for section in sections.values()):
            break
    return {"sections": list(sections.values())}


def read_shuiyuan_snapshot() -> dict:
    path = BASE_DIR / "data" / "shuiyuan-risks.json"
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        return {
            "updatedAt": snapshot["updatedAt"],
            "items": [item for item in snapshot["items"] if item.get("reviewMode") == "llm"],
        }
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="水源风险线索正在同步")


@router.get("/shuiyuan-risks")
def shuiyuan_risks(_: str = Depends(subscription_openid)) -> JSONResponse:
    return JSONResponse(read_shuiyuan_snapshot(), headers={"Cache-Control": "private, no-store"})


@router.get("/shuiyuan", response_class=HTMLResponse, include_in_schema=False)
def shuiyuan_page(request: Request, edition_date: date | None = Query(default=None, alias="date")):
    nonce = secrets.token_urlsafe(18)
    context = {"nonce": nonce, "error": "", "items": [], "updated": "", "edition": edition_date}
    status = 200
    try:
        if edition_date:
            edition = read_edition(edition_date)
            if edition is None:
                raise HTTPException(status_code=404, detail="这期晨报暂不可查看")
            snapshot = edition["shuiyuan"]
        else:
            snapshot = read_shuiyuan_snapshot()
        if snapshot:
            context["updated"] = datetime.fromisoformat(snapshot["updatedAt"]).strftime("%m-%d %H:%M")
            context["items"] = [
                {**item, "preview": item.get("preview") or water_preview(item),
                 "url": f"https://shuiyuan.sjtu.edu.cn/t/{item['id']}"}
                for item in snapshot["items"] if re.fullmatch(r"[0-9]{1,20}", str(item.get("id", "")))
            ]
    except HTTPException as exc:
        context["error"] = str(exc.detail)
        status = exc.status_code
    return templates.TemplateResponse(
        request=request, name="shuiyuan-risks.html", context=context,
        status_code=status,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow",
            "Content-Security-Policy": (
                f"default-src 'none'; style-src 'nonce-{nonce}'; "
                "form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
            ),
        },
    )
