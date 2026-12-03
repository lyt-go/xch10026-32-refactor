"""剖面图编绘领域服务：跨模块约束 — 编绘依赖地层数据，提交前检查剖面连通性。

审核通过与深度确认台账挂钩：批准前必须查清本次采用的深度凭据及它的撤回结果；
已批准的剖面保留当时依据，不回放、不撤销。
"""
from __future__ import annotations

import copy
from typing import Any

from app.services.base import BaseModuleService
from app.services.depth_ledger import depth_ledger
from app.store import store


class ProfileSectionService(BaseModuleService):
    MODULE = "profile_section"
    ENTITY = "剖面资料"
    OPERATION_TERM = "开始编绘"
    ACTION_HOLD = None
    LIST_FIELDS = ["剖面编号", "所属项目", "剖面起点", "剖面终点", "水平比例尺", "垂直比例尺", "编绘人", "备注说明"]
    REQUIRED_FIELDS = ["剖面编号", "所属项目", "剖面起点"]
    STATUS_ORDER = ["待编绘", "编绘中", "已提交", "已审核"]
    ACTION_RULES = {"开始编绘": "编绘中", "提交剖面": "已提交", "审核通过": "已审核"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """开始编绘前需确保有地层数据可用。"""
        if action == "开始编绘":
            stratum_rows = store.rows("stratum_layer")
            if not stratum_rows:
                return f"cross_constraint_profile_no_stratum_data"
        if action == "提交剖面":
            bh_rows = store.rows("borehole_record")
            if not any(r.get("status") == "已终孔" for r in bh_rows):
                return f"cross_constraint_profile_no_finalized_borehole"
        return None

    # ------------ 审核通过与深度凭据 ------------

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "审核通过":
            return self._approve_with_basis(entry_id)
        return super()._run_action(entry_id, action)

    def _approve_with_basis(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """审核通过：关联本次采用的深度凭据，批准前查清凭据的撤回结果。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 既有审批不重放：已批准的剖面保留当时依据，重复审核直接返回
        if entry.get("status") == "已审核" and entry.get("审核依据") is not None:
            return entry, f"{self.ENTITY}已审核通过（既有审批不重放）"

        basis = None
        cred = entry.get("采用凭据")
        if cred and cred.get("confirmation_id") is not None:
            # 已接件的剖面：批准前查清本次实际收到的凭据及它的撤回结果，
            # 不能凭迟到的接件确认采用已撤回的凭据
            confirmation = depth_ledger.get_confirmation(int(cred["confirmation_id"]))
            if confirmation is None:
                return None, f"profile_approval_rejected_confirmation_missing_{cred['confirmation_id']}"
            if confirmation.get("status") == "已撤回":
                reason = confirmation.get("撤回原因") or ""
                return None, (
                    f"profile_approval_rejected_confirmation_withdrawn_"
                    f"{cred['confirmation_id']}_{reason}"
                )
            basis = confirmation
        elif depth_ledger.has_any_confirmation():
            # 新开的剖面从现行值取依据：最新一份仍有效的深度确认
            basis = depth_ledger.latest_valid_confirmation()
            if basis is None:
                return None, "profile_approval_rejected_no_valid_depth_confirmation"
        # 台账尚无深度确认：保持原有办理口径

        entry["status"] = "已审核"
        entry["pending"] = False
        entry["abnormal"] = False
        if basis is not None:
            # 剖面审核接口关联本次采用的深度凭据
            entry["审核依据"] = {
                "confirmation_id": basis["id"],
                "borehole_id": basis.get("borehole_id", ""),
                "rounds": copy.deepcopy(basis.get("rounds", [])),
            }
        self._propagate_status_change(entry, "审核通过", "已审核")
        return entry, f"{self.ENTITY}已审核通过"

    def receive_confirmation(
        self, entry_id: int, confirmation_id: int | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._receive_confirmation(entry_id, confirmation_id)

    def _receive_confirmation(
        self, entry_id: int, confirmation_id: int | None
    ) -> tuple[dict[str, Any] | None, str]:
        """剖面接件：关联本次采用的深度凭据；已撤回的凭据不能接件。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已审核":
            return None, f"profile_receive_rejected_already_approved_{entry_id}"
        if confirmation_id is None:
            confirmation = depth_ledger.latest_valid_confirmation()
            if confirmation is None:
                return None, "profile_receive_rejected_no_valid_depth_confirmation"
        else:
            confirmation = depth_ledger.get_confirmation(int(confirmation_id))
            if confirmation is None:
                return None, f"depth_confirmation_{confirmation_id}_not_found"
            if confirmation.get("status") == "已撤回":
                # 迟到的接件确认不能让尚未审批的图采用已撤回的凭据
                return None, f"profile_receive_rejected_confirmation_withdrawn_{confirmation_id}"
        entry["采用凭据"] = {
            "confirmation_id": confirmation["id"],
            "borehole_id": confirmation.get("borehole_id", ""),
            "rounds": copy.deepcopy(confirmation.get("rounds", [])),
        }
        return entry, f"{self.ENTITY}已接件（深度确认 {confirmation['id']}）"

    def get_approval_basis(self, entry_id: int) -> dict[str, Any]:
        """回查剖面的深度凭据：已批准剖面可回查当时深度。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return {"error": f"剖面 {entry_id} 不存在或已归档"}
        return {
            "entry_id": entry_id,
            "剖面编号": entry.get("剖面编号", ""),
            "status": entry.get("status", ""),
            "采用凭据": entry.get("采用凭据"),
            "审核依据": entry.get("审核依据"),
        }

    # ------------ 剖面地层数据 ------------

    def get_profile_strata_data(self, profile_section_id: int) -> dict[str, Any]:
        """获取剖面关联的地层数据，用于可视化。"""
        entry = self.get_entry(profile_section_id)
        if not entry:
            return {"error": f"剖面 {profile_section_id} 不存在"}
        start = entry.get("剖面起点", "")
        end = entry.get("剖面终点", "")
        # 获取所有已划分的地层数据
        stratum_rows = store.rows("stratum_layer")
        borehole_rows = store.rows("borehole_record")
        profile_data = []
        for bh in borehole_rows:
            bh_id = bh.get("钻孔编号", "")
            strata = [
                {
                    "depth": r.get("层底深度", ""),
                    "soil": r.get("岩土名称", ""),
                    "color": r.get("颜色描述", ""),
                    "inclusions": r.get("包含物", ""),
                    "status": r.get("status", ""),
                }
                for r in stratum_rows if r.get("所属钻孔") == bh_id
            ]
            if strata:
                profile_data.append({
                    "borehole_id": bh_id,
                    "elevation": bh.get("孔口标高", ""),
                    "depth": bh.get("钻孔深度", ""),
                    "strata": strata,
                })
        return {
            "profile_section": entry,
            "start": start,
            "end": end,
            "boreholes_count": len(profile_data),
            "borehole_data": profile_data,
        }
