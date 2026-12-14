"""GeoLab — 品位描述统计与分位数（支持长度加权）。

约定：
- 有效样品长度 = 样品区间长度（from_depth → to_depth）。
- 加权分位数：按品位排序后对权重线性插值。
- 偏度/峰度采用 pandas 定义（Fisher-Pearson 修正）。
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np
import pandas as pd


def weighted_quantile(values: Sequence[float], weights: Sequence[float],
                      q: float) -> float:
    """加权分位数（Hazelton-Ferreira 定义：累计权重减去半权重后线性插值）。

    等权时与 numpy.median 一致；权重为样品长度时即为长度加权分位数。
    """
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    if v.size == 0 or w.sum() <= 0:
        return float("nan")
    order = np.argsort(v)
    v = v[order]
    w = w[order]
    cw = (np.cumsum(w) - 0.5 * w) / w.sum()
    return float(np.interp(q, cw, v))


def describe(values: Sequence[float],
             lengths: Optional[Sequence[float]] = None) -> dict:
    """描述统计（可选按长度加权）。

    返回：n、total_length、min、max、mean、median、std、cv、p10…p99、skewness、
    kurtosis，以及 weighted 标记。
    """
    v = np.asarray(values, dtype=float)
    n = int(v.size)
    if n == 0:
        return {"n": 0, "error": "empty"}
    w = np.ones(n) if lengths is None else np.asarray(lengths, dtype=float)
    if w.shape != v.shape:
        raise ValueError("lengths 与 values 长度不一致")

    mean = float(np.average(v, weights=w))
    var = float(np.average((v - mean) ** 2, weights=w))
    std = float(np.sqrt(var))
    cv = (std / mean) if mean else float("nan")

    percentiles = {}
    for p in (10, 25, 50, 75, 90, 95, 99):
        percentiles[f"p{p}"] = weighted_quantile(v, w, p / 100.0)

    series = pd.Series(v)
    return {
        "n": n,
        "total_length": float(np.sum(w)),
        "min": float(v.min()),
        "max": float(v.max()),
        "mean": mean,
        "median": float(percentiles["p50"]),
        "std": std,
        "cv": cv,
        **percentiles,
        "skewness": float(series.skew()),
        "kurtosis": float(series.kurt()),
        "weighted": lengths is not None,
    }


def histogram(values: Sequence[float],
              lengths: Optional[Sequence[float]] = None,
              bins: int | str = "auto") -> dict:
    """直方图（按长度加权频数）。

    注意：加权数据不支持 numpy 自动估计 bin 数，加权时默认 10 个 bin。
    """
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return {"error": "empty"}
    w = None if lengths is None else np.asarray(lengths, dtype=float)
    if w is not None and bins == "auto":
        bins = 10
    counts, edges = np.histogram(v, bins=bins, weights=w)
    centers = (edges[:-1] + edges[1:]) / 2.0
    return {"counts": counts.tolist(), "edges": edges.tolist(),
            "centers": centers.tolist(), "bins": len(counts)}


def cumulative_frequency(values: Sequence[float],
                         lengths: Optional[Sequence[float]] = None,
                         ascending: bool = True) -> dict:
    """累积频率曲线数据（支持绘图）。ascending=True 为升序 CDF。"""
    v = np.asarray(values, dtype=float)
    w = np.ones(v.size) if lengths is None else np.asarray(lengths, dtype=float)
    order = np.argsort(v)
    v, w = v[order], w[order]
    if not ascending:
        v, w = v[::-1], w[::-1]
    cw = np.cumsum(w) / np.sum(w)
    return {"values": v.tolist(), "cum_freq": cw.tolist()}
