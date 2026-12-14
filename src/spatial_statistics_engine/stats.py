"""GeoLab — 三维空间分布统计。

功能：XYZ 统计、最近邻距离、成对距离统计、钻孔间距、域空间密度、
搜索距离配对数量、最近邻空间聚集指数。

性能：全部基于 scipy.spatial.cKDTree（KD 树）或分箱统计，
不构造全数据集 N×N 距离矩阵。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree


def xyz_summary(points: np.ndarray) -> dict:
    """(N,3) 点集的空间范围与质心统计。"""
    p = np.asarray(points, dtype=float)
    if p.ndim != 2 or p.shape[1] != 3 or p.shape[0] == 0:
        return {"n": int(p.shape[0]), "error": "invalid input"}
    return {
        "n": int(p.shape[0]),
        "x_min": float(p[:, 0].min()), "x_max": float(p[:, 0].max()),
        "y_min": float(p[:, 1].min()), "y_max": float(p[:, 1].max()),
        "z_min": float(p[:, 2].min()), "z_max": float(p[:, 2].max()),
        "x_mean": float(p[:, 0].mean()),
        "y_mean": float(p[:, 1].mean()),
        "z_mean": float(p[:, 2].mean()),
        "bbox_volume": float(np.prod(p.max(axis=0) - p.min(axis=0))),
    }


def nearest_neighbour_distances(points: np.ndarray) -> np.ndarray:
    """每点到最近邻的三维欧氏距离（cKDTree）。"""
    p = np.asarray(points, dtype=float)
    if p.shape[0] < 2:
        return np.full(p.shape[0], np.nan)
    tree = cKDTree(p)
    dist, _ = tree.query(p, k=2)
    return dist[:, 1]


def nn_statistics(points: np.ndarray) -> dict:
    """最近邻距离统计 + 最近邻指数（Poisson 期望 = 1/(2*sqrt(n/V))）。"""
    p = np.asarray(points, dtype=float)
    n = p.shape[0]
    if n < 2:
        return {"n": n, "error": "insufficient points"}
    d = nearest_neighbour_distances(p)
    summ = xyz_summary(p)
    vol = summ["bbox_volume"]
    if vol <= 0:
        return {"n": n, "error": "degenerate bounding box"}
    expected = 1.0 / (2.0 * math.sqrt(n / vol))
    r_index = float(np.mean(d) / expected) if expected > 0 else float("nan")
    return {
        "n": n,
        "nn_mean": float(np.mean(d)),
        "nn_median": float(np.median(d)),
        "nn_min": float(np.min(d)),
        "nn_max": float(np.max(d)),
        "nn_std": float(np.std(d)),
        "poisson_expected": expected,
        "nn_index": r_index,  # <1 聚集，≈1 随机，>1 均匀
        "bbox_volume": vol,
    }


def pair_distance_stats(points: np.ndarray,
                        max_distance: Optional[float] = None,
                        sampling_size: Optional[int] = None,
                        seed: int = 42) -> dict:
    """成对距离统计（在最大距离内采样配对，避免全 N×N）。"""
    p = np.asarray(points, dtype=float)
    n = p.shape[0]
    if n < 2:
        return {"n": n, "error": "insufficient points"}
    rng = np.random.default_rng(seed)
    if sampling_size is not None and sampling_size > 0:
        idx = rng.choice(n, size=min(sampling_size, n), replace=False)
        p = p[idx]
    tree = cKDTree(p)
    max_d = max_distance if max_distance else float(
        np.percentile(tree.query(p, k=min(n, 16))[0][:, -1], 90))
    pairs = tree.query_pairs(max_d, output_type="ndarray")
    if pairs.shape[0] == 0:
        return {"n": n, "n_pairs": 0}
    d = np.linalg.norm(p[pairs[:, 0]] - p[pairs[:, 1]], axis=1)
    return {
        "n": n,
        "n_pairs": int(d.size),
        "pair_mean": float(np.mean(d)),
        "pair_median": float(np.median(d)),
        "pair_min": float(np.min(d)),
        "pair_max": float(np.max(d)),
        "pair_std": float(np.std(d)),
        "max_distance_used": max_d,
        "sampling_size": sampling_size,
        "seed": seed,
    }


def search_distance_pair_counts(points: np.ndarray,
                                radii: Sequence[float]) -> list[dict]:
    """多个搜索距离下的配对数量统计（cKDTree.count_neighbors）。"""
    p = np.asarray(points, dtype=float)
    tree = cKDTree(p)
    rows = []
    for r in radii:
        pairs = tree.count_neighbors(tree, r)
        pairs = (pairs - p.shape[0]) / 2  # 去掉自配对
        rows.append({"radius": float(r),
                     "pair_count": int(pairs),
                     "pairs_per_sample": float(pairs / max(p.shape[0], 1))})
    return rows


def hole_spacing(points: np.ndarray, hole_ids: Sequence[str]) -> pd.DataFrame:
    """钻孔间距统计：以每孔所有样品点质心代表孔位，计算最近钻孔间距。"""
    df = pd.DataFrame({"hole_id": list(hole_ids)})
    pos = np.asarray(points, dtype=float)
    if pos.shape[0] == 0 or df.empty:
        return pd.DataFrame(columns=["hole_id", "cx", "cy", "cz",
                                     "n_samples", "nearest_hole",
                                     "nearest_distance"])
    df["cx"], df["cy"], df["cz"] = (pos[:, 0], pos[:, 1], pos[:, 2])
    g = df.groupby("hole_id").agg(n_samples=("cx", "size"),
                                  cx=("cx", "mean"), cy=("cy", "mean"),
                                  cz=("cz", "mean")).reset_index()
    if len(g) < 2:
        g["nearest_hole"] = ""
        g["nearest_distance"] = np.nan
        return g
    tree = cKDTree(g[["cx", "cy", "cz"]].to_numpy())
    dist, idx = tree.query(g[["cx", "cy", "cz"]].to_numpy(), k=2)
    g["nearest_distance"] = dist[:, 1]
    g["nearest_hole"] = [g["hole_id"].iloc[i] for i in idx[:, 1]]
    return g


def domain_density(points: np.ndarray, domain_ids: Sequence[str]) -> list[dict]:
    """各估值域的空间密度（样品数 / 包围盒体积）。"""
    p = np.asarray(points, dtype=float)
    df = pd.DataFrame({"domain_id": list(domain_ids)})
    rows = []
    for dom, sub in df.groupby("domain_id"):
        pos = p[sub.index.to_numpy()]
        s = xyz_summary(pos)
        n = s.get("n", 0)
        vol = s.get("bbox_volume", float("nan"))
        rows.append({
            "estimation_domain_id": dom,
            "n_samples": n,
            "bbox_volume": vol,
            "density_per_m3": (n / vol) if vol and vol > 0 else float("nan"),
        })
    return rows
