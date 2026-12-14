"""GeoLab — 资源评价引擎（Phase 3H）：数据模型与常量。

范围：
- 密度：样品统计、异常检查、域平均密度赋值（含经审核参数）、NULL 纪律；
- 吨位/金属量：仅 active leaf 块体；混合域按体积占比分域计算；
- 边界品位分析：可配置多边界品位、吨位-品位/金属量曲线；
- 资源分类证据：证据记录 + 人工确认 + 审核依据，**不自动分类**。

纪律（继承 3G-1/3G-2）：
- 密度无真实数据的块体保持 NULL，禁止自动填入假设值；
- 经审核的域平均密度必须显式标记（audited 参数）；
- 品位为百分数 → Metal = Tonnes × Grade/100；g/t 或 ppm → /1,000,000；
- 本阶段不计算储量、不自动生成经济可采结论。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

# ---------------------------------------------------------------- 常量
DENSITY_BASIS_DRY_BULK = "DRY_BULK_DENSITY"
DENSITY_BASIS_APPARENT = "APPARENT_DENSITY"
DENSITY_BASIS_OTHER = "OTHER"

DENSITY_METHOD_AUDITED_DOMAIN_MEAN = "DOMAIN_MEAN_AUDITED"
DENSITY_METHOD_DOMAIN_MEAN_SAMPLES = "DOMAIN_MEAN_FROM_SAMPLES"

GRADE_UNIT_PERCENT = "percent"
GRADE_UNIT_GT = "g/t"
GRADE_UNIT_PPM = "ppm"

DENSITY_OK = "ASSIGNED"
DENSITY_NULL_NO_DATA = "NULL_NO_DENSITY"
DENSITY_NULL_UNASSIGNED = "NULL_UNASSIGNED_VOLUME"
DENSITY_NULL_DOMAIN_UNKNOWN = "NULL_DOMAIN_NOT_CONFIGURED"

CLASS_STATUS_PENDING = "PENDING_QP_REVIEW"
CLASS_STATUS_CONFIRMED = "CONFIRMED_BY_QP"


# ---------------------------------------------------------------- 密度
@dataclass
class DensityConfig:
    """密度赋值配置。

    - method: DOMAIN_MEAN_AUDITED（用户经审核的域平均密度，显式参数）
      或 DOMAIN_MEAN_FROM_SAMPLES（由密度样品按域统计）。
    - density_basis: DRY_BULK_DENSITY / APPARENT_DENSITY / OTHER
      （不同口径不得混用；正式报告须注明）。
    - audited_domain_densities: {domain_id: t/m³}，仅 method=AUDITED 时使用；
      必须显式提供，缺失域不允许回退假设值。
    - physical_bounds: 物理合理范围（t/m³），仅用于异常检查，不用于截断。
    """
    method: str = DENSITY_METHOD_DOMAIN_MEAN_SAMPLES
    density_basis: str = DENSITY_BASIS_DRY_BULK
    density_unit: str = "t/m3"
    audited_domain_densities: dict[str, float] = field(default_factory=dict)
    reviewer: str = ""
    audited_note: str = ""
    physical_bounds: tuple[float, float] = (1.0, 4.5)
    outlier_k: float = 3.0

    def validate(self) -> None:
        if self.method not in (DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
                               DENSITY_METHOD_DOMAIN_MEAN_SAMPLES):
            raise ValueError(f"未知密度赋值方法 {self.method}")
        if self.density_basis not in (DENSITY_BASIS_DRY_BULK,
                                      DENSITY_BASIS_APPARENT, DENSITY_BASIS_OTHER):
            raise ValueError(f"未知密度口径 {self.density_basis}")
        if self.method == DENSITY_METHOD_AUDITED_DOMAIN_MEAN:
            if not self.audited_domain_densities:
                raise ValueError(
                    "AUDITED 方法必须显式提供 audited_domain_densities；"
                    "禁止回退假设值")
            if not self.reviewer:
                raise ValueError("经审核参数必须记录审核人（reviewer）")


@dataclass
class DensityDomainStats:
    """按域密度样品统计（不修改样品，不自动剔除异常）。"""
    domain_id: str
    n: int
    mean: float
    std: float
    cv: float
    min: float
    max: float
    n_statistical_outliers: int = 0
    n_physical_outliers: int = 0
    density_basis: str = DENSITY_BASIS_DRY_BULK
    density_unit: str = "t/m3"


@dataclass
class DensityAssignmentRecord:
    """域密度赋值记录（来源、样本量、均值、标准差、方法全链路可追溯）。"""
    domain_id: str
    density: Optional[float]              # None = 该域无真实密度数据
    density_basis: str
    density_unit: str
    method: str
    source: str
    n_samples: Optional[int]
    sample_mean: Optional[float]
    sample_std: Optional[float]
    audited: bool
    reviewer: str = ""
    note: str = ""
    run_id: str = ""


# ---------------------------------------------------------------- 吨位/金属量
@dataclass
class DomainResourceRecord:
    """块 × 域资源记录（吨位按域独立，保留各域单独结果）。"""
    block_id: str
    domain_id: str
    volume_fraction: float
    effective_volume: float              # m³ = block_volume × fraction
    density: Optional[float]             # t/m³；无真实数据 = None
    density_basis: str
    density_method: str
    tonnage: Optional[float]             # t；密度缺失 = None
    density_status: str
    run_id: str = ""


@dataclass
class DomainMetalRecord:
    """块 × 域 × 元素金属量（品位来自 3G-2 域级估值）。"""
    block_id: str
    domain_id: str
    analyte: str
    grade: Optional[float]
    grade_unit: str
    grade_source: str                    # DOMAIN_ESTIMATE / NULL_NO_ESTIMATE
    tonnage: Optional[float]
    metal_tonnes: Optional[float]        # t；品位或吨位缺失 = None
    run_id: str = ""


@dataclass
class DomainResourceSummary:
    """域级汇总（吨位、品位加权平均、金属量、块数、NULL 统计）。"""
    domain_id: str
    n_blocks: int
    total_volume: float
    total_tonnage: Optional[float]
    n_null_density_blocks: int
    grade: dict[str, Optional[float]] = field(default_factory=dict)
    metal: dict[str, Optional[float]] = field(default_factory=dict)
    n_null_metal: dict[str, int] = field(default_factory=dict)
    run_id: str = ""


# ---------------------------------------------------------------- 边界品位
@dataclass
class CutoffResult:
    """单个边界品位下的资源汇总（不自动假定经济边界品位）。"""
    analyte: str
    cutoff: float
    grade_unit: str
    scope: str                           # BLOCK（块合成品位）| DOMAIN（域品位）
    scope_value: str                     # ALL 或域 ID
    ore_tonnage: Optional[float]
    average_grade: Optional[float]       # 吨位加权平均品位
    metal_tonnes: Optional[float]
    n_blocks: int
    domain_tonnage: dict[str, Optional[float]] = field(default_factory=dict)
    domain_n_blocks: dict[str, int] = field(default_factory=dict)
    note: str = ""
    run_id: str = ""


# ---------------------------------------------------------------- 资源分类证据
@dataclass
class ClassificationEvidence:
    """资源分类证据（只记录证据与状态，不自动确定类别）。"""
    run_id: str
    block_model_id: str
    drillhole_spacing: dict = field(default_factory=dict)        # 钻孔空间分布
    sample_density: dict = field(default_factory=dict)           # 样品密度
    domain_continuity: dict = field(default_factory=dict)        # 域连续性
    variogram_and_estimation_params: dict = field(default_factory=dict)
    kriging_variance: dict = field(default_factory=dict)         # 克里金方差统计
    search_neighborhood: dict = field(default_factory=dict)      # 邻域样品数
    leave_hole_cv: dict = field(default_factory=dict)            # 留孔交叉验证
    geological_confidence: str = ""                              # 地质解释可信度
    density_data_quality: dict = field(default_factory=dict)     # 密度数据质量
    notes: list[str] = field(default_factory=list)

    def complete(self) -> bool:
        """证据齐全性检查（全部必填证据均非空）。"""
        return all(v not in (None, {}, "") for v in (
            self.drillhole_spacing, self.sample_density,
            self.domain_continuity, self.variogram_and_estimation_params,
            self.kriging_variance, self.search_neighborhood,
            self.leave_hole_cv, self.density_data_quality))


@dataclass
class ClassificationRecord:
    """人工资源分类记录（类别必须由用户显式给出，禁止自动推导）。"""
    evidence_run_id: str
    category: str                        # 显式给出（如 Indicated/Inferred…）
    basis: str                           # 审核依据说明
    reviewer: str
    reviewer_role: str = "QP"
    status: str = CLASS_STATUS_CONFIRMED
    reviewed_at: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class ResourceEvaluationMetadata:
    """资源评价运行溯源。"""
    run_id: str
    phase: str = "3H"
    block_model_id: str = ""
    input_run_id: str = ""               # 3G-2 估值 run_id
    density_config: dict = field(default_factory=dict)
    grade_units: dict = field(default_factory=dict)
    cutoffs: dict = field(default_factory=dict)
    totals: dict = field(default_factory=dict)
    elapsed_sec: float = 0.0
    notes: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
