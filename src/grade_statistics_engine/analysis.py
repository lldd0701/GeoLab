"""GeoLab — 多元素相关性与空间去丛集接口。"""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
import pandas as pd


def correlation_matrix(records: Mapping[str, Sequence[float]],
                       method: str = "pearson") -> pd.DataFrame:
    """多元素相关性。records: {analyte: [value, ...]}（同一位置对齐）。"""
    df = pd.DataFrame({k: np.asarray(v, dtype=float) for k, v in records.items()})
    return df.corr(method=method)


class DeclusteringInterface:
    """空间去丛集接口（预留）。

    本阶段不实现任何去丛集算法；后续地质统计阶段实现（如单元去丛集、多边形法）。
    """

    def decluster_weights(self, *args, **kwargs) -> None:
        raise NotImplementedError(
            "空间去丛集在后续地质统计阶段实现（Phase 3E 仅预留接口）"
        )
