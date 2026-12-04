"""分拣转介回执接口。

首页桌面通过 ``POST /api/triage/{feedback_id}/referral`` 发出转介；
工作台咨询登记通过 ``/api/triage/referrals`` 核对回执、同步首页更正、
人工确认接待主题、办理后续标签更正。

所有业务流转都在 ``app.services.referral.ReferralService`` 内，路由层只做
参数校验与异常映射。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.referral import (
    ReferralError,
    ReferralNotFound,
    ReferralService,
)

router = APIRouter(tags=["分拣转介回执"])
service = ReferralService()


class ReferralRequestBody(BaseModel):
    feedback_id: int | None = None
    来源反馈id: int | None = None


class ConfirmTopicBody(BaseModel):
    topic: str = Field(min_length=1, max_length=50)
    operator: str = "坐席"


class HandleCorrectionBody(BaseModel):
    decision: str = "apply"  # apply | ignore
    operator: str = "坐席"


def _feedback_id(body: ReferralRequestBody) -> int:
    feedback_id = body.feedback_id if body.feedback_id is not None else body.来源反馈id
    if feedback_id is None:
        raise HTTPException(status_code=422, detail="缺少来源反馈编号 feedback_id")
    return int(feedback_id)


def _labels() -> list[str]:
    # 主题集合与首页分拣台的分类样本保持一致；延迟导入避免循环依赖。
    from app.triage_feature import SAMPLES

    return list(SAMPLES)


def _referral_response(receipt: dict, created: bool) -> dict:
    if created:
        message = f"转介回执已送达咨询登记，独立咨询编号 {receipt['咨询编号']}"
    else:
        message = f"该原反馈已发出过转介，沿用咨询编号 {receipt['咨询编号']}（未重复登记）"
    return {
        "ok": True,
        "message": message,
        "created": created,
        "receipt": receipt,
        "entry": receipt,
        "咨询编号": receipt.get("咨询编号"),
    }


def _create_for_feedback(feedback_id: int) -> dict:
    try:
        receipt, created = service.create_referral(feedback_id)
    except ReferralNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReferralError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _referral_response(receipt, created)


# ---- 首页发起转介（与 /api/triage/{id}/review 同风格，并保留多个别名）----


@router.post("/api/triage/{feedback_id}/referral")
@router.post("/api/triage/{feedback_id}/refer")
@router.post("/api/triage/{feedback_id}/handoff")
def create_referral_for_feedback(feedback_id: int) -> dict:
    return _create_for_feedback(feedback_id)


@router.post("/api/triage/referrals")
@router.post("/api/feature/referral")
def create_referral_collection(body: ReferralRequestBody) -> dict:
    return _create_for_feedback(_feedback_id(body))


# ---- 工作台读取回执 ----


@router.get("/api/triage/referrals")
@router.get("/api/triage/receipts")
@router.get("/api/feature/referrals")
def list_referrals() -> dict:
    items = service.list_receipts()
    return {"ok": True, "items": items, "total": len(items), "labels": _labels()}


@router.get("/api/triage/referrals/{receipt_id}")
def get_referral(receipt_id: int) -> dict:
    receipt = service.get_receipt(receipt_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"分拣转介回执 {receipt_id} 不存在")
    return {"ok": True, "receipt": receipt, "entry": receipt}


@router.get("/api/triage/feedback/{feedback_id}/referral")
def get_referral_by_feedback(feedback_id: int) -> dict:
    receipt = service.find_by_feedback(feedback_id)
    if receipt is None:
        raise HTTPException(
            status_code=404, detail=f"首页反馈 #{feedback_id} 尚无转介回执"
        )
    return {"ok": True, "receipt": receipt, "entry": receipt}


# ---- 更正同步 / 人工确认 / 更正办理 ----


@router.post("/api/triage/referrals/{receipt_id}/sync")
def sync_referral(receipt_id: int) -> dict:
    receipt = service.get_receipt(receipt_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"分拣转介回执 {receipt_id} 不存在")
    try:
        updated = service.sync_from_feedback(int(receipt["来源反馈id"]))
    except ReferralNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="回执关联的反馈已不存在")
    pending = updated.get("待办更正数", 0)
    return {
        "ok": True,
        "message": f"已同步首页最新标签，待办理更正 {pending} 条",
        "receipt": updated,
        "entry": updated,
    }


@router.post("/api/triage/referrals/{receipt_id}/confirm")
def confirm_referral_topic(receipt_id: int, body: ConfirmTopicBody) -> dict:
    try:
        updated = service.confirm_topic(receipt_id, body.topic, operator=body.operator)
    except ReferralNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReferralError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"咨询 {updated['咨询编号']} 已人工确认接待主题「{body.topic}」",
        "receipt": updated,
        "entry": updated,
    }


@router.post(
    "/api/triage/referrals/{receipt_id}/corrections/{event_id}/handle"
)
def handle_correction(
    receipt_id: int, event_id: str, body: HandleCorrectionBody
) -> dict:
    if body.decision not in ("apply", "ignore"):
        raise HTTPException(status_code=422, detail="decision 只能是 apply 或 ignore")
    try:
        updated = service.handle_correction(
            receipt_id, event_id, body.decision, operator=body.operator
        )
    except ReferralNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReferralError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    action_text = "已采用新标签并更新接待主题" if body.decision == "apply" else "已忽略该更正"
    return {
        "ok": True,
        "message": f"更正 {event_id} {action_text}（咨询 {updated['咨询编号']}）",
        "receipt": updated,
        "entry": updated,
    }
