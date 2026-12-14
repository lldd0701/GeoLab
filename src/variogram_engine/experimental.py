"""GeoLab — 实验变异函数（GSTools 1.7 函数式 API）。

支持：
- 全向（Omnidirectional）与三维方向（Directional）变异函数；
- 方向参数：方向向量或（azimuth_deg, plunge_deg）转换；
- Matheron（默认）与 Cressie-Hawkins（稳健对照）；
- 大样本随机采样（sampling_size + 固定 seed）；
- 输出每个 lag bin：lag_center / semivariance / pair_count / direction /
  estimator / domain_id / analyte。

角度约定：azimuth 自 +Y（北）顺时针（地理方位角），plunge 自水平面向下，
内部转换为 GSTools 方向单位向量：dir = (sin(az), cos(az), -sin(plunge))。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
import pandas as pd
from gstools.variogram.variogram import vario_estimate_unstructured


def azplunge_to_vector(azimuth_deg: float, plunge_deg: float) -> np.ndarray:
    """方位角/倾伏角 → 三维单位方向向量（方位自北顺时针、倾伏向下为正）。

    dir = (sin(az)·cos(pl), cos(az)·cos(pl), −sin(pl))
    """
    az = math.radians(azimuth_deg)
    pl = math.radians(plunge_deg)
    return np.array([math.sin(az) * math.cos(pl),
                     math.cos(az) * math.cos(pl),
                     -math.sin(pl)])


def _bin_edges(lag_distance: float, max_lag: float) -> np.ndarray:
    n = max(2, int(round(max_lag / lag_distance)) + 1)
    return np.linspace(0.0, n * lag_distance, n + 1)


@dataclass
class VariogramConfig:
    lag_distance: float
    max_lag: float
    estimator: str = "matheron"          # matheron | cressie
    azimuth_deg: Optional[float] = None  # None=全向
    plunge_deg: float = 0.0
    angles_tol_deg: float = 22.5
    bandwidth: Optional[float] = None
    sampling_size: Optional[int] = None
    seed: int = 42


def compute_experimental_variogram(
    points: np.ndarray,
    values: np.ndarray,
    config: VariogramConfig,
    *,
    direction_label: str = "omnidirectional",
    domain_id: str = "ALL",
    analyte: str = "",
) -> pd.DataFrame:
    """计算单个实验变异函数，返回逐 bin 结果表。"""
    p = np.asarray(points, dtype=float)
    v = np.asarray(values, dtype=float)
    if p.ndim != 2 or p.shape[1] != 3 or p.shape[0] != v.shape[0]:
        raise ValueError("points 须为 (N,3) 且与 values 同长度")
    if not np.all(np.isfinite(p)) or not np.all(np.isfinite(v)):
        raise ValueError("坐标或品位含缺失值/非有限值，阻止计算")
    if p.shape[0] < 2:
        raise ValueError("样品数不足（n<2），无法计算变异函数")
    bins = _bin_edges(config.lag_distance, config.max_lag)
    kw = dict(bin_edges=bins, estimator=config.estimator,
              sampling_size=config.sampling_size,
              sampling_seed=config.seed, return_counts=True)
    if config.azimuth_deg is not None:
        kw["direction"] = azplunge_to_vector(config.azimuth_deg,
                                             config.plunge_deg)
        kw["angles_tol"] = math.radians(config.angles_tol_deg)
        kw["bandwidth"] = config.bandwidth
    centers, gamma, counts = vario_estimate_unstructured(p.T, v, **kw)
    return pd.DataFrame({
        "lag_center": centers,
        "semivariance": gamma,
        "pair_count": counts,
        "direction": direction_label,
        "estimator": config.estimator,
        "domain_id": domain_id,
        "analyte": analyte,
    })


def compute_all_directions(
    points: np.ndarray,
    values: np.ndarray,
    base: VariogramConfig,
    directions: Sequence[tuple[Optional[float], float, str]],
    *,
    domain_id: str = "ALL",
    analyte: str = "",
) -> pd.DataFrame:
    """按多方向批量计算：directions = [(azimuth_deg|None, plunge_deg, label)]。"""
    frames = []
    for az, pl, label in directions:
        cfg = VariogramConfig(
            lag_distance=base.lag_distance, max_lag=base.max_lag,
            estimator=base.estimator, azimuth_deg=az, plunge_deg=pl,
            angles_tol_deg=base.angles_tol_deg, bandwidth=base.bandwidth,
            sampling_size=base.sampling_size, seed=base.seed)
        frames.append(compute_experimental_variogram(
            points, values, cfg, direction_label=label,
            domain_id=domain_id, analyte=analyte))
    return pd.concat(frames, ignore_index=True)


def save_experimental(frame: pd.DataFrame, out_dir,
                      run_id: str, tag: str = "") -> dict:
    from pathlib import Path
    out = Path(out_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    p_parquet = out / f"experimental_variogram{tag}.parquet"
    p_csv = out / f"experimental_variogram{tag}.csv"
    frame.to_parquet(p_parquet, index=False)
    frame.to_csv(p_csv, index=False, encoding="utf-8-sig")
    return {"parquet": p_parquet, "csv": p_csv}
