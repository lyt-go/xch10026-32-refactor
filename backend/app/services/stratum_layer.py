"""地层划分领域服务：跨模块约束 — 分层必须以钻孔为前提，分层完成后才能编绘剖面、统计参数。

米值解析统一收拢在 app.services.depth_parsing，本服务只保留地层区间的取舍规则；
深度确认（凭据）的签发/撤回在 app.services.depth_ledger，本服务负责把
提交复核时实际接收的回执落到地层记录上。
"""
from __future__ import annotations

import copy
from typing import Any

from app.services.base import BaseModuleService
from app.services.depth_ledger import depth_ledger
from app.services.depth_parsing import meter_text, parse_meter_value_or_none
from app.store import store


class StratumLayerService(BaseModuleService):
    MODULE = "stratum_layer"
    ENTITY = "地层记录"
    OPERATION_TERM = "确认分层"
    ACTION_HOLD = None
    LIST_FIELDS = ["所属钻孔", "层序编号", "层底深度", "岩土名称", "颜色描述", "包含物", "记录人", "备注说明"]
    REQUIRED_FIELDS = ["所属钻孔", "层序编号", "层底深度"]
    STATUS_ORDER = ["待划分", "已划分", "已复核", "有争议"]
    ACTION_RULES = {"确认分层": "已划分", "提交复核": "已复核", "标记争议": "有争议"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """提交复核前，需要当前钻孔的钻探日志已审阅。"""
        if action != "提交复核":
            return None
        borehole_id = entry.get("所属钻孔", "")
        log_rows = store.rows("drilling_log")
        bh_logs = [r for r in log_rows if r.get("钻孔编号") == borehole_id]
        if not any(r.get("status") == "已审阅" for r in bh_logs):
            return f"cross_constraint_stratum_{borehole_id}_drilling_log_not_reviewed"
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """当标记争议时，联动将所属钻孔标记为异常。"""
        if action == "标记争议":
            borehole_id = entry.get("所属钻孔", "")
            with store.edit("borehole_record"):
                bh_rows = store.rows("borehole_record")
                for bh in bh_rows:
                    if bh.get("钻孔编号") == borehole_id:
                        bh["abnormal"] = True
                        break

    # ------------ 提交复核与确认回执 ------------

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "提交复核":
            return self._submit_review(entry_id)
        return super()._run_action(entry_id, action)

    def _submit_review(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """提交复核：保存实际确认回执；重投只返回当时实际接收的原文和回次。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 重投幂等：已接收回执的，只返回当时实际接收的原文和回次，
        # 不按当前进尺重新算一个值
        receipt = entry.get("复核回执")
        if receipt and receipt.get("received"):
            return entry, f"{self.ENTITY}已提交复核（重投返回当时接收的回执）"

        constraint_err = self._check_cross_constraint(entry, "提交复核", "已复核")
        if constraint_err:
            return None, constraint_err

        borehole_id = entry.get("所属钻孔", "")
        confirmation = depth_ledger.latest_valid_confirmation(borehole_id)
        if confirmation is not None:
            # 分层复核保存实际确认回执：当时实际接收的原文和回次
            entry["复核回执"] = {
                "confirmation_id": confirmation["id"],
                "received": True,
                "rounds": copy.deepcopy(confirmation.get("rounds", [])),
            }
        elif depth_ledger.has_any_confirmation(borehole_id):
            # 未接收过的办理要用当时仍有资格的材料；材料已撤回则须重新核验后继续
            return None, f"cross_constraint_stratum_{borehole_id}_depth_confirmation_withdrawn"
        # 该钻孔从未签发深度确认：保持原有办理口径，直接复核

        entry["status"] = "已复核"
        entry["pending"] = True
        entry["abnormal"] = False
        self._propagate_status_change(entry, "提交复核", "已复核")
        return entry, f"{self.ENTITY}已提交复核"

    def get_review_receipt(self, entry_id: int) -> dict[str, Any]:
        """重新打开分层复核：核对实际采用的记录与原接收是否已经提交。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return {"error": f"地层记录 {entry_id} 不存在或已归档"}
        receipt = entry.get("复核回执")
        result: dict[str, Any] = {
            "entry_id": entry_id,
            "所属钻孔": entry.get("所属钻孔", ""),
            "status": entry.get("status", ""),
            "received": bool(receipt and receipt.get("received")),
            "receipt": receipt,
            "confirmation_status": None,
            "撤回原因": None,
        }
        if receipt and receipt.get("confirmation_id") is not None:
            confirmation = depth_ledger.get_confirmation(int(receipt["confirmation_id"]))
            if confirmation is not None:
                # 撤回先在分层台账生效：这里能查到所用凭据的撤回结果
                result["confirmation_status"] = confirmation.get("status")
                result["撤回原因"] = confirmation.get("撤回原因")
        return result

    # ------------ 地层区间查询 ------------

    def get_stratum_by_depth_range(
        self, borehole_id: str, top_depth: float, bottom_depth: float
    ) -> list[dict[str, Any]]:
        """按深度范围查询地层（供剖面图编绘和承载力分析使用）。

        仍按各记录实际层界筛选和排序；无法解读的层底深度按 0 参与筛选，
        排序沿用原口径（空文本按 0，其余无法解读文本照常抛错）。
        """
        rows = store.rows(self.MODULE)
        result = []
        for row in rows:
            if row.get("所属钻孔") != borehole_id:
                continue
            parsed = parse_meter_value_or_none(row.get("层底深度", "0"))
            # 保留原有错误行为：无法解读的层底深度按 0 参与筛选
            depth = parsed if parsed is not None else 0
            if top_depth <= depth <= bottom_depth:
                result.append(row)
        return sorted(
            result,
            key=lambda r: float(meter_text(r.get("层底深度", "0")) or "0"),
        )

    def get_stratum_soil_types(self, borehole_id: str) -> list[str]:
        """获取指定钻孔的岩土名称列表（去重、排序）。"""
        rows = store.rows(self.MODULE)
        types = sorted(
            {r.get("岩土名称", "") for r in rows if r.get("所属钻孔") == borehole_id}
        )
        return [t for t in types if t]
