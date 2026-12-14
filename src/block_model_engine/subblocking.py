"""GeoLab — 子块细分引擎（Phase 3G-1）。

第一版支持：
- fixed_ratio：固定比例细分（nx×ny×nz 均分父块）；
- boundary_one_level：边界块一级细分（依据体积分数混合判定或相邻块域变化）。

验证纪律：
- 子块互不重叠、完全位于父块内、体积和等于父块体积；
- block_id 唯一、parent_block_id 可追溯；
- 不允许零/负体积子块；不得为展示效果无限细分。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

import numpy as np

from .schemas import (BlockModelConfig, BlockRecord, DOMAIN_MIXED, GEO_FULL)


def subdivide_block(parent: BlockRecord, rx: int, ry: int, rz: int,
                    level: int, run_id: str) -> list[BlockRecord]:
    """固定比例细分单个父块（子块互不重叠、体积守恒）。"""
    if rx < 1 or ry < 1 or rz < 1:
        raise ValueError("细分比例必须 ≥1")
    sx = parent.size_x / rx
    sy = parent.size_y / ry
    sz = parent.size_z / rz
    out = []
    for a in range(rx):
        for b in range(ry):
            for c in range(rz):
                out.append(BlockRecord(
                    block_id=f"{parent.block_id}-S{a}{b}{c}",
                    parent_block_id=parent.block_id,
                    block_model_id=parent.block_model_id,
                    level=level, i=parent.i, j=parent.j, k=parent.k,
                    local_x=parent.local_x + a * sx,
                    local_y=parent.local_y + b * sy,
                    local_z=parent.local_z + c * sz,
                    centroid_x=parent.centroid_x + (a + 0.5) * sx - parent.size_x / 2,
                    centroid_y=parent.centroid_y + (b + 0.5) * sy - parent.size_y / 2,
                    centroid_z=parent.centroid_z + (c + 0.5) * sz - parent.size_z / 2,
                    size_x=sx, size_y=sy, size_z=sz,
                    block_volume=sx * sy * sz,
                    center_domain_id=None, dominant_domain_id=None,
                    domain_status="UNASSIGNED",
                    geometry_status=GEO_FULL,
                    run_id=run_id, model_version=parent.model_version))
    return out


def boundary_refine_one_level(parents: Sequence[BlockRecord],
                              fractions_by_block: dict[str, dict[str, float]],
                              mixed_threshold: float = 0.02,
                              rx: int = 2, ry: int = 2, rz: int = 2,
                              run_id: str = ""
                              ) -> tuple[list[BlockRecord], list[str]]:
    """边界块一级细分（依据体积分数混合判定）。

    混合判定：块内最大域体积占比 < (1 − mixed_threshold) 且存在
    至少两个非 UNASSIGNED 域 → 判定为地质边界块，细分一级（rx×ry×rz）。

    返回 (子块列表, 被细分的父块 block_id 列表)。
    """
    subs: list[BlockRecord] = []
    refined: list[str] = []
    for p in parents:
        frac = fractions_by_block.get(p.block_id, {})
        real = {d: v for d, v in frac.items()
                if d not in ("UNASSIGNED", "DOMAIN_CONFLICT") and v > 0}
        if len(real) < 2:
            continue
        dominant = max(real.values())
        if dominant < (1.0 - mixed_threshold):
            subs.extend(subdivide_block(p, rx, ry, rz, level=1, run_id=run_id))
            refined.append(p.block_id)
    return subs, refined


def adjacent_domain_change_refine(parents: Sequence[BlockRecord],
                                  blocks_by_index: dict[tuple[int, int, int], str],
                                  run_id: str = ""
                                  ) -> tuple[list[BlockRecord], list[str]]:
    """依据相邻块体域变化识别边界块并细分一级（i/j/k 邻接六邻域）。

    相邻父块 dominant 域不同 → 视为地质边界，细分一级。
    """
    subs: list[BlockRecord] = []
    refined: list[str] = []
    for p in parents:
        dom = p.dominant_domain_id
        if dom is None:
            continue
        for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0),
                           (0, 0, 1), (0, 0, -1)):
            nb = blocks_by_index.get((p.i + di, p.j + dj, p.k + dk))
            if nb is not None and nb != dom:
                subs.extend(subdivide_block(p, 2, 2, 2, level=1, run_id=run_id))
                refined.append(p.block_id)
                break
    return subs, refined


@dataclass
class SubBlockValidationReport:
    n_sub_blocks: int = 0
    n_parents_with_subs: int = 0
    overlap_pairs: list[tuple[str, str]] = None
    outside_parent: list[str] = None
    volume_mismatch: list[dict] = None
    duplicate_ids: list[str] = None
    zero_or_negative_volume: list[str] = None

    def __post_init__(self):
        for k in ("overlap_pairs", "outside_parent", "volume_mismatch",
                  "duplicate_ids", "zero_or_negative_volume"):
            if getattr(self, k) is None:
                setattr(self, k, [])

    @property
    def is_valid(self) -> bool:
        return not (self.overlap_pairs or self.outside_parent
                    or self.volume_mismatch or self.duplicate_ids
                    or self.zero_or_negative_volume)


def validate_subblocks(parents: Sequence[BlockRecord],
                       subs: Sequence[BlockRecord],
                       tol: float = 1e-9) -> SubBlockValidationReport:
    """子块几何验证：重叠、越界、体积守恒、ID 唯一、零/负体积。"""
    rep = SubBlockValidationReport(n_sub_blocks=len(subs))
    by_parent: dict[str, list[BlockRecord]] = {}
    for s in subs:
        by_parent.setdefault(s.parent_block_id or "", []).append(s)
    rep.n_parents_with_subs = len(by_parent)

    parent_by_id = {p.block_id: p for p in parents}
    seen_ids: set[str] = set()
    for s in subs:
        if s.block_id in seen_ids:
            rep.duplicate_ids.append(s.block_id)
        seen_ids.add(s.block_id)
        if s.block_volume <= 0:
            rep.zero_or_negative_volume.append(s.block_id)
        par = parent_by_id.get(s.parent_block_id or "")
        if par is None:
            rep.outside_parent.append(s.block_id)
            continue
        # 完全位于父块内（局部坐标轴对齐比较）
        if (s.local_x < par.local_x - tol or s.local_y < par.local_y - tol
                or s.local_z < par.local_z - tol
                or s.local_x + s.size_x > par.local_x + par.size_x + tol
                or s.local_y + s.size_y > par.local_y + par.size_y + tol
                or s.local_z + s.size_z > par.local_z + par.size_z + tol):
            rep.outside_parent.append(s.block_id)
    # 体积守恒（按父块聚合）
    for pid, group in by_parent.items():
        par = parent_by_id.get(pid)
        if par is None:
            continue
        vol_sum = sum(s.block_volume for s in group)
        if not math.isclose(vol_sum, par.block_volume, rel_tol=1e-9, abs_tol=1e-9):
            rep.volume_mismatch.append(
                {"parent": pid, "sum_sub_volume": vol_sum,
                 "parent_volume": par.block_volume})
    # 重叠检测（同父块内两两比较，轴对齐盒相交且体积交集>0）
    for pid, group in by_parent.items():
        n = len(group)
        for a in range(n):
            for b in range(a + 1, n):
                sa, sb = group[a], group[b]
                ix = (min(sa.local_x + sa.size_x, sb.local_x + sb.size_x)
                      - max(sa.local_x, sb.local_x))
                iy = (min(sa.local_y + sa.size_y, sb.local_y + sb.size_y)
                      - max(sa.local_y, sb.local_y))
                iz = (min(sa.local_z + sa.size_z, sb.local_z + sb.size_z)
                      - max(sa.local_z, sb.local_z))
                if ix > tol and iy > tol and iz > tol:
                    rep.overlap_pairs.append((sa.block_id, sb.block_id))
    return rep


class SubBlockingEngine:
    """子块细分引擎（固定比例 / 边界一级细分）。"""

    def __init__(self, config: BlockModelConfig):
        self.config = config

    def fixed_ratio(self, parents: Sequence[BlockRecord],
                    run_id: str) -> list[BlockRecord]:
        """全部父块固定比例细分。"""
        rx, ry, rz = (self.config.fixed_ratio_x, self.config.fixed_ratio_y,
                      self.config.fixed_ratio_z)
        # 最小子块尺寸检查
        sx = self.config.parent_block_size_x / rx
        sy = self.config.parent_block_size_y / ry
        sz = self.config.parent_block_size_z / rz
        if min(sx, sy, sz) < self.config.min_subblock_size - 1e-12:
            raise ValueError(
                f"子块尺寸 ({sx:.3f},{sy:.3f},{sz:.3f}) 小于最小子块尺寸 "
                f"{self.config.min_subblock_size}")
        subs = []
        for p in parents:
            subs.extend(subdivide_block(p, rx, ry, rz, level=1, run_id=run_id))
        return subs

    def boundary_one_level(self, parents: Sequence[BlockRecord],
                           fractions_by_block: dict[str, dict[str, float]],
                           run_id: str) -> tuple[list[BlockRecord], list[str]]:
        """边界块一级细分（体积分数混合判定）。"""
        subs, refined = boundary_refine_one_level(
            parents, fractions_by_block,
            rx=2, ry=2, rz=2, run_id=run_id)
        return subs, refined

    def max_level_guard(self, level: int) -> None:
        if level > self.config.max_subdivision_level:
            raise ValueError(
                f"细分层级 {level} 超过 max_subdivision_level="
                f"{self.config.max_subdivision_level}")
