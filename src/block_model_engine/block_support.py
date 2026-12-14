"""GeoLab — 块体离散化支持（Phase 3G-2）。

离散化块体克里金的标准做法（Journel & Huijbregts）：
- 块体内按规则网格放置 n×n×n 个离散点（单元中心）；
- 点-块协方差 = 样品点与全部离散点协方差的平均；
- 块内平均协方差 = 全部离散点对协方差的平均；
- 支持 2³/4³/8³/16³ 离散分辨率对比（测试分辨率，不代表生产参数）。

纪律：
- 离散点在块体**局部框架**生成（与网格旋转约定一致），再经正交变换
  转世界坐标；禁止使用屏幕/渲染坐标；
- 所有离散点必须位于块体内部（含边界容差）；
- 点集确定性（不引入随机抽样）。
"""

from __future__ import annotations

import numpy as np

from .grid import global_to_local, local_to_global
from .schemas import BlockRecord

SUPPORTED_RESOLUTIONS = (2, 4, 8, 16)


def regular_unit_points(n: int) -> np.ndarray:
    """单位立方体 [0,1]³ 内 n×n×n 规则离散点（单元中心，确定性）。

    返回 (n³, 3)，坐标 (i+0.5)/n。
    """
    if n not in SUPPORTED_RESOLUTIONS:
        raise ValueError(f"离散分辨率仅支持 {SUPPORTED_RESOLUTIONS}（测试分辨率）")
    axis = (np.arange(n, dtype=float) + 0.5) / n
    xx, yy, zz = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.column_stack([xx.ravel(), yy.ravel(), zz.ravel()])


def block_discretization_points(block: BlockRecord, rot: np.ndarray,
                                origin: np.ndarray, n: int) -> np.ndarray:
    """块体内部离散点的世界坐标（(n³, 3)）。

    局部框架（模型局部坐标）内放置，经 local_to_global 转世界坐标；
    支持旋转网格与非整数倍尺寸（边界截断块）。
    """
    unit = regular_unit_points(n)
    local_min = np.array([block.local_x, block.local_y, block.local_z])
    size = np.array([block.size_x, block.size_y, block.size_z])
    q = local_min + unit * size          # (N,3) 模型局部坐标
    return local_to_global(q, np.asarray(origin, dtype=float), rot)


def validate_discretization(block: BlockRecord, rot: np.ndarray,
                            origin: np.ndarray, pts: np.ndarray,
                            tol: float = 1e-9) -> dict:
    """离散点几何验证：数量 = n³、全部位于块体内部（局部框架轴对齐检查）。"""
    n = round(len(pts) ** (1.0 / 3.0))
    local_min = np.array([block.local_x, block.local_y, block.local_z])
    local_max = local_min + np.array([block.size_x, block.size_y,
                                      block.size_z])
    q = global_to_local(np.asarray(pts, dtype=float),
                        np.asarray(origin, dtype=float), rot)
    inside = np.all((q >= local_min - tol) & (q <= local_max + tol), axis=1)
    return {
        "n_points": len(pts),
        "expected": n ** 3,
        "n_inside": int(inside.sum()),
        "all_inside": bool(inside.all()),
        "ok": bool(inside.all()) and len(pts) == n ** 3,
    }


class BlockDiscretizer:
    """带缓存的块体离散点生成器（相同尺寸 × 分辨率复用）。"""

    def __init__(self, rot: np.ndarray, origin: np.ndarray):
        self.rot = np.asarray(rot, dtype=float)
        self.origin = np.asarray(origin, dtype=float)
        self._unit_cache: dict[int, np.ndarray] = {}

    def unit_points(self, n: int) -> np.ndarray:
        if n not in self._unit_cache:
            self._unit_cache[n] = regular_unit_points(n)
        return self._unit_cache[n]

    def points(self, block: BlockRecord, n: int) -> np.ndarray:
        unit = self.unit_points(n)
        local_min = np.array([block.local_x, block.local_y, block.local_z])
        size = np.array([block.size_x, block.size_y, block.size_z])
        q = local_min + unit * size
        return local_to_global(q, self.origin, self.rot)
