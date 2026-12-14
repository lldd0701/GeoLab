"""GeoLab — 化验单位标准化与换算。

规则：
- 质量浓度：1% = 10000 ppm，1 ppm = 1 g/t。
- 元素默认目标单位：Mo %、Cu %、Re ppm、Au g/t、Ag g/t。
- 单位未知或不支持时抛出 UnitError，阻止自动组合（禁止猜测）。
- 原始单位、换算系数、最终单位全部保留在输出记录中。
"""

from __future__ import annotations

from dataclasses import dataclass

# 换算系数：相对 %（质量分数）
UNIT_FACTORS_TO_PERCENT = {
    "%": 1.0,
    "ppm": 1e-4,
    "g/t": 1e-4,   # 质量浓度下 1 ppm = 1 g/t
    "ppb": 1e-7,
    "ppt": 1e-10,
}

DEFAULT_TARGET_UNITS = {
    "Mo": "%",
    "Cu": "%",
    "Re": "ppm",
    "Au": "g/t",
    "Ag": "g/t",
}


class UnitError(ValueError):
    """单位缺失/未知/不支持。"""


@dataclass
class UnitConversionRecord:
    original_value: float
    original_unit: str
    converted_value: float
    target_unit: str
    factor: float


def normalize_unit(label: str) -> str:
    s = str(label).strip().lower()
    aliases = {
        "pct": "%", "percent": "%", "%": "%",
        "ppm": "ppm", "mg/kg": "ppm",
        "g/t": "g/t", "gt": "g/t", "gpt": "g/t", "gram/t": "g/t",
        "ppb": "ppb", "ppt": "ppt",
    }
    if s not in aliases:
        raise UnitError(f"未知或不支持的单位：{label!r}")
    return aliases[s]


def convert(value: float, from_unit: str, target_unit: str,
            analyte: str = "") -> UnitConversionRecord:
    """数值换算并保留完整换算记录。"""
    fu = normalize_unit(from_unit)
    tu = normalize_unit(target_unit)
    f_from = UNIT_FACTORS_TO_PERCENT[fu]
    f_to = UNIT_FACTORS_TO_PERCENT[tu]
    factor = f_from / f_to
    return UnitConversionRecord(
        original_value=float(value),
        original_unit=fu,
        converted_value=float(value) * factor,
        target_unit=tu,
        factor=factor,
    )


def default_target_unit(analyte: str) -> str:
    a = str(analyte).strip()
    if a in DEFAULT_TARGET_UNITS:
        return DEFAULT_TARGET_UNITS[a]
    raise UnitError(f"元素 {a!r} 无默认目标单位，必须显式指定 target_unit")
