"""钻探日志领域服务：跨模块约束 — 日志绑定钻孔回次，填写前钻孔需已钻进。

米值解析统一收拢在 app.services.depth_parsing，本服务只保留累计进尺的取舍规则。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.depth_parsing import parse_meter_value_or_none
from app.store import store


class DrillingLogService(BaseModuleService):
    MODULE = "drilling_log"
    ENTITY = "钻探记录"
    OPERATION_TERM = "提交日志"
    ACTION_HOLD = None
    LIST_FIELDS = ["钻孔编号", "钻进回次", "进尺深度", "岩芯采取率", "钻进异常", "记录人", "记录时间", "备注说明"]
    REQUIRED_FIELDS = ["钻孔编号", "钻进回次", "进尺深度"]
    STATUS_ORDER = ["待填写", "已填写", "已审阅", "需补充"]
    ACTION_RULES = {"提交日志": "已填写", "审阅通过": "已审阅", "退回补充": "需补充"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """提交日志前钻孔须已开钻；审阅通过前须检查钻进异常。"""
        if action == "提交日志":
            bh_id = entry.get("钻孔编号", "")
            bh_rows = store.rows("borehole_record")
            bh = next((r for r in bh_rows if r.get("钻孔编号") == bh_id), None)
            if not bh:
                return f"cross_constraint_drilling_log_{bh_id}_borehole_not_found"
            if bh.get("status") == "待开孔":
                return f"cross_constraint_drilling_log_{bh_id}_borehole_not_started"
        if action == "审阅通过":
            # 如果有钻进异常记录，先确认地层是否标记
            if str(entry.get("钻进异常", "")).strip():
                anomaly = str(entry.get("钻进异常", ""))
                if "异常" in anomaly or "孔壁坍塌" in anomaly or "埋钻" in anomaly:
                    return f"cross_constraint_drilling_log_anomaly_detected"
        return None

    def get_drilling_progress(self, borehole_id: str) -> dict[str, Any]:
        """获取单孔钻进进度。

        累计进尺按原记录逐回次现场解析，无法解读的回次仍略过；
        不缓存解析结果，两次查询各自按实际读到的原记录得到结果。
        """
        rows = store.rows(self.MODULE)
        bh_logs = [r for r in rows if r.get("钻孔编号") == borehole_id]
        total_rounds = len(bh_logs)
        completed = sum(1 for r in bh_logs if r.get("status") == "已审阅")
        total_depth = 0.0
        for r in bh_logs:
            depth = parse_meter_value_or_none(r.get("进尺深度", "0"))
            if depth is None:
                # 无法解读的回次仍略过，不计入累计进尺
                continue
            total_depth += depth
        return {
            "borehole_id": borehole_id,
            "rounds": total_rounds,
            "completed_rounds": completed,
            "total_drilled_depth_m": round(total_depth, 2),
            "progress_pct": round(completed / total_rounds * 100, 1) if total_rounds else 0,
        }