"""GeoLab — 三维局部搜索椭球与邻域搜索（Phase 3F-2）。

实现：
- 各向异性搜索椭球（主轴系与变异函数主方向一致，见 direction_convention）；
- scipy.spatial.cKDTree 在变换后空间做球搜索（禁止 N×N 距离矩阵）；
- estimation_domain_id 域隔离（不跨估值域搜索）；
- 每孔最大样品数限制；
- 八分区方向搜索（避免样品集中于单一方位）；
- 样品数不足 → INSUFFICIENT_NEIGHBORS（不允许全域平均替代）。

纪律：
- 搜索椭球与变异函数主方向必须同源（同一 azplunge 定义）；
- 真实项目参数不得硬编码。
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np
from scipy.spatial import cKDTree

from .direction_convention import build_anisotropy_transform
from .schemas import NeighborhoodConfig, NeighborhoodResult


def _octant(p: np.ndarray) -> int:
    """三维八分区编号（主轴系投影象限，0..7）。"""
    x, y, z = p
    return int(x >= 0) | (int(y >= 0) << 1) | (int(z >= 0) << 2)


class NeighborhoodSearch:
    """按域隔离的三维局部邻域搜索引擎（生产接口候选）。"""

    def __init__(self, points: np.ndarray, hole_ids: Sequence[str],
                 domain_ids: Sequence[str], config: NeighborhoodConfig,
                 seed: int = 42):
        config.validate()
        self.config = config
        p = np.asarray(points, dtype=float)
        if p.ndim != 2 or p.shape[1] != 3:
            raise ValueError("points 须为 (N,3)")
        n = p.shape[0]
        self.points = p
        self.hole_ids = np.asarray(hole_ids, dtype=object)
        self.domain_ids = np.asarray(domain_ids, dtype=object)
        if len(self.hole_ids) != n or len(self.domain_ids) != n:
            raise ValueError("hole_ids/domain_ids 长度须与 points 一致")
        if not np.all(np.isfinite(p)):
            raise ValueError("坐标含非有限值，禁止搜索")
        # 各向异性变换（主轴系 + 缩放）；搜索半径 1.0 → 椭球边界
        self.transform = build_anisotropy_transform(
            config.major_range, config.semi_major_range, config.minor_range,
            config.major_azimuth_deg, config.major_plunge_deg)
        self.transformed = (self.transform @ p.T).T
        self._trees: dict[str, cKDTree] = {}
        self._domain_masks: dict[str, np.ndarray] = {}
        for dom in np.unique(self.domain_ids):
            mask = self.domain_ids == dom
            self._trees[str(dom)] = cKDTree(self.transformed[mask])
            self._domain_masks[str(dom)] = mask
        self._rng = np.random.default_rng(seed)

    def _query_domain(self, target: np.ndarray, radius: float,
                      domain: str) -> tuple[np.ndarray, np.ndarray]:
        """变换后空间球查询，返回（域内索引, 变换距离）。"""
        tree = self._trees[domain]
        t = self.transform @ target
        local = tree.query_ball_point(t, radius)
        if not local:
            return np.array([], dtype=int), np.array([], dtype=float)
        local = np.asarray(local, dtype=int)
        dist = np.linalg.norm(tree.data[local] - t, axis=1)
        order = np.argsort(dist, kind="stable")
        return np.flatnonzero(self._domain_masks[domain])[local[order]], dist[order]

    def search(self, target: np.ndarray, domain: str,
               exclude_indices: Optional[Sequence[int]] = None) -> NeighborhoodResult:
        """对单点执行邻域搜索。

        - exclude_indices：全局索引黑名单（交叉验证留出样品用）。
        - 搜索流程：椭球内按距离升序取点 → 八分区配额 + 每孔配额择优。
        """
        res = NeighborhoodResult()
        domain_key = str(domain)
        if domain_key not in self._trees:
            res.status = "INSUFFICIENT_NEIGHBORS"
            return res
        radius = self.config.search_radius_factor * 1.0
        idx, dist = self._query_domain(target, radius, domain_key)
        if exclude_indices is not None:
            keep = ~np.isin(idx, np.asarray(exclude_indices))
            idx, dist = idx[keep], dist[keep]
        if idx.size < self.config.min_points:
            res.status = "INSUFFICIENT_NEIGHBORS"
            res.indices = idx.tolist()
            res.distances = dist.tolist()
            res.hole_ids = self.hole_ids[idx].tolist()
            res.max_distance = (float(np.linalg.norm(
                target - self.points[idx[-1]])) if idx.size else None)
            return res

        # 方向分区（主轴系八分区）+ 每孔配额 + 最近优先
        chosen: list[int] = []
        hole_used: dict[str, int] = {}
        sector_used = [0] * 8
        u, v, w = _axes_from_config(self.config)
        R = np.column_stack([u, v, w])
        # 候选按变换距离升序（≈ 椭球内最近优先）
        for i in range(idx.size):
            gi = idx[i]
            hid = str(self.hole_ids[gi])
            if hole_used.get(hid, 0) >= self.config.max_samples_per_hole:
                continue
            # 目标点指向样品的向量投影到主轴系求八分区
            dvec = self.points[gi] - target
            proj = R.T @ dvec
            sec = _octant(proj)
            if sector_used[sec] >= self.config.max_per_sector:
                continue
            chosen.append(gi)
            hole_used[hid] = hole_used.get(hid, 0) + 1
            sector_used[sec] += 1
            if len(chosen) >= self.config.max_points:
                break
        # 分区配额可能使邻域不足：不足 min_points 时放宽分区约束补足
        if len(chosen) < self.config.min_points:
            chosen_set = set(chosen)
            for i in range(idx.size):
                if len(chosen) >= self.config.min_points:
                    break
                gi = idx[i]
                hid = str(self.hole_ids[gi])
                if gi in chosen_set:
                    continue
                if hole_used.get(hid, 0) >= self.config.max_samples_per_hole:
                    continue
                chosen.append(gi)
                hole_used[hid] = hole_used.get(hid, 0) + 1
                chosen_set.add(gi)

        chosen = sorted(chosen)
        res.indices = chosen
        res.distances = [float(np.linalg.norm(self.points[gi] - target))
                         for gi in chosen]
        res.hole_ids = self.hole_ids[chosen].tolist()
        for gi in chosen:
            proj = R.T @ (self.points[gi] - target)
            res.sector_counts[_octant(proj)] += 1
        res.max_distance = float(max(res.distances))
        res.status = "OK" if len(chosen) >= self.config.min_points \
            else "INSUFFICIENT_NEIGHBORS"
        return res


def _axes_from_config(config: NeighborhoodConfig):
    from .direction_convention import azplunge_to_axes
    return azplunge_to_axes(config.major_azimuth_deg, config.major_plunge_deg)
