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
