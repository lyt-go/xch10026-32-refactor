"""深度确认台账：进尺组签发/撤回深度确认，数值更正的登记与核准。

职责划分（配合米值解析重构）：
  - 米值解析统一在 app.services.depth_parsing；
  - 本台账负责深度确认（凭据）的签发、撤回，以及进尺数值更正的登记、核准；
  - 分层复核回执由 stratum_layer 落账，剖面审核依据由 profile_section 落账。

台账记录持久化在 store 的保留模块名（depth_confirmation / depth_correction）下，
不计入业务模块概览；确认与更正一经出具不原地改写，撤回与核准只改状态，
已发出的旧确认不因数值更正而撤销。
"""
from __future__ import annotations

from typing import Any

from app.services.depth_parsing import parse_meter_value_or_none
from app.store import store

CONFIRMATION_MODULE = "depth_confirmation"
CORRECTION_MODULE = "depth_correction"

CONFIRMATION_VALID = "有效"
CONFIRMATION_WITHDRAWN = "已撤回"
CORRECTION_PENDING = "待核准"
CORRECTION_APPROVED = "已核准"


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


class DepthLedgerService:
    """深度确认与数值更正的台账服务。"""

    # ------------ 查询 ------------

    def get_confirmation(self, confirmation_id: int) -> dict[str, Any] | None:
        rows = store.rows(CONFIRMATION_MODULE)
        return next((r for r in rows if r.get("id") == confirmation_id), None)

    def get_correction(self, correction_id: int) -> dict[str, Any] | None:
        rows = store.rows(CORRECTION_MODULE)
        return next((r for r in rows if r.get("id") == correction_id), None)

    def has_any_confirmation(self, borehole_id: str | None = None) -> bool:
        rows = store.rows(CONFIRMATION_MODULE)
        if borehole_id is not None:
            rows = [r for r in rows if r.get("borehole_id") == borehole_id]
        return bool(rows)

    def latest_valid_confirmation(self, borehole_id: str | None = None) -> dict[str, Any] | None:
        """最新一份仍有效的深度确认；已撤回的不在候选内。"""
        rows = [
            r for r in store.rows(CONFIRMATION_MODULE)
            if r.get("status") == CONFIRMATION_VALID
        ]
        if borehole_id is not None:
            rows = [r for r in rows if r.get("borehole_id") == borehole_id]
        return rows[-1] if rows else None

    def approved_corrections(self, log_id: int) -> list[dict[str, Any]]:
        return [
            r for r in store.rows(CORRECTION_MODULE)
            if r.get("log_id") == log_id and r.get("status") == CORRECTION_APPROVED
        ]

    def effective_depth_text(self, log_entry: dict[str, Any]) -> str:
        """现行有效进尺文本：最新已核准更正优先，否则原记录原文。"""
        approved = self.approved_corrections(int(log_entry.get("id", 0)))
        if approved:
            return str(approved[-1].get("更正后进尺深度", ""))
        return str(log_entry.get("进尺深度", ""))

    # ------------ 深度确认（凭据） ------------

    def issue_confirmation(self, borehole_id: str) -> tuple[dict[str, Any] | None, str]:
        """签发深度确认：按签发时的现行值快照各回次，供分层核对与剖面审核采用。"""
        logs = [r for r in store.rows("drilling_log") if r.get("钻孔编号") == borehole_id]
        if not logs:
            return None, f"depth_confirmation_{borehole_id}_no_drilling_log"
        with store.edit(CONFIRMATION_MODULE):
            rows = store.rows(CONFIRMATION_MODULE)
            rounds = []
            for log in logs:
                approved = self.approved_corrections(int(log.get("id", 0)))
                rounds.append({
                    "log_id": log.get("id"),
                    "钻进回次": log.get("钻进回次", ""),
                    "进尺深度": self.effective_depth_text(log),
                    "原始文本": str(log.get("进尺深度", "")),
                    "采用更正id": approved[-1]["id"] if approved else None,
                })
            record = {
                "id": _next_id(rows),
                "borehole_id": borehole_id,
                "rounds": rounds,
                "status": CONFIRMATION_VALID,
                "撤回原因": None,
            }
            rows.append(record)
        return record, f"深度确认已签发（{borehole_id}，{len(rounds)} 回次）"

    def withdraw_confirmation(
        self, confirmation_id: int, reason: str
    ) -> tuple[dict[str, Any] | None, str]:
        """撤回已出具的深度确认（如主管查实串孔），必须说明原因。

        撤回立即在台账生效：尚待审批的剖面不得再采用该凭据；
        已批准的剖面不受影响，其当时依据仍可回查。
        """
        reason = (reason or "").strip()
        if not reason:
            return None, "withdraw_missing_reason"
        with store.edit(CONFIRMATION_MODULE):
            record = self.get_confirmation(confirmation_id)
            if record is None:
                return None, f"depth_confirmation_{confirmation_id}_not_found"
            if record.get("status") == CONFIRMATION_WITHDRAWN:
                return record, f"depth_confirmation_{confirmation_id}_already_withdrawn"
            record["status"] = CONFIRMATION_WITHDRAWN
            record["撤回原因"] = reason
        return record, f"深度确认 {confirmation_id} 已撤回：{reason}"

    # ------------ 数值更正 ------------

    def request_correction(
        self, log_id: int, new_depth: str, reason: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """登记进尺数值更正（待核准）；核准前现行值不变，原记录原文不改写。"""
        log = store.find("drilling_log", log_id)
        if log is None:
            return None, f"drilling_log_{log_id}_not_found"
        new_text = str(new_depth or "").strip()
        if parse_meter_value_or_none(new_text) is None:
            return None, f"depth_correction_invalid_meter_value_{new_text}"
        with store.edit(CORRECTION_MODULE):
            rows = store.rows(CORRECTION_MODULE)
            record = {
                "id": _next_id(rows),
                "log_id": log_id,
                "钻孔编号": log.get("钻孔编号", ""),
                "原记录原文": str(log.get("进尺深度", "")),
                "更正前进尺深度": self.effective_depth_text(log),
                "更正后进尺深度": new_text,
                "原因": (reason or "").strip(),
                "status": CORRECTION_PENDING,
            }
            rows.append(record)
        return record, f"深度更正已登记（待核准）：{new_text}"

    def approve_correction(self, correction_id: int) -> tuple[dict[str, Any] | None, str]:
        """核准数值更正：现行值自此改用更正值；已出具的确认不撤销。"""
        with store.edit(CORRECTION_MODULE):
            record = self.get_correction(correction_id)
            if record is None:
                return None, f"depth_correction_{correction_id}_not_found"
            if record.get("status") == CORRECTION_APPROVED:
                return record, f"depth_correction_{correction_id}_already_approved"
            record["status"] = CORRECTION_APPROVED
        return record, f"深度更正 {correction_id} 已核准"

    # ------------ 进尺详情 ------------

    def footage_detail(self, log_id: int) -> dict[str, Any] | None:
        """进尺详情：原记录原文、核准更正与现行值。"""
        log = store.find("drilling_log", log_id)
        if log is None:
            return None
        corrections = [
            r for r in store.rows(CORRECTION_MODULE) if r.get("log_id") == log_id
        ]
        approved = [r for r in corrections if r.get("status") == CORRECTION_APPROVED]
        return {
            "log_id": log_id,
            "原记录": log,
            "现行进尺深度": self.effective_depth_text(log),
            "更正记录": corrections,
            "核准更正": approved,
        }


depth_ledger = DepthLedgerService()
