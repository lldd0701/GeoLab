"""GeoLab — 资源评价引擎（Phase 3H）。

复用 Phase 3D 密度数据、3G-1 块体几何/域占比与 3G-2 块体克里金输出，
实现密度赋值、吨位/金属量、边界品位分析与资源分类证据。
不重新开发克里金算法、通用统计算法与三维可视化引擎。
"""

from .schemas import (
    CLASS_STATUS_CONFIRMED, CLASS_STATUS_PENDING,
    DENSITY_BASIS_APPARENT, DENSITY_BASIS_DRY_BULK, DENSITY_BASIS_OTHER,
    DENSITY_METHOD_AUDITED_DOMAIN_MEAN, DENSITY_METHOD_DOMAIN_MEAN_SAMPLES,
    DENSITY_NULL_DOMAIN_UNKNOWN, DENSITY_NULL_NO_DATA,
    DENSITY_NULL_UNASSIGNED, DENSITY_OK, GRADE_UNIT_GT, GRADE_UNIT_PERCENT,
    GRADE_UNIT_PPM, ClassificationEvidence, ClassificationRecord,
    CutoffResult, DensityAssignmentRecord, DensityConfig, DensityDomainStats,
    DomainMetalRecord, DomainResourceRecord, DomainResourceSummary,
    ResourceEvaluationMetadata,
)
from .density import (assign_domain_densities, density_frame_stats,
                      density_map, flag_density_outliers, records_to_frame,
                      stats_to_frame)
from .tonnage import (aggregate_domain_summaries, compute_domain_metals,
                      compute_domain_resources, metals_to_frame,
                      resources_to_frame, summaries_to_frame, total_summary)
from .cutoff import (SCOPE_BLOCK, SCOPE_DOMAIN, cutoff_analysis,
                     cutoff_results_to_frame)
from .classification import (confirm_classification, evidence_to_dict,
                             records_to_frame as class_records_to_frame,
                             save_evidence)

__all__ = [
    # schemas / constants
    "CLASS_STATUS_CONFIRMED", "CLASS_STATUS_PENDING",
    "DENSITY_BASIS_APPARENT", "DENSITY_BASIS_DRY_BULK", "DENSITY_BASIS_OTHER",
    "DENSITY_METHOD_AUDITED_DOMAIN_MEAN",
    "DENSITY_METHOD_DOMAIN_MEAN_SAMPLES",
    "DENSITY_NULL_DOMAIN_UNKNOWN", "DENSITY_NULL_NO_DATA",
    "DENSITY_NULL_UNASSIGNED", "DENSITY_OK",
    "GRADE_UNIT_GT", "GRADE_UNIT_PERCENT", "GRADE_UNIT_PPM",
    "ClassificationEvidence", "ClassificationRecord", "CutoffResult",
    "DensityAssignmentRecord", "DensityConfig", "DensityDomainStats",
    "DomainMetalRecord", "DomainResourceRecord", "DomainResourceSummary",
    "ResourceEvaluationMetadata",
    # density
    "assign_domain_densities", "density_frame_stats", "density_map",
    "flag_density_outliers", "records_to_frame", "stats_to_frame",
    # tonnage / metal
    "aggregate_domain_summaries", "compute_domain_metals",
    "compute_domain_resources", "metals_to_frame", "resources_to_frame",
    "summaries_to_frame", "total_summary",
    # cutoff
    "SCOPE_BLOCK", "SCOPE_DOMAIN", "cutoff_analysis",
    "cutoff_results_to_frame",
    # classification
    "confirm_classification", "evidence_to_dict", "class_records_to_frame",
    "save_evidence",
]
