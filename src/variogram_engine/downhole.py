"""GeoLab — Downhole Variogram（孔内变异函数）。

只使用同一钻孔、同一估值域内的组合样配对，按孔内测深差距（|mid_md 差|）
作为滞后距离计算半方差。**不得**把不同钻孔的空间距离混入 Downhole 配对。

估计方法：Matheron（默认）与 Cressie-Hawkins（稳健对照）。
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd


def matherson_semivariance(diff: np.ndarray) -> float:
    """Matheron：γ(h) = mean(0.5 * (z_i - z_j)^2)。"""
    if diff.size == 0:
        return float("nan")
    return float(np.mean(0.5 * diff ** 2))


def cressie_semivariance(diff: np.ndarray) -> float:
    """Cressie-Hawkins 稳健估计（无零差时）。"""
    if diff.size == 0:
        return float("nan")
    m4 = np.mean(np.abs(diff) ** 0.5)
    return float(0.5 * m4 ** 4 / (0.457 + 0.494 / diff.size))


def downhole_variogram(
    frame: pd.DataFrame,
    lag_distance: float,
    max_lag: float,
    estimator: str = "matheron",
    *,
    domain_id: Optional[str] = None,
) -> pd.DataFrame:
    """输入空间样品表（含 hole_id/mid_md/grade/estimation_domain_id）。"""
    df = frame.copy()
    if domain_id is not None:
        df = df[df["estimation_domain_id"] == domain_id]
    bins = np.arange(lag_distance, max_lag + 1e-9, lag_distance)
    rows = []
    for hole, g in df.groupby("hole_id"):
        md = g["mid_md"].to_numpy()
        grade = g["grade"].to_numpy()
        for h in bins:
            lo, hi = h - lag_distance / 2, h + lag_distance / 2
            diffs = []
            for i in range(len(md)):
                for j in range(i + 1, len(md)):
                    d = abs(md[i] - md[j])
                    if lo <= d < hi:
                        diffs.append(grade[i] - grade[j])
            if diffs:
                arr = np.asarray(diffs)
                gamma = (matherson_semivariance(arr) if estimator == "matheron"
                         else cressie_semivariance(arr))
                rows.append({"lag_center": float(h),
                             "semivariance": gamma,
                             "pair_count": int(arr.size),
                             "hole_id": str(hole),
                             "direction": "downhole",
                             "estimator": estimator,
                             "domain_id": domain_id or "ALL"})
    return pd.DataFrame(rows)


def aggregate_downhole(frame: pd.DataFrame, estimator: str = "matheron",
                       ) -> pd.DataFrame:
    """合并各孔同 bin 的配对（按配对总重加权平均半方差）。"""
    if frame.empty:
        return frame
    out = []
    for h, g in frame.groupby("lag_center"):
        if g["pair_count"].sum() == 0:
            continue
        gamma = float(np.average(g["semivariance"],
                                 weights=g["pair_count"]))
        out.append({"lag_center": h, "semivariance": gamma,
                    "pair_count": int(g["pair_count"].sum()),
                    "direction": "downhole", "estimator": estimator,
                    "domain_id": g["domain_id"].iloc[0],
                    "analyte": ""})
    return pd.DataFrame(out)
