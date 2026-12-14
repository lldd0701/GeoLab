"""GeoLab — 验证与交叉验证（Validation，Phase 3F-2）。"""

from .cross_validation import (  # noqa: F401
    leave_one_composite_out,
    leave_one_hole_out,
    spatial_block_cv,
)
from .metrics import by_group_metrics, compute_metrics  # noqa: F401
