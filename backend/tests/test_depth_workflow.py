"""深度确认台账与米值解析重构的验收脚本。

覆盖：
  - 共用米值解析口径（"6 m"、空值、无法解析文本）
  - 累计进尺 / 地层区间两个原入口行为不变、不缓存解析值
  - 深度确认签发、数值更正核准、分层复核回执与重投幂等
  - 剖面接件、审核凭据校验、串孔撤回、重新办理后继续

运行：cd backend && .venv/bin/python tests/test_depth_workflow.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["WORKBENCH_DB"] = str(Path(tempfile.mkdtemp(prefix="depth_test_")) / "test.sqlite3")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.depth_ledger import depth_ledger  # noqa: E402
from app.services.depth_parsing import (  # noqa: E402
    meter_text,
    parse_meter_value,
    parse_meter_value_or_none,
)
from app.services.drilling_log import DrillingLogService  # noqa: E402
from app.services.profile_section import ProfileSectionService  # noqa: E402
from app.services.stratum_layer import StratumLayerService  # noqa: E402
from app.store import store  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    if cond:
        print(f"  PASS {name}")
    else:
        FAILED.append(name)
        print(f"  FAIL {name} :: {detail}")


def reset_module(module: str, rows: list[dict]) -> None:
    with store.edit(module):
        current = store.rows(module)
        current.clear()
        current.extend(rows)


def log_row(i, bh, rnd, depth, status="已填写"):
    return {
        "id": i, "status": status, "pending": True, "abnormal": False,
        "钻孔编号": bh, "钻进回次": rnd, "进尺深度": depth,
        "岩芯采取率": "", "钻进异常": "", "记录人": "测试", "记录时间": "2026-12-01", "备注说明": "",
    }


def stratum_row(i, bh, seq, depth):
    return {
        "id": i, "status": "已划分", "pending": True, "abnormal": False,
        "所属钻孔": bh, "层序编号": seq, "层底深度": depth,
        "岩土名称": "粉质粘土", "颜色描述": "", "包含物": "", "记录人": "测试", "备注说明": "",
    }


def profile_row(i, code):
    return {
        "id": i, "status": "已提交", "pending": True, "abnormal": False,
        "剖面编号": code, "所属项目": "测试项目", "剖面起点": "K0", "剖面终点": "K1",
        "水平比例尺": "1:200", "垂直比例尺": "1:100", "编绘人": "测试", "备注说明": "",
    }


drilling = DrillingLogService()
stratum = StratumLayerService()
profile = ProfileSectionService()

# ---------------------------------------------------------------- 数据准备
reset_module("drilling_log", [
    log_row(1, "BH-T1", "1", "5.2m", "已审阅"),
    log_row(2, "BH-T1", "2", "6 m", "已审阅"),
    log_row(3, "BH-T1", "3", "无法解读"),
    log_row(4, "BH-T1", "4", ""),
])
reset_module("stratum_layer", [
    stratum_row(1, "BH-T1", "S1", "5.2m"),
    stratum_row(2, "BH-T1", "S2", "6 m"),
    stratum_row(3, "BH-T1", "S3", ""),
    stratum_row(4, "BH-T2", "S4", ""),
    stratum_row(5, "BH-T3", "S5", "abc"),
])
reset_module("profile_section", [
    profile_row(1, "PROF-A"),
    profile_row(2, "PROF-B"),
    profile_row(3, "PROF-C"),
])
reset_module("depth_confirmation", [])
reset_module("depth_correction", [])

print("== 1. 共用米值解析口径 ==")
check("边界内的 6 m 解析为 6.0", parse_meter_value("6 m") == 6.0)
check("5.2m 解析为 5.2", parse_meter_value("5.2m") == 5.2)
check("空值宽松解析为 None", parse_meter_value_or_none("") is None)
check("无法解析文本宽松解析为 None", parse_meter_value_or_none("abc") is None)
check("None 按原文本口径处理", meter_text(None) == "None")
try:
    parse_meter_value("abc")
    check("严格解析对无法解读文本抛错", False)
except ValueError:
    check("严格解析对无法解读文本抛错", True)

print("== 2. 两个原入口行为不变 ==")
prog = drilling.get_drilling_progress("BH-T1")
check("累计进尺略过无法解读与空回次", prog["total_drilled_depth_m"] == 11.2, prog)
check("回次计数不变", prog["rounds"] == 4, prog)
rng = stratum.get_stratum_by_depth_range("BH-T1", 5.0, 6.0)
check("地层区间含边界内的 5.2m 与 6 m", [r["层序编号"] for r in rng] == ["S1", "S2"], rng)
check("空值层界按 0 参与筛选", [r["层序编号"] for r in stratum.get_stratum_by_depth_range("BH-T2", 0, 0)] == ["S4"])
check("无法解析层界按 0 筛选、范围外剔除", stratum.get_stratum_by_depth_range("BH-T3", 1.0, 10.0) == [])
try:
    stratum.get_stratum_by_depth_range("BH-T3", 0.0, 0.0)
    check("分层即时查询保留原有错误行为（排序抛错）", False)
except ValueError:
    check("分层即时查询保留原有错误行为（排序抛错）", True)

print("== 3. 解析不缓存：第二次查询按新读到的原记录 ==")
with store.edit("drilling_log"):
    store.find("drilling_log", 2)["进尺深度"] = "7m"
check("进尺第二次查询不沿用第一次解析值", drilling.get_drilling_progress("BH-T1")["total_drilled_depth_m"] == 12.2)
with store.edit("drilling_log"):
    store.find("drilling_log", 2)["进尺深度"] = "6 m"
check("进尺恢复原记录", drilling.get_drilling_progress("BH-T1")["total_drilled_depth_m"] == 11.2)
with store.edit("stratum_layer"):
    store.find("stratum_layer", 2)["层底深度"] = "9m"
check("地层第二次查询不沿用第一次解析值",
      [r["层序编号"] for r in stratum.get_stratum_by_depth_range("BH-T1", 5.0, 6.0)] == ["S1"])
with store.edit("stratum_layer"):
    store.find("stratum_layer", 2)["层底深度"] = "6 m"

print("== 4. 签发深度确认 C1、数值更正核准 ==")
c1, msg = depth_ledger.issue_confirmation("BH-T1")
check("签发深度确认 C1", c1 is not None and c1["status"] == "有效", msg)
check("C1 快照首回次为 5.2m", c1["rounds"][0]["进尺深度"] == "5.2m", c1["rounds"][0])
bad, msg = depth_ledger.request_correction(1, "abc")
check("无法解读的更正值被拒绝", bad is None and "invalid_meter_value" in msg, msg)
r1, msg = depth_ledger.request_correction(1, "5.5m", "另一班复核更正")
check("登记更正 R1（待核准）", r1 is not None and r1["status"] == "待核准", msg)
detail = depth_ledger.footage_detail(1)
check("核准前现行值仍为 5.2m", detail["现行进尺深度"] == "5.2m", detail)
r1a, msg = depth_ledger.approve_correction(r1["id"])
check("核准更正 R1", r1a is not None and r1a["status"] == "已核准", msg)
detail = depth_ledger.footage_detail(1)
check("进尺详情可查原记录原文", detail["原记录"]["进尺深度"] == "5.2m", detail["原记录"])
check("进尺详情可查核准更正", len(detail["核准更正"]) == 1 and detail["核准更正"][0]["更正后进尺深度"] == "5.5m")
check("核准后现行值为 5.5m", detail["现行进尺深度"] == "5.5m")
check("原进尺接口仍按原记录得 11.2", drilling.get_drilling_progress("BH-T1")["total_drilled_depth_m"] == 11.2)
check("已出具的 C1 不因更正撤销", depth_ledger.get_confirmation(c1["id"])["status"] == "有效")

print("== 5. 分层复核保存实际确认回执，重投幂等 ==")
e, msg = stratum.run_action(1, "提交复核")
check("提交复核成功", e is not None and e["status"] == "已复核", msg)
receipt = e.get("复核回执")
check("回执关联 C1", receipt and receipt["confirmation_id"] == c1["id"], receipt)
check("回执保存当时实际接收的原文 5.2m", receipt["rounds"][0]["进尺深度"] == "5.2m", receipt["rounds"][0])
e2, msg = stratum.run_action(1, "提交复核")
check("重投仍返回当时接收的 5.2m（不按 5.5 重算）",
      e2 is not None and e2["复核回执"]["rounds"][0]["进尺深度"] == "5.2m", msg)
check("重投回执仍为 C1", e2["复核回执"]["confirmation_id"] == c1["id"])
rr = stratum.get_review_receipt(1)
check("重开分层复核可确定原接收已提交", rr["received"] is True, rr)
check("重开分层复核可查凭据状态", rr["confirmation_status"] == "有效", rr)

print("== 6. 更正不撤销旧确认：已接件剖面可按旧据审核 ==")
ea, msg = profile.receive_confirmation(1, c1["id"])
check("剖面 A 接件 C1", ea is not None and ea["采用凭据"]["confirmation_id"] == c1["id"], msg)
eb, msg = profile.receive_confirmation(2, c1["id"])
check("剖面 B 接件 C1（暂不批准）", eb is not None, msg)
ea, msg = profile.run_action(1, "审核通过")
check("剖面 A 按已接件的 5.2m 审核通过", ea is not None and ea["status"] == "已审核", msg)
check("剖面 A 审核依据关联 C1 且为 5.2m",
      ea["审核依据"]["confirmation_id"] == c1["id"] and ea["审核依据"]["rounds"][0]["进尺深度"] == "5.2m")

print("== 7. 串孔撤回：待审拒绝、迟到接件拒绝、已批准不重放 ==")
w0, msg = depth_ledger.withdraw_confirmation(c1["id"], "")
check("撤回必须说明原因", w0 is None and msg == "withdraw_missing_reason", msg)
w1, msg = depth_ledger.withdraw_confirmation(c1["id"], "主管查实第1回次串孔")
check("撤回 C1 生效", w1 is not None and w1["status"] == "已撤回", msg)
rr = stratum.get_review_receipt(1)
check("撤回先在分层台账可见", rr["confirmation_status"] == "已撤回" and "串孔" in rr["撤回原因"], rr)
check("撤回后原回执原文仍可查", rr["received"] and rr["receipt"]["rounds"][0]["进尺深度"] == "5.2m")
eb, msg = profile.run_action(2, "审核通过")
check("待审剖面按撤回后的实际资格拒绝", eb is None and "withdrawn" in msg and "串孔" in msg, msg)
check("被拒剖面状态未变", profile.get_entry(2)["status"] == "已提交")
eb, msg = profile.receive_confirmation(2, c1["id"])
check("迟到的接件确认不能采用已撤回凭据", eb is None and "withdrawn" in msg, msg)
basis_a = profile.get_approval_basis(1)
check("已批准剖面回查当时深度 5.2m",
      basis_a["审核依据"]["rounds"][0]["进尺深度"] == "5.2m" and basis_a["status"] == "已审核", basis_a)
ea, msg = profile.run_action(1, "审核通过")
check("既有审批不被重放", ea is not None and ea["审核依据"]["confirmation_id"] == c1["id"]
      and ea["审核依据"]["rounds"][0]["进尺深度"] == "5.2m", msg)
eb, msg = profile.receive_confirmation(1, c1["id"])
check("已批准剖面不再接件", eb is None, msg)

print("== 8. 未接收过的办理：材料已撤回须重新核验 ==")
es, msg = stratum.run_action(2, "提交复核")
check("未接收过且材料已撤回：拒绝并提示", es is None and "withdrawn" in msg, msg)
check("被拒分层状态未变", stratum.get_entry(2)["status"] == "已划分")

print("== 9. 重新办理深度确认后继续 ==")
c2, msg = depth_ledger.issue_confirmation("BH-T1")
check("重新签发 C2", c2 is not None and c2["id"] != c1["id"], msg)
check("C2 按现行值取 5.5m", c2["rounds"][0]["进尺深度"] == "5.5m", c2["rounds"][0])
check("C2 保留原记录原文 5.2m 与更正溯源",
      c2["rounds"][0]["原始文本"] == "5.2m" and c2["rounds"][0]["采用更正id"] == r1["id"], c2["rounds"][0])
eb, msg = profile.receive_confirmation(2, c2["id"])
check("剖面 B 换成核准的新凭据", eb is not None and eb["采用凭据"]["confirmation_id"] == c2["id"], msg)
eb, msg = profile.run_action(2, "审核通过")
check("剖面 B 按新凭据 5.5m 审核通过",
      eb is not None and eb["审核依据"]["rounds"][0]["进尺深度"] == "5.5m", msg)
ec, msg = profile.run_action(3, "审核通过")
check("新开的剖面从现行值取依据（C2）",
      ec is not None and ec["审核依据"]["confirmation_id"] == c2["id"], msg)
es, msg = stratum.run_action(2, "提交复核")
check("重新核验后分层复核继续（回执 C2 / 5.5m）",
      es is not None and es["复核回执"]["confirmation_id"] == c2["id"]
      and es["复核回执"]["rounds"][0]["进尺深度"] == "5.5m", msg)
e1, msg = stratum.run_action(1, "提交复核")
check("原分层重投仍返回 5.2m", e1 is not None and e1["复核回执"]["rounds"][0]["进尺深度"] == "5.2m", msg)

print("== 10. 台账不外溢、原文可回查 ==")
names = [m["name"] for m in store.overview()["modules"]]
check("业务模块概览不含台账模块", "depth_confirmation" not in names and "depth_correction" not in names, names)
check("旧记录原始文本仍能回查", store.find("drilling_log", 1)["进尺深度"] == "5.2m")
check("模块数保持 18", len(store.module_names()) == 18)

print()
if FAILED:
    print(f"FAILED: {len(FAILED)} 项 -> {FAILED}")
    sys.exit(1)
print("ALL CHECKS PASSED")
