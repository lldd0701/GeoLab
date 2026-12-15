"""GeoLab — 文件类型自动识别与字段映射（Phase 4.2）。

按表头 + 文件名识别六类钻孔数据文件（collar/survey/lithology/assay/
structure/density），并把原始列名映射到标准字段（snake_case）。

规则：
- 列名归一化（strip、lower、去空格下划线连字符）后与同义词表匹配；
- 必填字段必须全部命中才算“强识别”；文件名关键字提供加分；
- 未识别的文件如实记录（file_type=""），不猜测。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from .schemas import FILE_TYPES

# 标准字段 → 常见原始列名（小写归一化后的同义词集合）
FIELD_SYNONYMS: dict[str, set[str]] = {
    "hole_id": {
        "hole_id", "holeid", "hole", "dh_id", "dhid", "drillhole_id",
        "drillhole", "borehole_id", "borehole", "hole_no", "holeno",
        "hole_number", "dhi d", "well_id", "wellname", "bhid", "dh_name",
    },
    "x": {
        "x", "east", "easting", "x_east", "easting_m", "utme",
        "collar_east", "east_m", "easting_x", "eastings", "xcollar",
        "collar_x", "east_collar",
    },
    "y": {
        "y", "north", "northing", "y_north", "northing_m", "utmn",
        "collar_north", "north_m", "northing_y", "northings", "ycollar",
        "collar_y", "north_collar",
    },
    "z": {
        "z", "elev", "elevation", "rl", "collar_elevation", "z_elev",
        "collar_rl", "elevation_m", "elev_m", "collar_z", "zcollar",
        "collar_elev",
    },
    "total_depth": {
        "total_depth", "totaldepth", "depth", "td", "eoh", "final_depth",
        "finaldepth", "end_depth", "enddepth", "hole_depth", "target_depth",
    },
    "md": {
        "md", "depth_m", "measured_depth", "downhole_depth", "md_m",
        "depth_down_hole", "dhm", "at", "depth_at",
    },
    "azimuth": {"azimuth", "azi", "azm", "bearing", "azimuth_deg", "az"},
    "inclination": {
        "inclination", "incl", "dip_md", "inclination_deg", "inc_deg",
        "dip_angle", "dip",
    },
    "from_depth": {
        "from_depth", "from", "from_m", "depth_from", "top_depth",
        "start_depth", "fromdepth", "depth_top", "interval_from",
    },
    "to_depth": {
        "to_depth", "to", "to_m", "depth_to", "bottom_depth", "end_depth",
        "todepth", "depth_bottom", "interval_to",
    },
    "lithology_code": {
        "lithology_code", "lith_code", "lith", "lithology", "rock_code",
        "lithcode", "unit_code", "unit", "rock_type", "lithology_id",
    },
    "lithology_description": {
        "lithology_description", "lith_desc", "description", "desc",
        "rock_description", "lithology_desc", "alt", "alteration",
        "alteration_code", "alt_code",
    },
    "sample_id": {
        "sample_id", "sample", "sample_no", "sampleid", "sample_number",
        "samp_id", "sample_code", "sampleno",
    },
    "analyte": {
        "analyte", "element", "analyte_name", "element_name",
        "assay_element", "analytical_element", "element_code", "elem",
    },
    "value": {
        "value", "grade", "result", "assay", "assay_value",
        "concentration", "grade_value", "result_value", "measured_value",
    },
    "unit": {"unit", "units", "grade_unit", "unit_of_measure", "uom",
             "unitofmeasure"},
    "detection_limit": {
        "detection_limit", "dl", "lod", "detection_limit_value",
        "det_limit", "detectionlimit",
    },
    "laboratory": {"laboratory", "lab", "lab_name", "laboratory_name"},
    "batch_id": {"batch_id", "batch", "batch_no", "submission_batch",
                 "lab_batch", "batchno"},
    "structure_type": {
        "structure_type", "struct_type", "structure", "type", "feature_type",
        "structure_code",
    },
    "dip": {"dip", "dip_deg", "dip_angle_struct", "true_dip"},
    "dip_direction": {
        "dip_direction", "dip_dir", "dip_azimuth", "azimuth_of_dip",
        "dip_azimuth_deg", "dipdirection",
    },
    "density": {
        "density", "density_value", "sg", "bulk_density", "dens",
        "dry_density", "density_gcm3",
    },
    "density_unit": {"density_unit", "density_units", "unit_density",
                     "density_uom"},
    "measurement_method": {
        "measurement_method", "method", "density_method", "meas_method",
        "measurement",
    },
    "coordinate_crs": {"coordinate_crs", "crs", "epsg", "coord_system"},
    "elevation_datum": {"elevation_datum", "datum", "elev_datum"},
    "inclination_convention": {
        "inclination_convention", "inc_convention", "incl_convention",
    },
    "azimuth_reference": {
        "azimuth_reference", "azimuth_ref", "azi_reference", "azm_reference",
    },
}

REQUIRED_FIELDS: dict[str, list[str]] = {
    "collar": ["hole_id", "x", "y", "z", "total_depth"],
    "survey": ["hole_id", "md", "azimuth", "inclination"],
    "lithology": ["hole_id", "from_depth", "to_depth", "lithology_code"],
    "assay": ["hole_id", "sample_id", "from_depth", "to_depth", "analyte",
              "value", "unit"],
    "structure": ["hole_id", "md", "structure_type", "dip", "dip_direction"],
    "density": ["hole_id", "sample_id", "from_depth", "to_depth", "density"],
}

FILE_NAME_HINTS: dict[str, list[str]] = {
    "collar": ["collar", "collar_table", "holes", "hole_location", "孔口"],
    "survey": ["survey", "downhole_survey", "deviation", "测斜"],
    "lithology": ["lithology", "lith", "geology_log", "岩性"],
    "assay": ["assay", "sample", "grades", "analysis", "化验"],
    "structure": ["structure", "structural", "构造"],
    "density": ["density", "sg_", "密度"],
}


def _norm(name: str) -> str:
    """列名归一化：小写、去空白、去下划线/连字符/句点。"""
    return re.sub(r"[\s_.\-/\\]+", "", str(name)).lower()


def _synonym_index() -> dict[str, set[str]]:
    return {field: {_norm(s) for s in syns}
            for field, syns in FIELD_SYNONYMS.items()}


def map_columns(header: list[str], file_type: str
                ) -> tuple[dict[str, str], dict[str, str]]:
    """把原始列名映射为标准字段名。

    返回 (colmap: 标准字段 → 原始列名, matched: 标准字段 → 归一化同义词)。
    两轮匹配：先精确标准名（如 "unit" 只属于 unit，不落入 lithology_code
    的同义词 "unit"），再按同义词表顺序匹配剩余列。
    """
    index = _synonym_index()
    exact_names = {_norm(f): f for f in FIELD_SYNONYMS}
    colmap: dict[str, str] = {}
    matched: dict[str, str] = {}
    used: set[str] = set()
    # 第一轮：精确标准名。
    # 例外：survey 表中的 "dip" 是自水平面起算的倾角（Orebit 等惯例），
    # 应映射到 inclination 而非 structure.dip；structure.dip 的精确名
    # 仅在非 survey 文件中生效。
    for h in header:
        n = _norm(h)
        field = exact_names.get(n)
        if field == "dip" and file_type == "survey":
            field = None
        if field and field not in colmap:
            colmap[field] = h
            matched[field] = n
            used.add(h)
    # 第二轮：同义词
    for h in header:
        if h in used:
            continue
        n = _norm(h)
        for field in FIELD_SYNONYMS:  # 固定字段顺序，避免 dict 顺序依赖
            if field in colmap:
                continue
            if n in index[field]:
                colmap[field] = h
                matched[field] = n
                used.add(h)
                break
    return colmap, matched


def detect_file_type(header: list[str], filename: str = ""
                     ) -> tuple[str, dict[str, str], dict[str, str]]:
    """识别文件类型。

    返回 (file_type, colmap, missing_required)。
    - 必填字段全部映射成功 → 强识别；
    - 否则返回得分最高的类型并列出缺失必填字段（可能为空字符串）。
    """
    name_key = Path(filename).stem.lower()
    scores: dict[str, int] = {}
    maps: dict[str, dict[str, str]] = {}
    missing: dict[str, list[str]] = {}
    for ftype in FILE_TYPES:
        colmap, _m = map_columns(header, ftype)
        maps[ftype] = colmap
        req = REQUIRED_FIELDS[ftype]
        hit = [f for f in req if f in colmap]
        miss = [f for f in req if f not in colmap]
        scores[ftype] = len(hit) * 2
        for hint in FILE_NAME_HINTS[ftype]:
            if hint in name_key:
                scores[ftype] += 3
        missing[ftype] = miss
    best = max(scores, key=lambda k: scores[k]) if scores else ""
    if not best or scores[best] == 0:
        return "", {}, []
    if best and scores[best] >= len(REQUIRED_FIELDS[best]) * 2:
        return best, maps[best], []
    return best, maps.get(best, {}), missing.get(best, [])


def detect(path: str) -> tuple[str, dict[str, str], list[str]]:
    """识别一个 CSV 文件。返回 (file_type, colmap, header)。"""
    import csv
    p = Path(path)
    with open(p, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            return "", {}, []
    ftype, colmap, _missing = detect_file_type(header, p.name)
    return ftype, colmap, header
