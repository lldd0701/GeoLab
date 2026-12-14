"""GeoLab — 克里金批量估值与运行控制（Phase 3F-2）。

- 估值点分批执行（chunk），记录每批邻域样品数与耗时；
- 估值点数量上限与取消机制（max_targets）；
- 单点估值、多点批量、规则网格、已知测试点位四条入口共用同一求解核心；
- GSTools 全局估值只作小样本对照（另行调用，不在此批处理路径）。

性能纪律（本机 i7-1165G7 / 16GB / 无 GPU）：
- 不构造全数据集 N×N 距离矩阵（邻域规模 ≤ max_points）；
- 局部邻域搜索用 cKDTree。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd

from neighborhood_engine.search import NeighborhoodSearch
from .ordinary import estimate_point
from .schemas import KrigingInput, KrigingModelConfig, KrigingPrediction


@dataclass
class BatchStats:
    n_targets: int = 0
    n_ok: int = 0
    n_insufficient: int = 0
    n_singular: int = 0
    n_failed: int = 0
    elapsed_sec: float = 0.0
    neighbor_counts: list[int] = field(default_factory=list)
    per_chunk: list[dict] = field(default_factory=list)
    cancelled: bool = False


class KrigingEngine:
    """三维普通克里金引擎：邻域搜索 + OK 求解 + 批量控制。"""

    def __init__(self, model, model_id: str, kinput: KrigingInput,
                 neighborhood_config,
                 kriging_config: KrigingModelConfig):
        self.model = model
        self.model_id = model_id
        self.kinput = kinput
        self.neighborhood = NeighborhoodSearch(
            kinput.points, kinput.hole_ids, kinput.domain_ids,
            neighborhood_config)
        self.kconfig = kriging_config

    def predict_one(self, target_id: str, target: np.ndarray,
                    domain: str,
                    exclude_indices: Optional[Sequence[int]] = None
                    ) -> KrigingPrediction:
        neigh = self.neighborhood.search(np.asarray(target, dtype=float),
                                         domain, exclude_indices)
        return estimate_point(
            self.model, self.model_id, self.kinput, neigh,
            target_id, np.asarray(target, dtype=float),
            exact_values=self.kconfig.exact_values,
            cond_err=self.kconfig.cond_err)

    def predict_many(self, target_ids: Sequence[str],
                     targets: np.ndarray,
                     domains: Sequence[str],
                     exclude_sets: Optional[Sequence[Optional[Sequence[int]]]]
                     = None,
                     chunk_size: int = 50,
                     max_targets: Optional[int] = None,
                     verbose: bool = False) -> tuple[list[KrigingPrediction],
                                                     BatchStats]:
        """多点批量估值（分批执行，记录耗时）。

        exclude_sets：与 targets 对齐的索引黑名单（交叉验证留出用）。
        max_targets：估值点数量上限（超限取消并标记 cancelled）。
        """
        t = np.asarray(targets, dtype=float)
        if t.ndim != 2 or t.shape[1] != 3:
            raise ValueError("targets 须为 (N,3)")
        n = t.shape[0]
        stats = BatchStats(n_targets=n)
        if max_targets is not None and n > max_targets:
            stats.cancelled = True
            return [], stats
        preds: list[KrigingPrediction] = []
        t0 = time.perf_counter()
        for start in range(0, n, chunk_size):
            stop = min(start + chunk_size, n)
            c0 = time.perf_counter()
            for i in range(start, stop):
                excl = (exclude_sets[i] if exclude_sets is not None
                        and exclude_sets[i] is not None else None)
                p = self.predict_one(str(target_ids[i]), t[i],
                                     str(domains[i]), excl)
                preds.append(p)
                if p.estimation_status == "OK":
                    stats.n_ok += 1
                elif p.estimation_status == "INSUFFICIENT_NEIGHBORS":
                    stats.n_insufficient += 1
                elif p.estimation_status == "SINGULAR":
                    stats.n_singular += 1
                else:
                    stats.n_failed += 1
                stats.neighbor_counts.append(p.neighbor_count)
            chunk_elapsed = time.perf_counter() - c0
            stats.per_chunk.append({
                "chunk_start": start, "chunk_stop": stop,
                "elapsed_sec": round(chunk_elapsed, 4)})
            if verbose:
                print(f"[kriging] targets {start}-{stop} "
                      f"{chunk_elapsed:.2f}s")
        stats.elapsed_sec = round(time.perf_counter() - t0, 4)
        return preds, stats

    def predict_grid(self, x_edges: Sequence[float], y_edges: Sequence[float],
                     z_edges: Sequence[float], domain: str,
                     chunk_size: int = 50,
                     max_targets: Optional[int] = None
                     ) -> tuple[list[KrigingPrediction], BatchStats]:
        """规则网格点位估值（网格节点为估值目标，非块体中心）。"""
        xs = np.asarray(x_edges, dtype=float)
        ys = np.asarray(y_edges, dtype=float)
        zs = np.asarray(z_edges, dtype=float)
        ids, targets = [], []
        for k, z in enumerate(zs):
            for j, y in enumerate(ys):
                for i, x in enumerate(xs):
                    ids.append(f"grid-{i}-{j}-{k}")
                    targets.append([x, y, z])
        if not targets:
            return [], BatchStats()
        return self.predict_many(ids, np.asarray(targets),
                                 [domain] * len(targets),
                                 chunk_size=chunk_size,
                                 max_targets=max_targets)


def predictions_to_frame(preds: Sequence[KrigingPrediction]) -> pd.DataFrame:
    rows = []
    for p in preds:
        d = p.to_dict()
        d["neighbor_ids"] = ",".join(d["neighbor_ids"])
        d["weights"] = [round(w, 6) for w in d["weights"]]
        rows.append(d)
    return pd.DataFrame(rows)
