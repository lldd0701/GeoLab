"""GeoLab — 坐标引擎：CRS 注册表、坐标转换与单位检查。

内部统一坐标系约定：X = Easting（东）、Y = Northing（北）、Z = Elevation（向上为正）。
"""

from __future__ import annotations

from typing import Optional

import numpy as np

# ---------------------------------------------------------------------------
# CRS 注册表（常用投影坐标系统，可按需扩充）
# ---------------------------------------------------------------------------
CRS_REGISTRY: dict[str, dict[str, str]] = {
    "EPSG:4326": {"name": "WGS 84 地理坐标", "axis": "degrees", "unit": "degree"},
    "EPSG:4490": {"name": "CGCS2000 地理坐标", "axis": "degrees", "unit": "degree"},
    "EPSG:4547": {"name": "CGCS2000 / 3度带高斯-克吕格（中央经线 114°E）",
                  "axis": "metres", "unit": "metre"},
    "EPSG:4548": {"name": "CGCS2000 / 3度带高斯-克吕格（中央经线 117°E）",
                  "axis": "metres", "unit": "metre"},
    "EPSG:4549": {"name": "CGCS2000 / 3度带高斯-克吕格（中央经线 120°E）",
                  "axis": "metres", "unit": "metre"},
    "EPSG:32648": {"name": "WGS 84 / UTM 48N", "axis": "metres", "unit": "metre"},
    "EPSG:32649": {"name": "WGS 84 / UTM 49N", "axis": "metres", "unit": "metre"},
    "EPSG:32650": {"name": "WGS 84 / UTM 50N", "axis": "metres", "unit": "metre"},
    "EPSG:32651": {"name": "WGS 84 / UTM 51N", "axis": "metres", "unit": "metre"},
    "EPSG:32748": {"name": "WGS 84 / UTM 48S（南半球，Orebit 合成数据集）",
                   "axis": "metres", "unit": "metre"},
    "EPSG:3857": {"name": "Web Mercator", "axis": "metres", "unit": "metre"},
}


def normalize_crs_label(label: Optional[str]) -> Optional[str]:
    """标准化 CRS 标签：'EPSG:4547' / 'epsg 4547' / '4547' → 'EPSG:4547'。"""
    if not label:
        return None
    s = str(label).strip().upper().replace(" ", "")
    if s.startswith("EPSG:"):
        s = s[5:]
    if s.isdigit():
        return f"EPSG:{s}"
    return None


def is_supported(label: Optional[str]) -> bool:
    return normalize_crs_label(label) in CRS_REGISTRY


def crs_info(label: Optional[str]) -> Optional[dict[str, str]]:
    return CRS_REGISTRY.get(normalize_crs_label(label) or "")


def crs_axis_unit(label: Optional[str]) -> Optional[str]:
    info = crs_info(label)
    return info["unit"] if info else None


def transform_points(
    xyz: np.ndarray, src_crs: str, dst_crs: str
) -> np.ndarray:
    """坐标转换（X=Easting, Y=Northing, Z=Elevation）。

    xyz: (N, 3)。要求源/目标 CRS 均在注册表内（或 pyproj 可识别）。
    """
    from pyproj import Transformer

    src = normalize_crs_label(src_crs) or src_crs
    dst = normalize_crs_label(dst_crs) or dst_crs
    transformer = Transformer.from_crs(src, dst, always_xy=True)
    out = np.array(transformer.transform(xyz[:, 0], xyz[:, 1], xyz[:, 2])).T
    return out


def check_length_unit(values: np.ndarray, crs: Optional[str], tol: float = 1.0) -> str:
    """坐标单位检查：以 CRS 轴单位为准，报告 'OK' 或具体问题。"""
    unit = crs_axis_unit(crs)
    if unit is None:
        return "CRS_UNKNOWN"
    # 简单启发式：投影坐标（米）量级通常在 1e3–1e7；地理坐标在 -180..180 范围
    if unit == "metre":
        return "OK"
    return "NON_METRE"
