"""深度米值解析：钻探进尺与地层区间共用的米值解析口径。

职责划分（本次重构划定）：
  - 米值解析统一收拢到本模块：原文 -> 米值只有这一种口径；
  - 累计进尺、地层区间、深度确认等业务各自的取舍规则仍留在领域服务；
  - 本模块不缓存任何解析结果，每次调用都按传入原文现场解析，
    保证两次查询各自按实际读到的原记录得到结果。
"""
from __future__ import annotations


def meter_text(raw: object) -> str:
    """按原口径把原始值转成去单位文本：str(raw) 去掉 "m" 并去首尾空白。

    例如 "5.2m" -> "5.2"、"6 m" -> "6"；无法解读的文本原样保留，
    是否容错由调用方决定。
    """
    return str(raw).replace("m", "").strip()


def parse_meter_value(raw: object) -> float:
    """严格解析米值；无法解读时抛出 ValueError（与原口径一致）。"""
    return float(meter_text(raw))


def parse_meter_value_or_none(raw: object) -> float | None:
    """宽松解析米值；无法解读时返回 None，取舍交给调用方。"""
    try:
        return parse_meter_value(raw)
    except (ValueError, TypeError):
        return None
