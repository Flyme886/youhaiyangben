import json
import os
import re
import secrets
from datetime import date, datetime, timedelta
from time import time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, StrictBool

from .api_wx import Principal, require_feature
from .config import BASE_DIR
from .daily.morning import read_edition, water_preview
from .daily.sources import get_materials
from .daily import pushplus_friends as friends
from .daily.colleges import COLLEGES, COLLEGE_GROUPS, college_name, normalize, tag_colleges
from .daily.subscriptions import get_subscription, set_subscription

router = APIRouter(prefix="/api/wx/daily-reports", tags=["daily-reports"])
templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")


class SubscriptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


def subscription_openid(principal: Principal = Depends(require_feature("daily_subscription"))) -> str:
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


class CollegeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    colleges: list[str]


@router.get("/colleges")
def college_preferences(openid: str = Depends(subscription_openid)) -> dict:
    return {
        "options": [{"code": code, "name": name} for code, (name, _) in COLLEGES.items()],
        "groups": COLLEGE_GROUPS,
        **friends.get_preferences(openid),
    }


@router.put("/colleges")
def update_colleges(data: CollegeUpdate, openid: str = Depends(subscription_openid)) -> dict:
    unknown = set(data.colleges) - COLLEGES.keys()
    if unknown or len(data.colleges) > len(COLLEGES):
        raise HTTPException(status_code=422, detail="包含未知学院")
    return friends.set_colleges(openid, data.colleges)


@router.post("/pushplus-callback/{secret}", include_in_schema=False)
async def pushplus_callback(secret: str, request: Request) -> dict:
    # PushPlus 回调不带签名，靠只有我们和 PushPlus 知道的路径密钥 + 一次性绑定码防伪造。
    expected = os.environ.get("PUSHPLUS_CALLBACK_SECRET", "")
    if not expected or not secrets.compare_digest(secret, expected):
        raise HTTPException(status_code=404)
    try:
        event = await request.json()
    except ValueError:
        event = {}
    if isinstance(event, dict) and event.get("event") == "add_friend":
        info = event.get("friendInfo") or {}
        friends.bind_friend(str(event.get("qrCode") or ""), str(info.get("token") or ""))
    return {"code": 200, "msg": "success"}


@router.get("/pushplus-invite")
def pushplus_invite(openid: str = Depends(subscription_openid)):
    if friends.configured():
        # 每个用户一张带一次性绑定码的好友码，扫码后回调把学院偏好绑到他的好友令牌上。
        try:
            png = friends.friend_qr_png(friends.issue_bind_code(openid))
        except Exception:
            raise HTTPException(status_code=503, detail="订阅二维码生成失败，请稍后重试")
        media_type = "image/jpeg" if png.startswith(b"\xff\xd8\xff") else "image/png"
        return Response(png, media_type=media_type, headers={"Cache-Control": "private, no-store"})
    return legacy_invite()


def legacy_invite() -> FileResponse:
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


def _prioritize_by_colleges(items: list[dict], followed: list[str], tag_text: bool = False) -> list[dict]:
    wanted = set(followed)
    annotated = []
    for item in items:
        codes = normalize(item.get("colleges"))
        if not codes and tag_text:
            codes = tag_colleges(item.get("title", ""), item.get("text", ""))
        matched = [code for code in codes if code in wanted]
        annotated.append({
            **item,
            "colleges": codes,
            "collegeNames": [college_name(code) for code in (matched or codes)],
            "matchedCollege": bool(matched),
        })
    if wanted:
        annotated.sort(key=lambda entry: not entry["matchedCollege"])
    return annotated


@router.get("/latest-sections")
def latest_sections(openid: str = Depends(subscription_openid)) -> dict:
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
    followed = friends.get_preferences(openid)["colleges"]
    sections["sjtu"]["items"] = _prioritize_by_colleges(sections["sjtu"]["items"], followed, tag_text=True)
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
def shuiyuan_risks(openid: str = Depends(subscription_openid)) -> JSONResponse:
    snapshot = read_shuiyuan_snapshot()
    followed = friends.get_preferences(openid)["colleges"]
    snapshot["items"] = _prioritize_by_colleges(snapshot["items"], followed)
    return JSONResponse(snapshot, headers={"Cache-Control": "private, no-store"})


@router.get("/shuiyuan-risks/{topic_id}")
def shuiyuan_risk_detail(topic_id: str, _: str = Depends(subscription_openid)) -> JSONResponse:
    if not re.fullmatch(r"[0-9]{1,20}", topic_id):
        raise HTTPException(status_code=404, detail="线索不存在")
    path = BASE_DIR / "data" / "shuiyuan-details.json"
    try:
        details = json.loads(path.read_text(encoding="utf-8"))
        entry = (details.get("items") or {}).get(topic_id)
    except (OSError, ValueError):
        entry = None
    if not isinstance(entry, dict):
        raise HTTPException(status_code=404, detail="该线索正文暂未同步")
    return JSONResponse({"id": topic_id, **entry}, headers={"Cache-Control": "private, no-store"})


@router.get("/shuiyuan", response_class=HTMLResponse, include_in_schema=False)
def shuiyuan_page(
    request: Request,
    edition_date: date | None = Query(default=None, alias="date"),
    colleges: str = Query(default=""),
):
    nonce = secrets.token_urlsafe(18)
    followed = normalize(colleges.split(",")) if colleges else []
    context = {
        "nonce": nonce, "error": "", "items": [], "updated": "", "edition": edition_date,
        "followedNames": [college_name(code) for code in followed],
        "collegesQuery": ",".join(followed),
    }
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
            raw_items = [
                {**item, "preview": item.get("preview") or water_preview(item),
                 "url": f"https://shuiyuan.sjtu.edu.cn/t/{item['id']}"}
                for item in snapshot["items"] if re.fullmatch(r"[0-9]{1,20}", str(item.get("id", "")))
            ]
            context["items"] = _prioritize_by_colleges(raw_items, followed)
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
