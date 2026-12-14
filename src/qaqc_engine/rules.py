"""GeoLab — QA/QC 检查规则。

严重度定义：
- ERROR：阻止进入后续流程（数据不通过校验）。
- WARNING：允许继续，但必须记录。
- INFO：提示性信息。

原则：
- 低于检出限的结果保留原值，绝不自动转零（仅标记 INFO）。
- 区间间隔（gap）只记录，不自动补齐。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from data_engine.schemas import (
    AssayRow,
    CollarRow,
    DensityRow,
    LithologyRow,
    StructureRow,
    SurveyRow,
)
from coordinate_engine import crs as crs_mod


@dataclass
class Finding:
    rule_id: str
    severity: str  # ERROR / WARNING / INFO
    table: str
    hole_id: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "table": self.table,
            "hole_id": self.hole_id,
            "message": self.message,
            "context": self.context,
        }


def _hole_depth(collars: dict[str, CollarRow], hole_id: str) -> Optional[float]:
    c = collars.get(hole_id)
    return c.total_depth if c is not None else None


# ---------------------------------------------------------------------------
# 孔口表（Collar）
# ---------------------------------------------------------------------------
def check_duplicate_hole_ids(collars: Sequence[CollarRow]) -> list[Finding]:
    seen: dict[str, int] = {}
    for c in collars:
        seen[c.hole_id] = seen.get(c.hole_id, 0) + 1
    return [
        Finding("DUP-HOLE-001", "ERROR", "collar", hid,
                f"重复的 Hole_ID（出现 {n} 次）", {"count": n})
        for hid, n in seen.items() if n > 1
    ]


def check_collar_coordinates(collars: Sequence[CollarRow]) -> list[Finding]:
    out = []
    for c in collars:
        for ax in ("x", "y", "z"):
            v = getattr(c, ax)
            if v is None or (isinstance(v, float) and v != v):  # None / NaN
                out.append(Finding("CLR-001", "ERROR", "collar", c.hole_id,
                                   f"孔口坐标 {ax.upper()} 缺失"))
    return out


def check_collar_total_depth(
    collars: Sequence[CollarRow],
    parse_errors: Sequence[dict[str, Any]] = (),
    max_depth: float = 3000.0,
) -> list[Finding]:
    """总孔深检查。

    - 解析失败（缺失 / 非数值 / <= 0，模型层拒绝）→ CLR-002 ERROR。
    - 标准行中超出阈值 → CLR-004 WARNING。
    """
    out: list[Finding] = []
    for c in collars:
        if c.total_depth > max_depth:
            out.append(Finding("CLR-004", "WARNING", "collar", c.hole_id,
                               f"总孔深超过阈值 {max_depth} m：{c.total_depth}",
                               {"total_depth": c.total_depth, "max_depth": max_depth}))
    for err in parse_errors:
        if "total_depth" not in str(err.get("error", "")):
            continue
        if str(err.get("value", "")).strip() == "":
            out.append(Finding("CLR-003", "WARNING", "collar",
                               str(err.get("hole_id", "")), "总孔深缺失",
                               {"row": err.get("row", {})}))
        else:
            out.append(Finding("CLR-002", "ERROR", "collar",
                               str(err.get("hole_id", "")),
                               "总孔深异常（非数值或 <= 0）",
                               {"row": err.get("row", {})}))
    return out


def check_crs(collars: Sequence[CollarRow]) -> list[Finding]:
    out = []
    for c in collars:
        if not c.coordinate_crs:
            out.append(Finding("CRS-001", "WARNING", "collar", c.hole_id,
                               "坐标系统（coordinate_crs）缺失"))
        elif not crs_mod.is_supported(c.coordinate_crs):
            out.append(Finding("CRS-002", "ERROR", "collar", c.hole_id,
                               f"不支持的坐标系统：{c.coordinate_crs}",
                               {"crs": c.coordinate_crs}))
    return out


# ---------------------------------------------------------------------------
# 测斜表（Survey）
# ---------------------------------------------------------------------------
def check_survey_md_monotonic(surveys: Sequence[SurveyRow]) -> list[Finding]:
    out = []
    rows = sorted(surveys, key=lambda r: r.md)
    prev: dict[str, SurveyRow] = {}
    for r in rows:
        p = prev.get(r.hole_id)
        if p is not None:
            if r.md == p.md:
                out.append(Finding("SUR-001", "ERROR", "survey", r.hole_id,
                                   f"测斜 MD 重复：{r.md}", {"md": r.md}))
            elif r.md < p.md:
                out.append(Finding("SUR-001", "ERROR", "survey", r.hole_id,
                                   f"测斜 MD 非递增：{p.md} → {r.md}",
                                   {"prev_md": p.md, "md": r.md}))
        prev[r.hole_id] = r
    return out


def check_survey_azimuth(surveys: Sequence[SurveyRow]) -> list[Finding]:
    return [
        Finding("SUR-002", "ERROR", "survey", r.hole_id,
                f"方位角超出允许范围 [0, 360)：{r.azimuth}", {"azimuth": r.azimuth})
        for r in surveys if not (0.0 <= r.azimuth < 360.0)
    ]


def check_survey_inclination(surveys: Sequence[SurveyRow]) -> list[Finding]:
    out = []
    for r in surveys:
        if r.inclination_convention == "down_from_vertical":
            ok = 0.0 <= r.inclination <= 180.0
        elif r.inclination_convention == "from_horizontal":
            ok = -90.0 <= r.inclination <= 90.0
        else:
            out.append(Finding("SUR-003", "ERROR", "survey", r.hole_id,
                               f"未知倾角约定：{r.inclination_convention}"))
            continue
        if not ok:
            out.append(Finding(
                "SUR-003", "ERROR", "survey", r.hole_id,
                f"倾角超出定义范围（{r.inclination_convention}）：{r.inclination}",
                {"inclination": r.inclination, "convention": r.inclination_convention}))
    return out


# ---------------------------------------------------------------------------
# 岩性表（Lithology）
# ---------------------------------------------------------------------------
def check_lithology(
    lith: Sequence[LithologyRow], collars: dict[str, CollarRow]
) -> list[Finding]:
    out: list[Finding] = []
    for r in lith:
        if r.from_depth >= r.to_depth:
            out.append(Finding("LIT-001", "ERROR", "lithology", r.hole_id,
                               f"From（{r.from_depth}）>= To（{r.to_depth}）"))
        depth = _hole_depth(collars, r.hole_id)
        if depth is not None and r.to_depth > depth + 1e-9:
            out.append(Finding("LIT-002", "ERROR", "lithology", r.hole_id,
                               f"岩性区间超出钻孔总深：to={r.to_depth} > {depth}"))

    # 重叠与间隔（按孔分组）
    by_hole: dict[str, list[LithologyRow]] = {}
    for r in lith:
        by_hole.setdefault(r.hole_id, []).append(r)
    for hid, rows in by_hole.items():
        rows.sort(key=lambda r: (r.from_depth, r.to_depth))
        for a, b in zip(rows, rows[1:]):
            if a.from_depth == b.from_depth and a.to_depth == b.to_depth:
                out.append(Finding("LIT-003", "ERROR", "lithology", hid,
                                   f"岩性区间重复：[{a.from_depth}, {a.to_depth}]"))
            elif b.from_depth < a.to_depth - 1e-9:
                out.append(Finding("LIT-003", "ERROR", "lithology", hid,
                                   f"岩性区间重叠：[{a.from_depth},{a.to_depth}] 与 "
                                   f"[{b.from_depth},{b.to_depth}]"))
            elif b.from_depth > a.to_depth + 1e-9:
                out.append(Finding("LIT-004", "WARNING", "lithology", hid,
                                   f"岩性区间存在间隔：[{a.to_depth}, {b.from_depth}] "
                                   "（不自动补齐）",
                                   {"gap_from": a.to_depth, "gap_to": b.from_depth}))
    return out


# ---------------------------------------------------------------------------
# 化验表（Assay）
# ---------------------------------------------------------------------------
def check_assay_intervals(
    assays: Sequence[AssayRow], collars: dict[str, CollarRow]
) -> list[Finding]:
    out: list[Finding] = []
    for r in assays:
        if r.from_depth >= r.to_depth:
            out.append(Finding("ASY-001", "ERROR", "assay", r.hole_id,
                               f"样品区间 From（{r.from_depth}）>= To（{r.to_depth}）",
                               {"sample_id": r.sample_id}))
        depth = _hole_depth(collars, r.hole_id)
        if depth is not None and r.to_depth > depth + 1e-9:
            out.append(Finding("ASY-002", "ERROR", "assay", r.hole_id,
                               f"样品区间超出钻孔总深：to={r.to_depth} > {depth}",
                               {"sample_id": r.sample_id}))

    # 重叠 / 重复（按孔 + analyte 分组比较样品区间）
    by_key: dict[tuple[str, str], list[AssayRow]] = {}
    for r in assays:
        by_key.setdefault((r.hole_id, r.analyte), []).append(r)
    for (hid, analyte), rows in by_key.items():
        rows.sort(key=lambda r: (r.from_depth, r.to_depth, r.sample_id))
        for a, b in zip(rows, rows[1:]):
            if a.from_depth == b.from_depth and a.to_depth == b.to_depth:
                out.append(Finding("ASY-001", "ERROR", "assay", hid,
                                   f"[{analyte}] 样品区间重复：[{a.from_depth},{a.to_depth}]",
                                   {"sample_ids": [a.sample_id, b.sample_id]}))
            elif b.from_depth < a.to_depth - 1e-9:
                out.append(Finding("ASY-001", "ERROR", "assay", hid,
                                   f"[{analyte}] 样品区间重叠："
                                   f"[{a.from_depth},{a.to_depth}] 与 [{b.from_depth},{b.to_depth}]",
                                   {"sample_ids": [a.sample_id, b.sample_id]}))
    return out


def check_sample_id_duplicates(assays: Sequence[AssayRow]) -> list[Finding]:
    """Sample_ID 重复检查：同一样品在同一分析元素下出现多次为重复。

    长表结构中同一样品在不同 analyte 下各一行属正常，不判重。
    """
    seen: dict[tuple[str, str], list[tuple[str, float, float]]] = {}
    for r in assays:
        key = (r.sample_id, r.analyte)
        seen.setdefault(key, []).append((r.hole_id, r.from_depth, r.to_depth))
    out = []
    for (sid, analyte), occ in seen.items():
        if len(occ) > 1:
            out.append(Finding(
                "ASY-003", "ERROR", "assay", occ[0][0],
                f"Sample_ID 在同一分析元素 [{analyte}] 下重复：{sid}（出现 {len(occ)} 次）",
                {"sample_id": sid, "analyte": analyte, "occurrences": occ}))
    return out


def check_assay_values(
    assays: Sequence[AssayRow], parse_errors: Sequence[dict[str, Any]] = ()
) -> list[Finding]:
    out: list[Finding] = []
    for r in assays:
        if r.value is None or (isinstance(r.value, float) and r.value != r.value):
            out.append(Finding("ASY-004", "ERROR", "assay", r.hole_id,
                               f"[{r.analyte}] 化验值缺失或非数值",
                               {"sample_id": r.sample_id}))
    for err in parse_errors:
        out.append(Finding("ASY-004", "ERROR", "assay",
                           str(err.get("hole_id", "")),
                           f"[{err.get('analyte', '?')}] 化验值无法解析：{err.get('value')!r}",
                           {"row": err.get("row", {})}))
    return out


def check_assay_below_detection(assays: Sequence[AssayRow]) -> list[Finding]:
    out = []
    for r in assays:
        if r.below_detection:
            out.append(Finding(
                "ASY-005", "INFO", "assay", r.hole_id,
                f"[{r.analyte}] 低于检出限（原值保留，未转零）："
                f"value={r.value} {r.unit}，检出限={r.detection_limit}",
                {"sample_id": r.sample_id, "value": r.value,
                 "detection_limit": r.detection_limit}))
        elif r.detection_limit is None and r.value is not None:
            out.append(Finding("ASY-006", "INFO", "assay", r.hole_id,
                               f"[{r.analyte}] 未提供检出限",
                               {"sample_id": r.sample_id}))
    return out


def check_assay_unit_consistency(assays: Sequence[AssayRow]) -> list[Finding]:
    by_key: dict[tuple[str, str], set[str]] = {}
    for r in assays:
        by_key.setdefault((r.hole_id, r.analyte), set()).add(r.unit)
    return [
        Finding("ASY-007", "WARNING", "assay", hid,
                f"[{analyte}] 同一分析元素出现多种单位：{sorted(units)}",
                {"units": sorted(units)})
        for (hid, analyte), units in by_key.items() if len(units) > 1
    ]


# ---------------------------------------------------------------------------
# 构造表（Structure）与密度表（Density）
# ---------------------------------------------------------------------------
def check_structure_depth(
    structures: Sequence[StructureRow], collars: dict[str, CollarRow]
) -> list[Finding]:
    out = []
    for r in structures:
        depth = _hole_depth(collars, r.hole_id)
        if depth is not None and r.md > depth + 1e-9:
            out.append(Finding("STR-001", "ERROR", "structure", r.hole_id,
                               f"构造测深超出钻孔总深：md={r.md} > {depth}"))
    return out


def check_density_unit_consistency(
    densities: Sequence[DensityRow],
) -> list[Finding]:
    units = {r.density_unit for r in densities}
    out = []
    for r in densities:
        if r.density_unit not in ("g/cm3", "t/m3"):
            out.append(Finding("DEN-001", "WARNING", "density", r.hole_id,
                               f"未知密度单位：{r.density_unit}"))
    if len(units) > 1:
        out.append(Finding("DEN-002", "WARNING", "density", "",
                           f"密度单位不统一：{sorted(units)}（混用 t/m3 与 g/cm3 时需换算）"))
    return out
