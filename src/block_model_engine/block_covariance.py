"""GeoLab — 点-块 / 块-块平均协方差（Phase 3G-2）。

核心定义（C(h) = sill − γ(h)，其中 sill = var + nugget）：
- γ(0) = 0（GSTools 约定，与 Phase 3F-2 一致）⇒ C(0) = sill；
- C(h>0) = var·cor(h)（块金不进入非重合点对）。

Nugget 纪律（禁止把离散点矩阵对角项重复计入连续块体协方差）：
- 块内平均协方差 C̄(V,V) = (1/N²)ΣΣ C(uᵢ,uⱼ)：块金仅经重合点对
  （i=j 的对角项）进入，离散极限为 nugget/N + 平均结构化协方差，
  这正是连续块体协方差的正确近似；禁止再额外叠加整份块金。
- 点-块平均协方差 C̄(p,V) = (1/N)Σ C(p,uⱼ)：p 与某个离散点重合时
  该对贡献 sill（块金计入一次）；p 在块内但不与离散点重合时
  C̄(p,V) 不含块金（h>0），其变差函数侧 γ̄(p,V) 含整份块金。
- 块金占比随分辨率变化的收敛性由上述公式自动保证（nugget/N → 0）。

性能纪律（本机 i7-1165G7 / 16GB / 无 GPU）：
- 距离矩阵分块计算（chunk），不构造 N×N×3 无上限数组；
- 离散分辨率 16³ 时矩阵按行块流式计算。
"""

from __future__ import annotations

import numpy as np

from kriging_engine.ordinary import anisotropic_distances

_EPS_DIST = 1e-12


def covariance_scalar(model, d) -> np.ndarray:
    """C(h) = sill − γ(h)（d 为标量或数组）。

    GSTools 约定 γ(0) = nugget（非 0），因此 d=0 显式置零：
    C(0) = sill（块金只计一次），C(h>0) = var·cor(h)。
    """
    d = np.asarray(d, dtype=float)
    scalar = d.ndim == 0
    if scalar:
        d = d.reshape(1)
    gam = np.asarray(model.variogram(d), dtype=float).reshape(d.shape)
    gam[d <= _EPS_DIST] = 0.0
    out = (model.var + model.nugget) - gam
    return out[0] if scalar else out


def _distance_matrix(model, A: np.ndarray, B: np.ndarray,
                     chunk: int) -> np.ndarray:
    """分块各向异性距离矩阵（isometrize 向量化，避免 N×N×3 数组）。"""
    nA, nB = A.shape[0], B.shape[0]
    out = np.empty((nA, nB), dtype=float)
    for i0 in range(0, nA, chunk):
        i1 = min(i0 + chunk, nA)
        delta = A[i0:i1, None, :] - B[None, :, :]          # (r,m,3)
        iso = model.isometrize(delta.transpose(2, 0, 1).reshape(3, -1))
        out[i0:i1] = np.linalg.norm(iso, axis=0).reshape(i1 - i0, nB)
    return out


def _cov_matrix(model, A: np.ndarray, B: np.ndarray,
                chunk: int = 256) -> np.ndarray:
    """分块协方差矩阵 C(Aᵢ,Bⱼ)（向量化 variogram；d=0 → sill）。"""
    d = _distance_matrix(model, A, B, chunk)
    gam = model.variogram(d)
    gam[d <= _EPS_DIST] = 0.0
    return (model.var + model.nugget) - gam


def _variogram_matrix(model, A: np.ndarray, B: np.ndarray,
                      chunk: int = 256) -> np.ndarray:
    """分块半变差矩阵 γ(Aᵢ,Bⱼ)（d=0 显式置零，γ(0)=0 约定）。"""
    d = _distance_matrix(model, A, B, chunk)
    gam = model.variogram(d)
    gam[d <= _EPS_DIST] = 0.0
    return gam


def block_self_covariance(model, pts: np.ndarray, chunk: int = 256) -> float:
    """块内平均协方差 C̄(V,V) = (1/N²)ΣΣ C(uᵢ,uⱼ)（nugget/N 自动收敛）。"""
    pts = np.asarray(pts, dtype=float)
    if pts.shape[0] == 0:
        raise ValueError("离散点集为空")
    m = _cov_matrix(model, pts, pts, chunk)
    return float(m.mean())


def block_pair_covariance(model, pts_a: np.ndarray, pts_b: np.ndarray,
                          chunk: int = 256) -> float:
    """两块平均协方差 C̄(A,B) = (1/(N₁N₂))ΣΣ C(uᵢ,vⱼ)。"""
    m = _cov_matrix(model, np.asarray(pts_a, dtype=float),
                    np.asarray(pts_b, dtype=float), chunk)
    return float(m.mean())


def point_to_block_covariance(model, p: np.ndarray, pts: np.ndarray,
                              chunk: int = 512) -> float:
    """点-块平均协方差 C̄(p,V) = (1/N)Σ C(p,uⱼ)（重合点块金计一次）。"""
    p = np.asarray(p, dtype=float).reshape(1, 3)
    pts = np.asarray(pts, dtype=float)
    m = _cov_matrix(model, p, pts, chunk)
    return float(m.mean())


def points_to_block_average_variogram(model, points: np.ndarray,
                                      pts: np.ndarray,
                                      chunk: int = 256) -> np.ndarray:
    """样品点-块平均半变差 γ̄(pᵢ,V) = (1/N)Σ γ(pᵢ,uⱼ)（OK 右端 k₀ 用）。

    pᵢ 与离散点重合时该项 γ=0（块金只计非重合项一次），
    即块金贡献 = nugget·(1−m/N)，m 为重合点数 —— 连续极限正确。
    """
    points = np.asarray(points, dtype=float)
    pts = np.asarray(pts, dtype=float)
    m = _variogram_matrix(model, points, pts, chunk)
    return m.mean(axis=1)


def block_self_average_variogram(model, pts: np.ndarray,
                                 chunk: int = 256) -> float:
    """块内平均半变差 γ̄(V,V) = (1/N²)ΣΣ γ(uᵢ,uⱼ)（对角 γ=0 自动）。

    用于块体克里金方差 σ² = λ·k₀ + μ − γ̄(V,V)；
    含块金项 nugget·(1−1/N)，分辨率收敛极限为整份块金。
    """
    m = _variogram_matrix(model, np.asarray(pts, dtype=float),
                          np.asarray(pts, dtype=float), chunk)
    return float(m.mean())


def covariance_consistency_check(model, pts: np.ndarray,
                                 chunk: int = 256) -> dict:
    """协方差一致性诊断：对称性、C(0)=sill、块金占比项、与点协方差对照。"""
    pts = np.asarray(pts, dtype=float)
    n = pts.shape[0]
    m = _cov_matrix(model, pts, pts, chunk)
    diag = np.diag(m).copy()
    off = m.copy()
    np.fill_diagonal(off, np.nan)
    return {
        "n_points": n,
        "mean_diag": float(diag.mean()),
        "expected_sill": float(model.var + model.nugget),
        "mean_offdiag": float(np.nanmean(off)),
        "nugget_per_n": float(model.nugget / n),
        "block_self_cov": float(m.mean()),
        "symmetric": bool(np.allclose(m, m.T, atol=1e-12)),
    }


def point_covariance_pair(model, p: np.ndarray, q: np.ndarray) -> float:
    """两点协方差 C(p,q)（与 kriging_engine 距离语义一致，供对照测试）。"""
    d = anisotropic_distances(model, np.asarray(q, dtype=float).reshape(1, 3),
                              np.asarray(p, dtype=float).reshape(3,))
    return float(covariance_scalar(model, d)[0])
