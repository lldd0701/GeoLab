"""GeoLab — 三维钻孔轨迹算法（Minimum Curvature）。

内部统一坐标系与约定：
- X = Easting（东），Y = Northing（北），Z = Elevation（向上为正）
- 方位角 Azimuth：自北顺时针，°（[0, 360)）
- 倾角 Inclination：按 inclination_convention 解释
  - down_from_vertical：0°=垂直向下，90°=水平
  - from_horizontal：0°=水平，+90°=垂直向下，-90°=垂直向上
- MD（Measured Depth）：沿钻孔轨迹的测深，m

算法：Minimum Curvature（最小曲率法，行业标准井斜算法）。
相邻两测点之间轨迹为一段圆弧，位于两个切向量确定的平面内。

详见 docs/architecture/algorithm_minimum_curvature.md。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from data_engine.schemas import CollarRow, SurveyRow


def inclination_to_theta(inc_deg: float, convention: str) -> float:
    """倾角 → 自铅垂线向下起算的角度 θ（弧度）。"""
    inc = float(inc_deg)
    if convention == "down_from_vertical":
        theta = math.radians(inc)
    elif convention == "from_horizontal":
        theta = math.radians(90.0 - inc)
    else:
        raise ValueError(f"未知倾角约定: {convention!r}")
    return theta


def tangent_vector(theta: float, azimuth_deg: float) -> np.ndarray:
    """切向量（E, N, Down 分量）：E=sinθ·sinAz，N=sinθ·cosAz，D=cosθ。"""
    az = math.radians(azimuth_deg)
    return np.array(
        [math.sin(theta) * math.sin(az),
         math.sin(theta) * math.cos(az),
         math.cos(theta)]
    )


def dogleg_angle(t1: np.ndarray, t2: np.ndarray) -> float:
    """两切向量夹角（狗腿角）β，弧度。"""
    c = float(np.clip(np.dot(t1, t2), -1.0, 1.0))
    return math.acos(c)


def ratio_factor(beta: float) -> float:
    """最小曲率比例因子 RF = (2/β)·tan(β/2)。β→0 时为 1。"""
    if beta < 1e-12:
        return 1.0
    return 2.0 / beta * math.tan(beta / 2.0)


def slerp(t1: np.ndarray, t2: np.ndarray, f: float) -> np.ndarray:
    """单位切向量球面线性插值。"""
    beta = dogleg_angle(t1, t2)
    if beta < 1e-12:
        return (1.0 - f) * t1 + f * t2
    w1 = math.sin((1.0 - f) * beta) / math.sin(beta)
    w2 = math.sin(f * beta) / math.sin(beta)
    return w1 * t1 + w2 * t2


@dataclass
class Station:
    md: float
    x: float
    y: float
    z: float
    theta: float
    azimuth: float
    tangent: np.ndarray


class Trajectory:
    """由孔口与测斜数据计算的三维轨迹。

    支持：任意 MD 坐标查询、样品区间空间定位、外推标记。
    """

    def __init__(
        self,
        hole_id: str,
        stations: Sequence[Station],
        algorithm: str = "minimum_curvature",
        parameters: Optional[dict] = None,
    ):
        self.hole_id = hole_id
        self.stations = list(stations)
        self.algorithm = algorithm
        self.parameters = parameters or {}
        self._mds = np.array([s.md for s in self.stations], dtype=float)
        if np.any(np.diff(self._mds) <= 0):
            raise ValueError(f"{hole_id}: 测斜 MD 必须严格递增")

    # ------------------------------------------------------------------
    @property
    def md_first(self) -> float:
        return float(self._mds[0])

    @property
    def md_last(self) -> float:
        return float(self._mds[-1])

    @property
    def positions(self) -> np.ndarray:
        """各测点的 (N, 3) 坐标（X=Easting, Y=Northing, Z=Elevation）。"""
        return np.array([[s.x, s.y, s.z] for s in self.stations])

    def _station_of(self, md: float) -> int:
        """返回 md 所在区间的左端测点索引（0..len-2）。"""
        return int(np.searchsorted(self._mds, md, side="right") - 1)

    def query_md(self, md: float) -> dict:
        """查询任意 MD 位置的坐标。

        返回 x/y/z、是否外推、外推方向与区间索引。
        """
        md = float(md)
        if md < self.md_first:
            s = self.stations[0]
            t = s.tangent
            d = md - s.md
            return {
                "md": md,
                "x": s.x + d * t[0],
                "y": s.y + d * t[1],
                "z": s.z - d * t[2],
                "is_extrapolated": True,
                "extrapolation": "above_first_survey",
                "segment_index": -1,
            }
        if md > self.md_last:
            s = self.stations[-1]
            t = s.tangent
            d = md - s.md
            return {
                "md": md,
                "x": s.x + d * t[0],
                "y": s.y + d * t[1],
                "z": s.z - d * t[2],
                "is_extrapolated": True,
                "extrapolation": "beyond_last_survey",
                "segment_index": len(self.stations) - 1,
            }
        if md == self.md_last:
            s = self.stations[-1]
            return {
                "md": md, "x": s.x, "y": s.y, "z": s.z,
                "is_extrapolated": False, "extrapolation": None,
                "segment_index": len(self.stations) - 2,
            }
        i = self._station_of(md)
        s1, s2 = self.stations[i], self.stations[i + 1]
        seg_len = s2.md - s1.md
        f = (md - s1.md) / seg_len
        beta = dogleg_angle(s1.tangent, s2.tangent)
        rf = ratio_factor(beta * f)
        t_mid = slerp(s1.tangent, s2.tangent, f)
        half = seg_len * f / 2.0
        delta = half * (s1.tangent + t_mid) * rf  # (E, N, D)
        return {
            "md": md,
            "x": s1.x + delta[0],
            "y": s1.y + delta[1],
            "z": s1.z - delta[2],
            "is_extrapolated": False,
            "extrapolation": None,
            "segment_index": i,
        }

    def interval_position(self, from_depth: float, to_depth: float) -> dict:
        """样品/岩性区间 [from, to] 的空间定位。

        返回两端点与中点坐标，以及两端是否外推。
        """
        p_from = self.query_md(float(from_depth))
        p_to = self.query_md(float(to_depth))
        return {
            "hole_id": self.hole_id,
            "from_depth": float(from_depth),
            "to_depth": float(to_depth),
            "from_xyz": (p_from["x"], p_from["y"], p_from["z"]),
            "to_xyz": (p_to["x"], p_to["y"], p_to["z"]),
            "mid_xyz": tuple(
                (p_from[k] + p_to[k]) / 2.0 for k in ("x", "y", "z")
            ),
            "from_is_extrapolated": p_from["is_extrapolated"],
            "to_is_extrapolated": p_to["is_extrapolated"],
        }


def build_trajectory(
    collar: CollarRow,
    survey: Sequence[SurveyRow],
    algorithm: str = "minimum_curvature",
) -> Trajectory:
    """由孔口与测斜数据构建三维轨迹。

    规则：
    - 孔口视为 MD=0，采用第一测点的姿态（孔口至第一测点间按直线）。
    - 测斜 MD 必须严格递增，否则抛出 ValueError。
    - 测斜末端之后的位置查询按最后姿态直线外推（查询时标记）。
    """
    rows = list(survey)
    mds = [r.md for r in rows]
    if len(set(mds)) != len(mds):
        raise ValueError(f"{collar.hole_id}: 测斜 MD 存在重复值")

    stations: list[Station] = []
    x, y, z = collar.x, collar.y, collar.z
    prev: Optional[Station] = None

    for r in rows:
        theta = inclination_to_theta(r.inclination, r.inclination_convention)
        t = tangent_vector(theta, r.azimuth)
        if prev is not None and r.md <= prev.md:
            raise ValueError(f"{collar.hole_id}: 测斜 MD 非递增（{prev.md} → {r.md}）")
        if prev is not None:
            seg_len = r.md - prev.md
            beta = dogleg_angle(prev.tangent, t)
            rf = ratio_factor(beta)
            delta = seg_len / 2.0 * (prev.tangent + t) * rf  # (E, N, D)
            x += delta[0]
            y += delta[1]
            z -= delta[2]
        else:
            # 孔口（MD=0）→ 第一测点：按第一测点姿态直线
            seg_len = r.md - 0.0
            x += seg_len * t[0]
            y += seg_len * t[1]
            z -= seg_len * t[2]
        stations.append(Station(md=r.md, x=x, y=y, z=z,
                                theta=theta, azimuth=r.azimuth, tangent=t))
        prev = stations[-1]

    return Trajectory(
        hole_id=collar.hole_id,
        stations=stations,
        algorithm=algorithm,
        parameters={
            "convention": rows[0].inclination_convention if rows else None,
            "azimuth_reference": rows[0].azimuth_reference if rows else None,
            "collar_xyz": [collar.x, collar.y, collar.z],
        },
    )


def trajectory_polyline(
    traj: Trajectory, step: float = 5.0, include_extrapolation: bool = False
) -> np.ndarray:
    """生成轨迹折线采样点（用于三维显示）。

    在 [md_first, md_last] 区间内按 step 采样（含各测点）。
    """
    md0, md1 = traj.md_first, traj.md_last
    mds = np.arange(md0, md1 + 1e-9, step)
    mds = np.unique(np.concatenate([mds, traj._mds]))
    pts = [traj.query_md(float(m)) for m in mds]
    return np.array([[p["x"], p["y"], p["z"]] for p in pts])
