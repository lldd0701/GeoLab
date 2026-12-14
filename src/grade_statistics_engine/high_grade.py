"""GeoLab — 特高品位分析与截顶敏感性（分析用，严禁默认自动截顶）。"""

from __future__ import annotations

import math
from typing import Optional, Sequence

import numpy as np


def detect_high_grades(values: Sequence[float], threshold_percentile: float = 97.5) -> dict:
    """基于分位数识别异常高品位点（仅标记，不截顶、不剔除）。"""
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return {"error": "empty"}
    cutoff = float(np.percentile(v, threshold_percentile))
    idx = np.where(v > cutoff)[0].tolist()
    return {
        "threshold_percentile": threshold_percentile,
        "cutoff": cutoff,
        "n_flagged": len(idx),
        "indices": idx,
        "values": v[idx].tolist(),
    }


def _cap_mean(values: np.ndarray, cap: float) -> float:
    return float(np.clip(values, None, cap).mean())


def capping_sensitivity(
    values: Sequence[float],
    lengths: Optional[Sequence[float]] = None,
    candidates: Sequence[float] = (99.0, 97.5, 95.0, 90.0),
) -> list[dict]:
    """截顶敏感性分析：不同分位截顶候选下的平均品位与金属量变化。

    金属量按 Σ(grade × length) 比例计算（无密度数据，仅相对变化）。
    本函数只输出分析表，不修改任何原始数据。
    """
    v = np.asarray(values, dtype=float)
    l = np.ones(v.size) if lengths is None else np.asarray(lengths, dtype=float)
    if v.size == 0:
        return []
    mean0 = float(v.mean())
    metal0 = float(np.sum(v * l))
    rows = []
    for p in candidates:
        cap = float(np.percentile(v, p))
        capped = np.clip(v, None, cap)
        mean_c = float(capped.mean())
        metal_c = float(np.sum(capped * l))
        rows.append({
            "cap_percentile": p,
            "cap_value": cap,
            "mean_before": mean0,
            "mean_after": mean_c,
            "mean_change_pct": (mean_c - mean0) / mean0 * 100.0 if mean0 else float("nan"),
            "metal_before": metal0,
            "metal_after": metal_c,
            "metal_change_pct": (metal_c - metal0) / metal0 * 100.0 if metal0 else float("nan"),
            "n_capped": int(np.sum(v > cap)),
        })
    return rows
