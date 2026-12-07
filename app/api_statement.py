"""Authenticated statement review, separate from capture task queues."""
from threading import BoundedSemaphore
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from .api_wx import current_principal, Principal
from .statement.service import detect, get_cases

router = APIRouter(prefix='/api/wx/statements', tags=['statement'])
_slots = BoundedSemaphore(2)

class StatementRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    title: str = Field(default='', max_length=200)
    context: str = Field(default='', max_length=5000)
    questions: str = Field(default='', max_length=3000)
    history: str = Field(default='', max_length=10000)

@router.get('/cases')
def list_cases(principal: Principal = Depends(current_principal)):
    cases = get_cases()
    return {"count": len(cases), "cases": cases}

@router.post('/detect')
def review(payload: StatementRequest, principal: Principal = Depends(current_principal)):
    payload.text = payload.text.strip()
    if not payload.text:
        raise HTTPException(400, '声明文本不能为空')
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, '研判服务繁忙，请稍后重试')
    try:
        return detect(payload)
    finally:
        _slots.release()

class IntakeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)

@router.post('/intake')
def intake(payload: IntakeRequest, principal: Principal = Depends(current_principal)):
    from .statement.intake import parse_input
    if not payload.text.strip():
        raise HTTPException(400, '请先输入材料')
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, '整理服务繁忙，请稍后重试')
    try:
        return parse_input(payload.text)
    finally:
        _slots.release()

@router.post('/event-candidates')
def event_candidates(payload: IntakeRequest, principal: Principal = Depends(current_principal)):
    from .statement.event_matching import search_events
    return search_events(payload.text)

@router.get('/events/{event_id}')
def event_snapshot(event_id: int, principal: Principal = Depends(current_principal)):
    from .statement.intake import snapshot
    if event_id <= 0:
        raise HTTPException(400, '事件编号无效')
    return snapshot(event_id)

@router.get('/taxonomy')
def classification_taxonomy(principal: Principal = Depends(current_principal)):
    from .statement.classification import taxonomy
    return taxonomy()

@router.post('/classify')
def classify_statement(payload: IntakeRequest, principal: Principal = Depends(current_principal)):
    from .statement.classification import classify
    if not payload.text.strip():
        raise HTTPException(400, '请先输入事件材料')
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, '分类服务繁忙，请稍后重试')
    try:
        return classify(payload.text.strip())
    finally:
        _slots.release()

class TemplateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    classification: dict

class DraftRequest(TemplateRequest):
    template_id: str = Field(min_length=1, max_length=100)

@router.post('/template-candidates')
def template_candidates(payload: TemplateRequest, principal: Principal = Depends(current_principal)):
    from .statement.templates import candidates
    try:
        return candidates(payload.text, payload.classification)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, '分类无效或已过期，请根据当前材料重新分类')

@router.post('/template-draft')
def template_draft(payload: DraftRequest, principal: Principal = Depends(current_principal)):
    from .statement.templates import scaffold
    try:
        return scaffold(payload.text, payload.classification, payload.template_id)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, '模板与当前材料或分类不匹配，请重新分类并选择模板')
