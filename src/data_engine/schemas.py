"""GeoLab — 钻孔数据标准模型（六类）。

统一字段命名（snake_case）。单位约定：
- 深度/长度/坐标：米（m）
- 角度：度（°）
- 品位（Assay.value）：随 analyte 显式给出单位（%、ppm、g/t、ppb 等）
- 密度（Density.density）：g/cm³

原始字段与标准化字段分离：每行的原始列值保存在 `raw` 字典中，不做覆盖。
缺失值不自动推测；低于检出限的结果保留原值（不转零）。
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# 枚举约定
# ---------------------------------------------------------------------------
INCLINATION_CONVENTIONS = {
    "down_from_vertical": "自铅垂线向下起算（0°=垂直向下，90°=水平）",
    "from_horizontal": "自水平面起算（0°=水平，+90°=垂直向下，-90°=垂直向上）",
}
AZIMUTH_REFERENCES = ("true_north", "magnetic_north", "grid_north")
DENSITY_UNITS = ("g/cm3", "t/m3")
LENGTH_UNITS = ("m",)


def _strip_str(v: Any) -> str:
    s = str(v).strip()
    if not s:
        raise ValueError("字段不能为空字符串")
    return s


class CollarRow(BaseModel):
    """孔口表：钻孔口坐标与终孔深度。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    x: float = Field(description="东坐标 Easting，m（内部统一 X=Easting）")
    y: float = Field(description="北坐标 Northing，m（内部统一 Y=Northing）")
    z: float = Field(description="高程 Elevation，m（向上为正，Z=Elevation）")
    total_depth: float = Field(gt=0, description="终孔深度，m")
    coordinate_crs: str = Field(default="", description="坐标系统，如 EPSG:4547")
    elevation_datum: str = Field(default="", description="高程基准，如 EGM2008 / 当地")
    raw: dict[str, Any] = Field(default_factory=dict, description="原始字段原样保存")

    @field_validator("hole_id")
    @classmethod
    def _hole_id_ok(cls, v):
        return _strip_str(v)

    @field_validator("coordinate_crs", "elevation_datum", mode="before")
    @classmethod
    def _none_to_empty(cls, v):
        return "" if v is None else str(v)


class SurveyRow(BaseModel):
    """测斜表：钻孔轨迹测量（md 必须严格递增）。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    md: float = Field(ge=0, description="测点深度 Measured Depth，m")
    azimuth: float = Field(description="方位角，°（[0, 360)，自北顺时针）")
    inclination: float = Field(description="倾角，°（约定见 inclination_convention）")
    inclination_convention: str = Field(
        default="down_from_vertical",
        description="倾角约定：down_from_vertical 或 from_horizontal",
    )
    azimuth_reference: str = Field(default="true_north", description="方位角基准")
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hole_id")
    @classmethod
    def _hole_id_ok(cls, v):
        return _strip_str(v)


class LithologyRow(BaseModel):
    """岩性表：钻孔岩性分层区间。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    from_depth: float = Field(ge=0, description="起始深度，m")
    to_depth: float = Field(ge=0, description="结束深度，m")
    lithology_code: str = Field(description="岩性代码")
    lithology_description: str = Field(default="", description="岩性描述")
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hole_id", "lithology_code")
    @classmethod
    def _strip(cls, v):
        return _strip_str(v)


class AssayRow(BaseModel):
    """化验表（长表结构）：一行一个样品 x 一个分析元素。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    sample_id: str
    from_depth: float = Field(ge=0, description="起始深度，m")
    to_depth: float = Field(ge=0, description="结束深度，m")
    analyte: str = Field(description="分析元素：Mo、Cu、Re、Au、Ag 等")
    value: float = Field(description="化验值；低于检出限时保留原值，不转零")
    unit: str = Field(description="单位：%、ppm、g/t、ppb 等")
    detection_limit: Optional[float] = Field(default=None, description="检出限")
    below_detection: bool = Field(
        default=False,
        description="派生标记：低于检出限（由原始 '<' 前缀或与检出限比较得出）",
    )
    laboratory: str = Field(default="")
    batch_id: str = Field(default="")
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hole_id", "sample_id", "analyte", "unit")
    @classmethod
    def _strip(cls, v):
        return _strip_str(v)

    @model_validator(mode="after")
    def _derive_below_detection(self):
        """派生标记：value < detection_limit 时置 below_detection=True（原值保留）。"""
        if (
            self.below_detection is False
            and self.value is not None
            and self.detection_limit is not None
            and self.value < self.detection_limit
        ):
            self.below_detection = True
        return self


class StructureRow(BaseModel):
    """构造表：钻孔内构造测量（节理、断层、层理等）。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    md: float = Field(ge=0, description="构造位置深度 Measured Depth，m")
    structure_type: str = Field(description="构造类型：fault / joint / bedding 等")
    dip: float = Field(description="倾角，°")
    dip_direction: float = Field(description="倾向，°（[0, 360)，自北顺时针）")
    measurement_method: str = Field(default="", description="测量方法")
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hole_id", "structure_type")
    @classmethod
    def _strip(cls, v):
        return _strip_str(v)


class DensityRow(BaseModel):
    """密度表：样品密度测量。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    sample_id: str
    from_depth: float = Field(ge=0, description="起始深度，m")
    to_depth: float = Field(ge=0, description="结束深度，m")
    density: float = Field(gt=0, description="密度值")
    density_unit: str = Field(default="g/cm3", description="单位：g/cm3 或 t/m3")
    measurement_method: str = Field(default="", description="测量方法")
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hole_id", "sample_id")
    @classmethod
    def _strip(cls, v):
        return _strip_str(v)
