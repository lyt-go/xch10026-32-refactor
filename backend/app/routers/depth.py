"""深度确认台账接口：签发/撤回深度确认、登记/核准数值更正、查询回执与审核依据。

路由层只做分派，业务判断在 app.services.depth_ledger 与各领域服务：
  POST /api/depth/confirmations                      — 签发深度确认（凭据）
  GET  /api/depth/confirmations/{id}                 — 查询确认（含撤回结果）
  POST /api/depth/confirmations/{id}/withdraw        — 撤回确认（须说明原因）
  POST /api/depth/corrections                        — 登记数值更正（待核准）
  GET  /api/depth/corrections/{id}                   — 查询更正
  POST /api/depth/corrections/{id}/approve           — 核准更正
  GET  /api/drilling_log/{id}/footage                — 进尺详情（原记录+核准更正+现行值）
  GET  /api/stratum_layer/{id}/review_receipt        — 分层复核回执
  POST /api/profile_section/{id}/receive_confirmation — 剖面接件/更换凭据
  GET  /api/profile_section/{id}/approval_basis      — 回查剖面审核依据
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.schemas import ActionResult
from app.services.depth_ledger import depth_ledger
from app.services.profile_section import ProfileSectionService
from app.services.stratum_layer import StratumLayerService

router = APIRouter(prefix="/api", tags=["深度确认"])


class ConfirmationPayload(BaseModel):
    borehole_id: str


class WithdrawPayload(BaseModel):
    reason: str = ""


class CorrectionPayload(BaseModel):
    log_id: int
    new_depth: str
    reason: str | None = None


class ReceivePayload(BaseModel):
    confirmation_id: int | None = None


@router.post("/depth/confirmations", response_model=ActionResult)
def issue_confirmation(payload: ConfirmationPayload) -> ActionResult:
    record, message = depth_ledger.issue_confirmation(payload.borehole_id.strip())
    return ActionResult(ok=record is not None, message=message, entry=record)


@router.get("/depth/confirmations/{confirmation_id}")
def get_confirmation(confirmation_id: int) -> dict[str, Any]:
    record = depth_ledger.get_confirmation(confirmation_id)
    if record is None:
        return {"error": f"depth_confirmation_{confirmation_id}_not_found"}
    return record


@router.post("/depth/confirmations/{confirmation_id}/withdraw", response_model=ActionResult)
def withdraw_confirmation(confirmation_id: int, payload: WithdrawPayload) -> ActionResult:
    record, message = depth_ledger.withdraw_confirmation(confirmation_id, payload.reason)
    return ActionResult(ok=record is not None, message=message, entry=record)


@router.post("/depth/corrections", response_model=ActionResult)
def request_correction(payload: CorrectionPayload) -> ActionResult:
    record, message = depth_ledger.request_correction(
        payload.log_id, payload.new_depth, payload.reason
    )
    return ActionResult(ok=record is not None, message=message, entry=record)


@router.get("/depth/corrections/{correction_id}")
def get_correction(correction_id: int) -> dict[str, Any]:
    record = depth_ledger.get_correction(correction_id)
    if record is None:
        return {"error": f"depth_correction_{correction_id}_not_found"}
    return record


@router.post("/depth/corrections/{correction_id}/approve", response_model=ActionResult)
def approve_correction(correction_id: int) -> ActionResult:
    record, message = depth_ledger.approve_correction(correction_id)
    return ActionResult(ok=record is not None, message=message, entry=record)


@router.get("/drilling_log/{log_id}/footage")
def footage_detail(log_id: int) -> dict[str, Any]:
    detail = depth_ledger.footage_detail(log_id)
    if detail is None:
        return {"error": f"drilling_log_{log_id}_not_found"}
    return detail


@router.get("/stratum_layer/{entry_id}/review_receipt")
def review_receipt(entry_id: int) -> dict[str, Any]:
    return StratumLayerService().get_review_receipt(entry_id)


@router.post("/profile_section/{entry_id}/receive_confirmation", response_model=ActionResult)
def receive_confirmation(entry_id: int, payload: ReceivePayload) -> ActionResult:
    entry, message = ProfileSectionService().receive_confirmation(
        entry_id, payload.confirmation_id
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/profile_section/{entry_id}/approval_basis")
def approval_basis(entry_id: int) -> dict[str, Any]:
    return ProfileSectionService().get_approval_basis(entry_id)
