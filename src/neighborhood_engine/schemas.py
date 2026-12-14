"""GeoLab — 搜索邻域数据模型（Phase 3F-2）。

所有参数可序列化（JSON/YAML）、可复现；真实项目参数不得硬编码。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class NeighborhoodConfig:
    """三维局部搜索椭球 + 样品配额参数。

    - major_range / semi_major_range / minor_range：三轴变程（m），
      须满足 major ≥ semi ≥ minor > 0。
    - major_azimuth_deg / major_plunge_deg：主轴方位（自北顺时针）/ 倾伏（向下为正）。
    - rotation_convention：当前仅 azplunge_clockwise_from_north。
    - min_points / max_points：邻域最小 / 最大样品数。
    - max_samples_per_hole：每孔最大样品数（防单孔主导）。
    - min_sectors / max_per_sector：方向分区搜索（八分区按主轴系投影象限）。
    - search_radius_factor：搜索半径放大系数（≥1，用于余量采样后择优）。
    - allow_insufficient：False 时样品不足直接标记 INSUFFICIENT_NEIGHBORS，
      禁止用全域平均替代。
    """
    major_range: float = 100.0
    semi_major_range: float = 100.0
    minor_range: float = 30.0
    major_azimuth_deg: float = 0.0
    major_plunge_deg: float = 0.0
    rotation_convention: str = "azplunge_clockwise_from_north"
    min_points: int = 4
    max_points: int = 16
    max_samples_per_hole: int = 4
    min_sectors: int = 4
    max_per_sector: int = 4
    search_radius_factor: float = 1.0
    allow_insufficient: bool = False

    def validate(self) -> None:
        if self.rotation_convention != "azplunge_clockwise_from_north":
            raise ValueError(f"不支持的旋转约定: {self.rotation_convention}")
        if not (self.major_range >= self.semi_major_range >= self.minor_range > 0):
            raise ValueError("变程须满足 major≥semi≥minor>0")
        if self.min_points < 1 or self.max_points < self.min_points:
            raise ValueError(f"min/max_points 非法: {self.min_points}/{self.max_points}")
        if self.max_samples_per_hole < 1:
            raise ValueError("max_samples_per_hole 须 ≥1")
        if self.min_sectors < 1 or self.min_sectors > 8:
            raise ValueError("min_sectors 须在 1..8")
        if self.max_per_sector < 1:
            raise ValueError("max_per_sector 须 ≥1")
        if self.search_radius_factor < 1.0:
            raise ValueError("search_radius_factor 须 ≥1.0")

    def to_dict(self) -> dict:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d: dict) -> "NeighborhoodConfig":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class NeighborhoodResult:
    """单点邻域搜索结果。

    - indices：邻域样品在输入数组中的索引（按变换后距离升序）。
    - distances：对应原始空间欧氏距离（m）。
    - hole_ids：邻域样品所属钻孔。
    - sector_counts：八分区各自样品数（主轴系投影象限）。
    - status：OK | INSUFFICIENT_NEIGHBORS。
    """
    indices: list[int] = field(default_factory=list)
    distances: list[float] = field(default_factory=list)
    hole_ids: list[str] = field(default_factory=list)
    sector_counts: list[int] = field(default_factory=lambda: [0] * 8)
    max_distance: Optional[float] = None
    status: str = "OK"

    def to_dict(self) -> dict:
        return {
            "indices": self.indices,
            "distances": self.distances,
            "hole_ids": self.hole_ids,
            "sector_counts": self.sector_counts,
            "max_distance": self.max_distance,
            "status": self.status,
        }
