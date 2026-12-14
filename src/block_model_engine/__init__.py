"""GeoLab — 块体模型引擎（Phase 3G-1 几何与域编码；Phase 3G-2 块体克里金）。

- 3G-1：规则块体生成、子块、地质域编码、体积占比、Parquet/VTU 存储、
  PyVista 三维展示；
- 3G-2：离散化块体普通克里金（点-块与块-块平均协方差、多域多元素、
  合成块估值、验证工具）。不开发正式资源量分类。
"""

from .schemas import (
    BlockDomainEstimate,
    BlockDomainFraction,
    BlockEstimate,
    BlockKrigingInput,
    BlockKrigingMetadata,
    BlockModelConfig,
    BlockModelMetadata,
    BlockRecord,
    DOMAIN_CONFLICT,
    DOMAIN_MIXED,
    DOMAIN_SINGLE,
    DOMAIN_UNASSIGNED,
    GEO_FULL,
    GEO_TRUNCATED,
)
from .grid import (BlockGridEngine, build_rotation_matrix, global_to_local,
                   local_to_global)
from .subblocking import (SubBlockingEngine, SubBlockValidationReport,
                          active_leaf_blocks, adjacent_domain_change_refine,
                          boundary_refine_one_level, leaf_volume_audit,
                          mark_leaf_activity, subdivide_block,
                          validate_subblocks)
from .domain_coding import (DomainCodingEngine, GeoClassificationGrid,
                            MeshCheckReport, check_closed_mesh,
                            classify_by_closed_meshes,
                            classify_by_regular_grid)
from .volume_fraction import (FractionConfig, FractionResult,
                              VolumeFractionEngine,
                              deterministic_sample_points)
from .gempy_adapter import GemPyAdapter, GemPyAdapterReport
from .export import (blocks_to_frame, blocks_to_vtu, domain_estimates_to_frame,
                     estimates_to_frame, fractions_to_frame,
                     metadata_to_frame, save_block_kriging, save_parquet)
from .block_support import (BlockDiscretizer,
                            block_discretization_points,
                            regular_unit_points, validate_discretization,
                            SUPPORTED_RESOLUTIONS)
from .block_covariance import (block_pair_covariance, block_self_covariance,
                               block_self_average_variogram,
                               covariance_scalar,
                               point_to_block_covariance,
                               points_to_block_average_variogram)
from .block_kriging import (BlockKrigingEngine, BlockKrigingStats,
                            DomainBlockKrigingConfig, attach_estimate_to_block)
from .block_validation import (ElementFieldSpec, SyntheticGradeField,
                               avg_sin_2pi, block_size_comparison,
                               convergence_summary, numerical_block_average,
                               planar_interface_fraction, regression_metrics,
                               variance_metrics)

__all__ = [
    # schemas
    "BlockDomainEstimate", "BlockDomainFraction", "BlockEstimate",
    "BlockKrigingInput", "BlockKrigingMetadata", "BlockModelConfig",
    "BlockModelMetadata", "BlockRecord",
    "DOMAIN_CONFLICT", "DOMAIN_MIXED", "DOMAIN_SINGLE", "DOMAIN_UNASSIGNED",
    "GEO_FULL", "GEO_TRUNCATED",
    # grid
    "BlockGridEngine", "build_rotation_matrix", "global_to_local",
    "local_to_global",
    # subblocking
    "SubBlockingEngine", "SubBlockValidationReport",
    "active_leaf_blocks", "adjacent_domain_change_refine",
    "boundary_refine_one_level", "leaf_volume_audit", "mark_leaf_activity",
    "subdivide_block", "validate_subblocks",
    # domain coding
    "DomainCodingEngine", "GeoClassificationGrid", "MeshCheckReport",
    "check_closed_mesh", "classify_by_closed_meshes",
    "classify_by_regular_grid",
    # volume fraction
    "FractionConfig", "FractionResult", "VolumeFractionEngine",
    "deterministic_sample_points",
    # adapter / export
    "GemPyAdapter", "GemPyAdapterReport",
    "blocks_to_frame", "blocks_to_vtu", "domain_estimates_to_frame",
    "estimates_to_frame", "fractions_to_frame", "metadata_to_frame",
    "save_block_kriging", "save_parquet",
    # block support
    "BlockDiscretizer", "block_discretization_points", "regular_unit_points",
    "validate_discretization", "SUPPORTED_RESOLUTIONS",
    # block covariance
    "block_pair_covariance", "block_self_covariance",
    "block_self_average_variogram", "covariance_scalar",
    "point_to_block_covariance", "points_to_block_average_variogram",
    # block kriging
    "BlockKrigingEngine", "BlockKrigingStats", "DomainBlockKrigingConfig",
    "attach_estimate_to_block",
    # block validation
    "ElementFieldSpec", "SyntheticGradeField", "avg_sin_2pi",
    "block_size_comparison", "convergence_summary",
    "numerical_block_average", "planar_interface_fraction",
    "regression_metrics", "variance_metrics",
]
