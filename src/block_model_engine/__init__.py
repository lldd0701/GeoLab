"""GeoLab — 块体模型引擎（Phase 3G-1）。

规则块体生成、子块、地质域编码、体积占比、Parquet 数据存储与
PyVista 三维展示。本阶段不执行块体克里金、不计算资源量和金属量。
"""

from .schemas import (
    BlockDomainFraction,
    BlockKrigingInput,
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
                          boundary_refine_one_level, subdivide_block,
                          validate_subblocks)
from .domain_coding import (DomainCodingEngine, GeoClassificationGrid,
                            MeshCheckReport, check_closed_mesh,
                            classify_by_closed_meshes,
                            classify_by_regular_grid)
from .volume_fraction import (FractionConfig, FractionResult,
                              VolumeFractionEngine,
                              deterministic_sample_points)
from .gempy_adapter import GemPyAdapter, GemPyAdapterReport
from .export import (blocks_to_frame, blocks_to_vtu, fractions_to_frame,
                     metadata_to_frame, save_parquet)

__all__ = [
    "BlockDomainFraction", "BlockKrigingInput", "BlockModelConfig",
    "BlockModelMetadata", "BlockRecord",
    "DOMAIN_CONFLICT", "DOMAIN_MIXED", "DOMAIN_SINGLE", "DOMAIN_UNASSIGNED",
    "GEO_FULL", "GEO_TRUNCATED",
    "BlockGridEngine", "build_rotation_matrix", "global_to_local",
    "local_to_global",
    "SubBlockingEngine", "SubBlockValidationReport",
    "boundary_refine_one_level", "subdivide_block", "validate_subblocks",
    "DomainCodingEngine", "GeoClassificationGrid", "MeshCheckReport",
    "check_closed_mesh", "classify_by_closed_meshes",
    "classify_by_regular_grid",
    "FractionConfig", "FractionResult", "VolumeFractionEngine",
    "deterministic_sample_points",
    "GemPyAdapter", "GemPyAdapterReport",
    "blocks_to_frame", "blocks_to_vtu", "fractions_to_frame",
    "metadata_to_frame", "save_parquet",
]
