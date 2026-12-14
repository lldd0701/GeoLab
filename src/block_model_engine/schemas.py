"""GeoLab — 块体模型引擎数据模型（Phase 3G-1）。

- BlockModelConfig：YAML 驱动的网格配置（正交 + 旋转 + 子块）；
- BlockRecord：标准 Block Schema（几何体积、域状态，不预先填品位/吨位/金属量）；
- BlockDomainFraction：块内地质域体积占比 Schema（一块多域）；
- BlockModelMetadata：运行溯源（输入 Hash、版本、参数、输出清单）；
- BlockKrigingInput：未来 Block Kriging 输入接口定义（本阶段仅定义，不估值）。

纪律：
- 所有长度单位米、体积单位立方米（unit 字段明确记录）；
- 未估值的属性保持 NULL（禁止把吨位/品位/金属量预填为 0）；
- 块体克里金必须计算点-块与块-块平均协方差，点位克里金平均不得冒充。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------- 状态枚举
DOMAIN_SINGLE = "SINGLE_DOMAIN"
DOMAIN_MIXED = "MIXED_DOMAIN"
DOMAIN_UNASSIGNED = "UNASSIGNED"
DOMAIN_CONFLICT = "DOMAIN_CONFLICT"

GEO_FULL = "FULL"
GEO_TRUNCATED = "TRUNCATED"

# ---------------------------------------------------------------- 3G-2 估值状态
EST_OK = "OK"
EST_INSUFFICIENT = "INSUFFICIENT_NEIGHBORS"
EST_SINGULAR = "SINGULAR"
EST_FAILED = "FAILED"
BLOCK_PARTIAL_DOMAINS = "PARTIAL_DOMAINS"    # 混合域块部分域估值成功
BLOCK_NO_DOMAIN = "NO_VALID_DOMAIN"          # 无有效估值域
BLOCK_UNASSIGNED = "UNASSIGNED_BLOCK"        # 块体全部未赋值
BLOCK_NOT_ESTIMATED = "NOT_ESTIMATED"        # 非活跃块体（已细分父块），禁止估值
COMPOSITE_DOMAIN = "COMPOSITE"               # 混合域合成结果标记


@dataclass
class BlockModelConfig:
    """规则块体网格配置（与 config/algorithm_profiles/block_model.yaml 对应）。

    坐标系约定（不得隐式使用屏幕坐标/渲染坐标）：
    - 世界坐标：X=Easting、Y=Northing、Z=Elevation（向上为正），右手系；
    - 网格原点 (origin_x, origin_y, origin_z) 为模型**局部坐标最小角点**，
      块体沿局部 +X'+Y'+Z' 方向延伸；
    - 旋转顺序（先方位、再倾伏、后横滚）：
        R_az   绕世界 Z：rotation_azimuth 自北（+Y）顺时针为正，
               全局→局部矩阵 [[sin az, cos az, 0], [-cos az, sin az, 0], [0,0,1]]
        R_dip  绕旋转后 X' 轴：rotation_dip 向下倾为正（右手 R_x(dip)）
        R_roll 绕旋转后 Y'' 轴：rotation_roll 逆时针为正（右手 R_y(roll)）
      全局→局部 q = R_roll·R_dip·R_az·(p − origin)，R 为正交矩阵；
      局部→全局 p = Rᵀ·q + origin。
    - extent 非整数倍块尺寸时，最后一块截断（真实尺寸保存、geometry_status=TRUNCATED），
      不生成超出模型范围的块体。
    """
    model_name: str = "BLKMOD-DEMO"
    coordinate_crs: str = "EPSG:32650"       # 合成演示用投影；真实项目必须显式配置
    elevation_datum: str = "synthetic-local-datum"
    unit: str = "m"                          # 长度单位；体积单位为 m³
    origin_x: float = 0.0
    origin_y: float = 0.0
    origin_z: float = 0.0
    extent_x: float = 100.0
    extent_y: float = 100.0
    extent_z: float = 50.0
    rotation_azimuth: float = 0.0            # 度，自北顺时针
    rotation_dip: float = 0.0                # 度，向下为正
    rotation_roll: float = 0.0               # 度，逆时针为正
    parent_block_size_x: float = 10.0
    parent_block_size_y: float = 10.0
    parent_block_size_z: float = 10.0
    # 子块参数（第一版：固定比例 + 边界块一级细分）
    subblocking_mode: str = "none"           # none | fixed_ratio | boundary_one_level
    fixed_ratio_x: int = 2
    fixed_ratio_y: int = 2
    fixed_ratio_z: int = 2
    min_subblock_size: float = 1.0
    max_subdivision_level: int = 2
    # 性能控制
    max_blocks: int = 200_000
    # 体积占比采样（测试分辨率，不代表生产参数）
    fraction_resolution: int = 4             # 每维采样点数：2 | 4 | 8

    def validate(self) -> None:
        if not (self.extent_x > 0 and self.extent_y > 0 and self.extent_z > 0):
            raise ValueError("extent 必须为正")
        for name in ("parent_block_size_x", "parent_block_size_y",
                     "parent_block_size_z"):
            v = getattr(self, name)
            if not v > 0:
                raise ValueError(f"{name} 必须为正")
        if self.subblocking_mode not in ("none", "fixed_ratio",
                                         "boundary_one_level"):
            raise ValueError(f"不支持的细分模式: {self.subblocking_mode}")
        if self.subblocking_mode == "fixed_ratio":
            for r in (self.fixed_ratio_x, self.fixed_ratio_y, self.fixed_ratio_z):
                if r < 1 or r > 8:
                    raise ValueError(f"细分比例非法: {r}（1..8）")
        if self.fraction_resolution not in (2, 4, 8):
            raise ValueError("fraction_resolution 仅支持 2/4/8（测试分辨率）")
        if self.max_blocks < 1:
            raise ValueError("max_blocks 必须 ≥1")

    def parent_block_count(self) -> int:
        """估算父块数量（ceil 截断策略）。"""
        nx = int(-(-self.extent_x // self.parent_block_size_x))  # ceil
        ny = int(-(-self.extent_y // self.parent_block_size_y))
        nz = int(-(-self.extent_z // self.parent_block_size_z))
        return nx * ny * nz

    def estimate_memory_bytes(self) -> int:
        """粗略内存估算（每块记录 ~600 B + 分数 ~200 B/域）。"""
        return self.parent_block_count() * 800

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "BlockModelConfig":
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class BlockRecord:
    """标准 Block Schema（几何与域状态；品位/吨位/金属量保持 NULL）。"""
    block_id: str
    parent_block_id: Optional[str]          # 父块 ID（子块必须可追溯；父块为 None）
    block_model_id: str
    level: int                              # 0=父块，1=一级子块 …
    i: int
    j: int
    k: int
    local_x: float                          # 局部最小角坐标（m）
    local_y: float
    local_z: float
    centroid_x: float                       # 全局中心坐标（m）
    centroid_y: float
    centroid_z: float
    size_x: float                           # 真实尺寸（边界块为截断值）
    size_y: float
    size_z: float
    block_volume: float                     # 几何体积（m³），= size_x·size_y·size_z
    center_domain_id: Optional[str]         # 中心点编码（仅供初步展示，CENTROID_ONLY）
    dominant_domain_id: Optional[str]       # 体积占比最大域
    domain_status: str = DOMAIN_UNASSIGNED  # SINGLE_DOMAIN|MIXED_DOMAIN|UNASSIGNED|DOMAIN_CONFLICT
    geometry_status: str = GEO_FULL         # FULL | TRUNCATED
    # --- 3G-2：末级块体标记（禁止父块与子块重复估值） ---
    is_leaf: bool = True                    # 未细分父块与子块均为 leaf
    is_active: bool = True                  # 已细分父块 → inactive；估值只处理 active leaf
    # --- 3G-2：估值字段（未估值时保持 None，禁止预填 0） ---
    analyte: Optional[str] = None
    estimated_grade: Optional[float] = None
    kriging_variance: Optional[float] = None
    kriging_std: Optional[float] = None
    neighbor_count: Optional[int] = None
    distinct_hole_count: Optional[int] = None
    estimation_status: Optional[str] = None
    variogram_model_id: Optional[str] = None
    estimation_domain_id: Optional[str] = None
    run_id: str = ""
    model_version: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BlockDomainFraction:
    """块内地质域体积占比（一块多域）。"""
    block_id: str
    domain_id: str                          # 地质域；未归属记 "UNASSIGNED"
    volume_fraction: float                  # 0..1（数值近似，容差内总和 ≤1）
    estimated_domain_volume: float          # 占比 × block_volume（m³）
    sampling_method: str = "deterministic_regular_grid"
    sampling_resolution: int = 4            # 每维采样点数（2/4/8 测试分辨率）
    run_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BlockModelMetadata:
    """块模型运行溯源。"""
    block_model_id: str
    run_id: str
    phase: str = "3G-1"
    config: dict = field(default_factory=dict)
    input_sha256: dict = field(default_factory=dict)
    software_versions: dict = field(default_factory=dict)
    domain_version: str = ""
    gempy_version: str = ""
    n_parent_blocks: int = 0
    n_sub_blocks: int = 0
    n_blocks_total: int = 0
    volume_algorithm: str = "axis-aligned_box_product"
    fraction_sampling_resolution: int = 4
    output_files: list[str] = field(default_factory=list)
    elapsed_sec: float = 0.0
    notes: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2,
                                default=str), encoding="utf-8")


@dataclass
class BlockKrigingInput:
    """未来 Block Kriging 输入接口（Phase 3G-1 定义，Phase 3G-2 实现）。

    下一阶段采用**离散化块体克里金**：必须计算点-块平均协方差与
    块-块平均协方差；把点位克里金结果简单平均后宣称为块体克里金
    是不允许的。
    """
    block_id: str
    centroid_x: float
    centroid_y: float
    centroid_z: float
    size_x: float
    size_y: float
    size_z: float
    geometry_volume: float
    estimation_domain_id: Optional[str]
    domain_volume_fraction: Optional[float]
    variogram_model_id: Optional[str]      # 估值时由已审核理论变异函数注入

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BlockDomainEstimate:
    """块体 × 估值域 × 元素的独立估值结果（保留各域独立结果，不合并）。"""
    block_id: str
    analyte: str
    estimation_domain_id: str
    domain_volume_fraction: float          # 该域在块内体积占比（用于合成）
    discretization_resolution: int         # 每维离散点数（2/4/8/16 测试分辨率）
    estimated_grade: Optional[float]
    kriging_variance: Optional[float]
    kriging_std: Optional[float]
    neighbor_count: int
    distinct_hole_count: int
    estimation_status: str                 # OK|INSUFFICIENT_NEIGHBORS|SINGULAR|FAILED
    variogram_model_id: Optional[str]
    run_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BlockEstimate:
    """块体 × 元素的合成估值结果（混合域按有效体积分数合成）。"""
    block_id: str
    analyte: str
    estimated_grade: Optional[float]
    kriging_variance: Optional[float]
    kriging_std: Optional[float]
    neighbor_count: int                    # 各域邻域样品数之和
    distinct_hole_count: int               # 各域钻孔并集数
    estimation_status: str                 # OK|PARTIAL_DOMAINS|NO_VALID_DOMAIN|UNASSIGNED_BLOCK
    variogram_model_id: Optional[str]      # 单域=域模型；合成=逗号分隔模型列表
    estimation_domain_id: Optional[str]    # 单域=域 ID；合成=COMPOSITE
    domain_fraction_used: Optional[float]  # 参与合成的有效占比合计（单域=域占比）
    is_composite: bool = False
    composition_note: str = ""
    run_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BlockKrigingMetadata:
    """块体克里金运行溯源。"""
    run_id: str
    phase: str = "3G-2"
    block_model_id: str = ""
    analytes: list[str] = field(default_factory=list)
    domain_models: dict = field(default_factory=dict)      # 域 → 变异函数摘要
    neighborhood_configs: dict = field(default_factory=dict)
    discretization_resolutions: list[int] = field(default_factory=list)
    n_blocks_total: int = 0
    n_active_leaves: int = 0
    status_counts: dict = field(default_factory=dict)
    elapsed_sec: float = 0.0
    notes: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2,
                                default=str), encoding="utf-8")
