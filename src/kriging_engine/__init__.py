"""GeoLab — 克里金引擎（Kriging Engine，Phase 3F-2）。

三维普通克里金：局部邻域搜索 + 共享 GSTools CovModel + OK 矩阵求解。
"""

from .batch import BatchStats, KrigingEngine, predictions_to_frame  # noqa: F401
from .covmodel import build_covmodel, model_summary  # noqa: F401
from .ordinary import (  # noqa: F401
    anisotropic_distances,
    duplicate_coordinate_diagnosis,
    estimate_point,
    pairwise_anisotropic_distances,
    solve_ok_system,
)
from .schemas import (  # noqa: F401
    CrossValidationResult,
    KrigingInput,
    KrigingModelConfig,
    KrigingPrediction,
    KrigingRunMetadata,
)
