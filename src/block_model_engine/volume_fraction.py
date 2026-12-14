"""GeoLab — 体积占比引擎（Phase 3G-1）。

方法：块体按确定性规则网格生成内部采样点（2×2×2 / 4×4×4 / 8×8×8，
为测试分辨率，不代表生产参数），逐点地质域分类，统计各域占比。

纪律：
- 体积分数不能简单通过中心点位置替代；
- 不把不同估值域强行合并；UNASSIGNED 单独记录；
- 重叠实体不静默重复计量（hits>1 → DOMAIN_CONFLICT）；
- 各域体积分数总和 ≤1（允许明确数值容差）；
- 当前体积占比为数值近似，报告中必须注明计算方法和精度限制；
- 精确几何求交接口预留（暂不实现复杂布尔实体运算）。
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

import numpy as np

from .schemas import (BlockDomainFraction, DOMAIN_CONFLICT, DOMAIN_MIXED,
                      DOMAIN_SINGLE, DOMAIN_UNASSIGNED)


@dataclass
class FractionConfig:
    resolutions: tuple[int, ...] = (2, 4, 8)   # 每维采样点数（测试分辨率）
    default_resolution: int = 4
    sum_tolerance: float = 1e-9


@dataclass
class FractionResult:
    block_id: str
    block_volume: float
    resolution: int
    counts: dict[str, int]
    fractions: dict[str, float]                # 含 UNASSIGNED / DOMAIN_CONFLICT
    n_conflict_points: int = 0
    dominant_domain_id: Optional[str] = None
    domain_status: str = DOMAIN_UNASSIGNED

    def to_fraction_records(self, run_id: str) -> list[BlockDomainFraction]:
        out = []
        for dom, frac in self.fractions.items():
            out.append(BlockDomainFraction(
                block_id=self.block_id, domain_id=dom,
                volume_fraction=frac,
                estimated_domain_volume=frac * self.block_volume,
                sampling_method="deterministic_regular_grid",
                sampling_resolution=self.resolution, run_id=run_id))
        return out


def deterministic_sample_points(local_min: np.ndarray,
                                size: np.ndarray,
                                n_per_axis: int) -> np.ndarray:
    """确定性规则采样点（每轴 n 等分的中点），返回 (n³,3) 局部坐标。"""
    if n_per_axis < 1:
        raise ValueError("n_per_axis 必须 ≥1")
    edges = [np.linspace(local_min[d], local_min[d] + size[d],
                         n_per_axis + 1) for d in range(3)]
    mids = [(edges[d][:-1] + edges[d][1:]) / 2.0 for d in range(3)]
    grid = np.stack(np.meshgrid(*mids, indexing="ij"), axis=-1)
    return grid.reshape(-1, 3)


class VolumeFractionEngine:
    """块体地质域体积占比计算（确定性采样 + 收敛性对比）。"""

    def __init__(self, classify_fn: Callable[[np.ndarray],
                                             tuple[np.ndarray, np.ndarray]],
                 config: Optional[FractionConfig] = None):
        """classify_fn(points(N,3) 世界坐标) -> (labels(N,), hits(N,))。

        labels 为域名字符串或 None（UNASSIGNED）；hits 为命中实体数
        （>1 → DOMAIN_CONFLICT）。
        """
        self.classify_fn = classify_fn
        self.config = config or FractionConfig()

    def compute_block(self, block, resolution: Optional[int] = None,
                      run_id: str = "") -> FractionResult:
        """单块体积占比（block 须提供 local_x/y/z、size_x/y/z、
        centroid_x/y/z、block_volume）。"""
        res = resolution or self.config.default_resolution
        local_pts = deterministic_sample_points(
            np.array([block.local_x, block.local_y, block.local_z]),
            np.array([block.size_x, block.size_y, block.size_z]), res)
        # 世界坐标（块体轴对齐局部系，直接平移中心即可）
        c = np.array([block.centroid_x, block.centroid_y, block.centroid_z])
        half = np.array([block.size_x, block.size_y, block.size_z]) / 2.0
        world_pts = c + (local_pts
                         - np.array([block.local_x, block.local_y,
                                     block.local_z]) - half)
        labels, hits = self.classify_fn(world_pts)
        counts: dict[str, int] = {}
        n_conflict = 0
        for i in range(len(labels)):
            if hits[i] > 1:
                counts[DOMAIN_CONFLICT] = counts.get(DOMAIN_CONFLICT, 0) + 1
                n_conflict += 1
                continue
            key = str(labels[i]) if labels[i] is not None else DOMAIN_UNASSIGNED
            counts[key] = counts.get(key, 0) + 1
        total = float(len(labels))
        fractions = {k: v / total for k, v in counts.items()}
        return self._finalize(block, res, counts, fractions, n_conflict)

    def _finalize(self, block, res, counts, fractions,
                  n_conflict) -> FractionResult:
        real = {d: v for d, v in fractions.items()
                if d not in (DOMAIN_UNASSIGNED, DOMAIN_CONFLICT)}
        if n_conflict > 0 and real:
            status = DOMAIN_CONFLICT
        elif n_conflict > 0 and not real:
            # 全部采样点冲突（实体重叠），不静默归入任何域
            status = DOMAIN_CONFLICT
        elif len(real) == 1 and DOMAIN_UNASSIGNED not in fractions:
            status = DOMAIN_SINGLE
        elif len(real) >= 2:
            status = DOMAIN_MIXED
        elif len(real) == 1 and DOMAIN_UNASSIGNED in fractions:
            status = DOMAIN_MIXED
        else:
            status = DOMAIN_UNASSIGNED
        dominant = None
        if real:
            dominant = max(real, key=real.get)
        return FractionResult(
            block_id=block.block_id, block_volume=block.block_volume,
            resolution=res, counts=counts, fractions=fractions,
            n_conflict_points=n_conflict, dominant_domain_id=dominant,
            domain_status=status)

    def compute_blocks(self, blocks: Sequence, resolution: Optional[int] = None,
                       run_id: str = "", progress_cb=None) -> dict[str, FractionResult]:
        """批量计算（分块循环，不构造全局 N×N 结构）。"""
        out = {}
        for i, b in enumerate(blocks):
            out[b.block_id] = self.compute_block(b, resolution, run_id)
            if progress_cb:
                progress_cb(i, len(blocks))
        return out

    def convergence_analysis(self, block, run_id: str = "",
                             ) -> dict:
        """分辨率收敛性：2/4/8 分辨率占比变化。"""
        res = {}
        for r in self.config.resolutions:
            fr = self.compute_block(block, r, run_id)
            res[r] = {"fractions": fr.fractions, "status": fr.domain_status,
                      "dominant": fr.dominant_domain_id}
        # 相邻分辨率最大占比差
        keys = sorted(res)
        deltas = {}
        for a, b in zip(keys[:-1], keys[1:]):
            doms = set(res[a]["fractions"]) | set(res[b]["fractions"])
            deltas[f"{a}->{b}"] = max(
                (abs(res[a]["fractions"].get(d, 0.0)
                     - res[b]["fractions"].get(d, 0.0)) for d in doms),
                default=0.0)
        return {"by_resolution": res, "max_fraction_delta": deltas}
