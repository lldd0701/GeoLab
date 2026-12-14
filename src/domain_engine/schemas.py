"""GeoLab — 矿化域标准数据模型。

域类型：
- LITHOLOGICAL    岩性域
- ALTERATION      蚀变域
- MINERALIZATION  矿化域
- OXIDATION       氧化带域
- ESTIMATION      估值域

规则：
- 域编号（domain_id）在项目内保持稳定，更新只递增 version 并记录历史。
- 估值域必须互斥：同一钻孔同一深度不得同时属于两个估值域。
- 边界不明确标记 UNKNOWN / UNASSIGNED。
- 跨估值域的原始样品标记 MIXED_DOMAIN，记录涉及域，不拆分品位、不自动选域。
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

DOMAIN_TYPES = (
    "LITHOLOGICAL",
    "ALTERATION",
    "MINERALIZATION",
    "OXIDATION",
    "ESTIMATION",
)

SOURCE_TYPES = (
    "manual_interval",        # 人工解释区间
    "lithology_mapping",      # 岩性编码规则映射
    "gempy_classification",   # GemPy 地质模型分类（本阶段仅数据契约）
)

CONFIDENCE_LEVELS = ("high", "medium", "low", "UNKNOWN")


def _strip(v: Any) -> str:
    s = str(v).strip()
    if not s:
        raise ValueError("字段不能为空字符串")
    return s


class DomainRow(BaseModel):
    """统一域定义。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    domain_id: str = Field(description="项目内稳定唯一标识")
    domain_name: str
    domain_type: str = Field(description="域类型：LITHOLOGICAL/ALTERATION/...")
    domain_code: str = Field(description="域代码（如 1、SKN、OXI）")
    description: str = ""
    parent_domain_id: Optional[str] = Field(default=None, description="父域（可选）")
    effective_from: str = Field(default="", description="生效日期（ISO）")
    effective_to: str = Field(default="", description="失效日期（ISO，空=有效）")
    source_type: str = Field(description="manual_interval / lithology_mapping / gempy_classification")
    source_reference: str = Field(default="", description="来源引用（文件/解释人）")
    confidence: str = Field(default="UNKNOWN", description="high/medium/low/UNKNOWN")
    version: int = Field(default=1, description="版本号（递增，历史保留）")

    @field_validator("domain_id", "domain_name", "domain_code")
    @classmethod
    def _strip_ok(cls, v):
        return _strip(v)

    @field_validator("domain_type")
    @classmethod
    def _type_ok(cls, v):
        v = _strip(v).upper()
        if v not in DOMAIN_TYPES:
            raise ValueError(f"未知域类型：{v}")
        return v

    @field_validator("source_type")
    @classmethod
    def _src_ok(cls, v):
        if v not in SOURCE_TYPES:
            raise ValueError(f"未知来源类型：{v}")
        return v


class DomainIntervalRow(BaseModel):
    """域区间指派：某一钻孔某深度区间所属的域。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    hole_id: str
    from_depth: float = Field(ge=0)
    to_depth: float = Field(ge=0)
    domain_id: str
    domain_type: str
    source_type: str = "manual_interval"
    confidence: str = "UNKNOWN"
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("hole_id", "domain_id")
    @classmethod
    def _strip_ok(cls, v):
        return _strip(v)

    @field_validator("domain_type")
    @classmethod
    def _type_ok(cls, v):
        v = _strip(v).upper()
        if v not in DOMAIN_TYPES:
            raise ValueError(f"未知域类型：{v}")
        return v
