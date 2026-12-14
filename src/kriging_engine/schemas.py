"""GeoLab — 克里金引擎数据模型（Phase 3F-2）。

全部 Schema 可 JSON 序列化、可复现。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class KrigingModelConfig:
    """已审核理论变异函数配置（估值时禁止自动重拟合）。

    - model_type：spherical | exponential | gaussian
    - nugget / sill：块金与总基台
    - major_range / semi_major_range / minor_range：三轴变程
    - major_azimuth_deg / major_plunge_deg：主轴方位/倾伏
    - exact_values / cond_err：精确插值与测量误差
    - variogram_model_id_prefix：模型 ID 前缀（项目内唯一标识）
    """
    model_type: str = "spherical"
    nugget: float = 0.05
    sill: float = 1.0
    major_range: float = 80.0
    semi_major_range: float = 15.0
    minor_range: float = 15.0
    major_azimuth_deg: float = 0.0
    major_plunge_deg: float = 0.0
    rotation_convention: str = "azplunge_clockwise_from_north"
    exact_values: bool = True
    cond_err: float = 0.0
    variogram_model_id: str = ""

    def validate(self) -> None:
        if self.model_type not in ("spherical", "exponential", "gaussian"):
            raise ValueError(f"不支持模型类型: {self.model_type}")
        if not (self.major_range >= self.semi_major_range >= self.minor_range > 0):
            raise ValueError("变程须满足 major≥semi≥minor>0")
        if not (self.sill > self.nugget >= 0):
            raise ValueError(f"块金/基台非法: nugget={self.nugget} sill={self.sill}")
        if self.cond_err < 0:
            raise ValueError("cond_err 须 ≥0")
        if self.semi_major_range != self.minor_range:
            # 三轴不等时 azimuth+plunge 不足以唯一确定方向，须显式 angles
            if self.rotation_convention != "gstools_angles_explicit":
                raise ValueError(
                    "semi_major != minor 时须显式提供 gstools_angles"
                    "（rotation_convention=gstools_angles_explicit）")
        if self.rotation_convention not in ("azplunge_clockwise_from_north",
                                            "gstools_angles_explicit"):
            raise ValueError(f"不支持的旋转约定: {self.rotation_convention}")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "KrigingModelConfig":
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class KrigingInput:
    """估值输入：三维组合样坐标（点支持近似）与品位。"""
    composite_ids: list[str]
    points: Any            # (N,3) ndarray
    grades: Any            # (N,) ndarray
    hole_ids: list[str]
    domain_ids: list[str]
    analyte: str
    unit: str
    run_id: str


@dataclass
class KrigingPrediction:
    """单点估值结果。"""
    target_id: str
    x: float
    y: float
    z: float
    estimated_grade: float
    kriging_variance: float
    kriging_std: float
    neighbor_count: int
    distinct_hole_count: int
    search_distance: Optional[float]
    estimation_status: str            # OK | INSUFFICIENT_NEIGHBORS | SINGULAR | FAILED
    estimation_domain_id: str
    variogram_model_id: str
    analyte: str
    unit: str
    neighbor_ids: list[str] = field(default_factory=list)
    weights: list[float] = field(default_factory=list)
    condition_number: Optional[float] = None
    pseudo_inv_used: bool = False
    run_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class KrigingRunMetadata:
    run_id: str
    phase: str = "3F-2"
    model_config: dict = field(default_factory=dict)
    neighborhood_config: dict = field(default_factory=dict)
    input_sha256: dict = field(default_factory=dict)
    software_versions: dict = field(default_factory=dict)
    n_targets: int = 0
    n_ok: int = 0
    n_insufficient: int = 0
    n_singular: int = 0
    n_failed: int = 0
    point_support_note: str = (
        "组合样为有限长度样品支持，本阶段以其中点坐标作为点支持近似；"
        "点位克里金结果不是块体平均品位，不用于资源量计算。")
    extra: dict = field(default_factory=dict)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2,
                                default=str), encoding="utf-8")


@dataclass
class CrossValidationResult:
    """交叉验证结果容器。"""
    scheme: str                         # loocv | leave_one_hole_out | spatial_block
    fold_records: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2,
                                default=str), encoding="utf-8")
