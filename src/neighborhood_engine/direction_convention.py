"""GeoLab — 方向约定工具（Phase 3F-2）。

坐标系与角度约定（本模块为唯一权威定义，其他模块必须引用本实现）：

- 世界坐标：X=Easting、Y=Northing、Z=Elevation（向上为正），右手系。
- 方位角 azimuth：自北（+Y）顺时针，单位度，范围 [0, 360)。
- 倾伏角 plunge：自水平面向下为正，单位度，范围 [-90, 90]。
- 主轴单位向量：u = (sin az · cos pl, cos az · cos pl, −sin pl)。

与 GSTools Tait-Bryan 角度（rotation order z→y→x，angles=[θz, θy, θx]，弧度）
的转换（仅当 semi_major_range == minor_range，即主轴法平面内各向同性、
θx 自旋无意义时成立）：

    θz = arcsin(cos az · cos pl)
    θy = atan2(sin pl, sin az · cos pl)
    θx = 0

若 semi_major_range != minor_range，azimuth+plunge 不足以唯一确定另两轴朝向，
此时必须直接提供 gstools_angles（禁止猜测）。
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

_EPS = 1e-12


def azplunge_to_vector(azimuth_deg: float, plunge_deg: float) -> np.ndarray:
    """方位角/倾伏角 → 三维单位主轴向量。"""
    az = math.radians(azimuth_deg)
    pl = math.radians(plunge_deg)
    return np.array([math.sin(az) * math.cos(pl),
                     math.cos(az) * math.cos(pl),
                     -math.sin(pl)])


def azplunge_to_axes(azimuth_deg: float, plunge_deg: float
                     ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """返回正交主轴系 (major, semi_major, minor)，均为单位向量。

    - major：主变程方向 u。
    - semi_major：水平面内与 u 水平投影正交的方向（(−cos az, sin az, 0)）。
    - minor：u × semi_major（右手系）。
    """
    u = azplunge_to_vector(azimuth_deg, plunge_deg)
    az = math.radians(azimuth_deg)
    v = np.array([-math.cos(az), math.sin(az), 0.0])
    v = v / np.linalg.norm(v)
    w = np.cross(u, v)
    return u, v, w


def azplunge_to_gstools_angles(azimuth_deg: float, plunge_deg: float
                               ) -> list[float]:
    """方位角/倾伏角 → GSTools angles=[θz, θy, θx]（弧度，θx=0）。

    仅适用于 semi_major_range == minor_range 的模型；否则方向信息不足，
    调用方必须直接提供 gstools_angles。
    """
    az = math.radians(azimuth_deg)
    pl = math.radians(plunge_deg)
    sin_az = math.sin(az)
    cos_az = math.cos(az)
    cos_pl = math.cos(pl)
    sin_pl = math.sin(pl)
    if abs(cos_az * cos_pl) > 1.0 - _EPS:
        # 主轴接近正东（sin az≈0 且水平）：θz=±90°，θy=0
        theta_z = math.copysign(math.pi / 2, cos_az * cos_pl)
        theta_y = 0.0
    else:
        theta_z = math.asin(cos_az * cos_pl)
        theta_y = math.atan2(sin_pl, sin_az * cos_pl)
    return [theta_z, theta_y, 0.0]


def axes_to_rotation_matrix(u: np.ndarray, v: np.ndarray, w: np.ndarray
                            ) -> np.ndarray:
    """主轴系 → 旋转矩阵 R，满足 R @ (1,0,0) = u、R @ (0,1,0) = v、R @ (0,0,1) = w。"""
    return np.column_stack([u, v, w])


def build_anisotropy_transform(major_range: float, semi_major_range: float,
                               minor_range: float, azimuth_deg: float,
                               plunge_deg: float) -> np.ndarray:
    """构建搜索椭球线性变换 M：变换后空间内欧氏距离 ≤1 等价于椭球内。

    要求 major_range ≥ semi_major_range ≥ minor_range > 0。
    M = diag(1/major, 1/semi, 1/minor) · Rᵀ，其中 R 的列为主轴系。
    """
    if not (major_range >= semi_major_range >= minor_range > 0):
        raise ValueError(
            f"变程须满足 major≥semi≥minor>0，实际 "
            f"major={major_range} semi={semi_major_range} minor={minor_range}")
    u, v, w = azplunge_to_axes(azimuth_deg, plunge_deg)
    R = axes_to_rotation_matrix(u, v, w)
    scale = np.diag([1.0 / major_range, 1.0 / semi_major_range,
                     1.0 / minor_range])
    return scale @ R.T
