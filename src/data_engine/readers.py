"""GeoLab — 原始数据读取与标准化。

- 原始列值原样保存在每行 `raw` 字典中（原始字段与标准化字段分离）。
- 化验值支持 "<x"（低于检出限）与 ">x"（超出上限）限定前缀：
  数值解析为 x，below_detection 标记置真；绝不自动转零。
- 缺失值保持缺失（由 QA/QC 报告），不自行推测。
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Callable, Optional

from .schemas import (
    AssayRow,
    CollarRow,
    DensityRow,
    LithologyRow,
    StructureRow,
    SurveyRow,
)

_NUM_RE = re.compile(r"^\s*(<|>)?\s*([+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?)\s*$")


def parse_qualified_number(text: Any) -> tuple[Optional[float], bool, bool]:
    """解析带限定前缀的数值。

    返回 (数值, 低于检出限标记, 是否为 "<"/">" 限定值)。
    非数值输入返回 (None, False, False)。
    """
    if text is None:
        return None, False, False
    if isinstance(text, (int, float)):
        return float(text), False, False
    m = _NUM_RE.match(str(text).strip())
    if not m:
        return None, False, False
    qual = m.group(1)
    value = float(m.group(2))
    return value, qual == "<", qual is not None


def _read_rows(
    path: str | Path,
    builder: Callable[[dict[str, Any]], Any],
) -> tuple[list[Any], list[dict[str, Any]]]:
    """通用 CSV 读取：逐行保留原始列（raw）并构建标准行。

    返回 (标准行列表, 解析失败记录列表)。解析失败的行不进入标准表，
    由 QA/QC（ASY-004 等规则）记录，缺失值不自行推测。
    """
    path = Path(path)
    rows: list[Any] = []
    errors: list[dict[str, Any]] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for rec in csv.DictReader(f):
            raw = {k: ("" if v is None else v) for k, v in rec.items()}
            try:
                rows.append(builder(raw))
            except Exception as e:  # noqa: BLE001 —— 单行失败不中断整表
                errors.append({
                    "path": str(path),
                    "row": raw,
                    "error": f"{type(e).__name__}: {e}",
                    "hole_id": raw.get("hole_id", ""),
                    "analyte": raw.get("analyte", ""),
                    "value": raw.get("value", ""),
                })
    return rows, errors


def _num(raw: dict[str, Any], key: str) -> Optional[float]:
    v = raw.get(key)
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def read_collar_csv(
    path: str | Path,
    crs: str = "",
    datum: str = "",
    colmap: Optional[dict[str, str]] = None,
) -> tuple[list[CollarRow], list[dict[str, Any]]]:
    """读取孔口表。colmap 将标准字段映射到原始列名。"""
    m = colmap or {}
    def get(raw, key): return raw.get(m.get(key, key))

    def build(raw):
        return CollarRow(
            hole_id=get(raw, "hole_id"),
            x=_num(raw, m.get("x", "x")),
            y=_num(raw, m.get("y", "y")),
            z=_num(raw, m.get("z", "z")),
            total_depth=_num(raw, m.get("total_depth", "total_depth")),
            coordinate_crs=str(get(raw, "coordinate_crs") or "").strip() or crs,
            elevation_datum=str(get(raw, "elevation_datum") or "").strip() or datum,
            raw=raw,
        )

    return _read_rows(path, build)


def read_survey_csv(
    path: str | Path,
    convention: str = "down_from_vertical",
    azimuth_reference: str = "true_north",
    colmap: Optional[dict[str, str]] = None,
) -> tuple[list[SurveyRow], list[dict[str, Any]]]:
    """读取测斜表。"""
    m = colmap or {}
    def get(raw, key): return raw.get(m.get(key, key))

    def build(raw):
        return SurveyRow(
            hole_id=get(raw, "hole_id"),
            md=_num(raw, m.get("md", "md")),
            azimuth=_num(raw, m.get("azimuth", "azimuth")),
            inclination=_num(raw, m.get("inclination", "inclination")),
            inclination_convention=(
                str(get(raw, "inclination_convention") or "").strip() or convention
            ),
            azimuth_reference=(
                str(get(raw, "azimuth_reference") or "").strip() or azimuth_reference
            ),
            raw=raw,
        )

    return _read_rows(path, build)


def read_lithology_csv(
    path: str | Path, colmap: Optional[dict[str, str]] = None
) -> tuple[list[LithologyRow], list[dict[str, Any]]]:
    """读取岩性表。"""
    m = colmap or {}
    def get(raw, key): return raw.get(m.get(key, key))

    def build(raw):
        return LithologyRow(
            hole_id=get(raw, "hole_id"),
            from_depth=_num(raw, m.get("from_depth", "from_depth")),
            to_depth=_num(raw, m.get("to_depth", "to_depth")),
            lithology_code=get(raw, "lithology_code"),
            lithology_description=str(get(raw, "lithology_description") or "").strip(),
            raw=raw,
        )

    return _read_rows(path, build)


def read_assay_csv(
    path: str | Path, colmap: Optional[dict[str, str]] = None
) -> tuple[list[AssayRow], list[dict[str, Any]]]:
    """读取化验表（长表）。支持 "<x" / ">x" 前缀。"""
    m = colmap or {}
    def get(raw, key): return raw.get(m.get(key, key))

    def build(raw):
        value, below, _qual = parse_qualified_number(get(raw, "value"))
        dl_raw = get(raw, "detection_limit")
        dl = _num(raw, m.get("detection_limit", "detection_limit"))
        if value is not None and dl is not None and not below:
            below = value < dl
        return AssayRow(
            hole_id=get(raw, "hole_id"),
            sample_id=get(raw, "sample_id"),
            from_depth=_num(raw, m.get("from_depth", "from_depth")),
            to_depth=_num(raw, m.get("to_depth", "to_depth")),
            analyte=get(raw, "analyte"),
            value=value,
            unit=str(get(raw, "unit") or "").strip(),
            detection_limit=dl,
            below_detection=below,
            laboratory=str(get(raw, "laboratory") or "").strip(),
            batch_id=str(get(raw, "batch_id") or "").strip(),
            raw=raw,
        )

    return _read_rows(path, build)


def read_structure_csv(
    path: str | Path, colmap: Optional[dict[str, str]] = None
) -> tuple[list[StructureRow], list[dict[str, Any]]]:
    """读取构造表。"""
    m = colmap or {}
    def get(raw, key): return raw.get(m.get(key, key))

    def build(raw):
        return StructureRow(
            hole_id=get(raw, "hole_id"),
            md=_num(raw, m.get("md", "md")),
            structure_type=get(raw, "structure_type"),
            dip=_num(raw, m.get("dip", "dip")),
            dip_direction=_num(raw, m.get("dip_direction", "dip_direction")),
            measurement_method=str(get(raw, "measurement_method") or "").strip(),
            raw=raw,
        )

    return _read_rows(path, build)


def read_density_csv(
    path: str | Path, colmap: Optional[dict[str, str]] = None
) -> tuple[list[DensityRow], list[dict[str, Any]]]:
    """读取密度表。"""
    m = colmap or {}
    def get(raw, key): return raw.get(m.get(key, key))

    def build(raw):
        return DensityRow(
            hole_id=get(raw, "hole_id"),
            sample_id=get(raw, "sample_id"),
            from_depth=_num(raw, m.get("from_depth", "from_depth")),
            to_depth=_num(raw, m.get("to_depth", "to_depth")),
            density=_num(raw, m.get("density", "density")),
            density_unit=str(get(raw, "density_unit") or "g/cm3").strip(),
            measurement_method=str(get(raw, "measurement_method") or "").strip(),
            raw=raw,
        )

    return _read_rows(path, build)

