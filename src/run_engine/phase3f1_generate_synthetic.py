"""GeoLab — Phase 3F-1 合成空间场生成器（人工构造，非真实矿床数据）。

用协方差矩阵 Cholesky 分解生成具有精确目标变差函数的多元高斯合成场
（比随机场模拟器更可控、可复现，供测试与算法验证）：

    C = σ²·ρ(h) + nugget·I，  z = L·ε,  C = L·Lᵀ

各向异性通过坐标重缩放实现：h_iso = ‖(Δx/lx, Δy/ly, Δz/lz)‖。

用途：单元测试与算法验证。严禁当作真实矿床数据。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import gstools as gs  # noqa: E402

FIX = PROJECT_ROOT / "tests" / "fixtures"
RNG_SEED = 20261214


def _spherical_rho(h: np.ndarray, a: float) -> np.ndarray:
    """球形模型相关函数 ρ(h)（各向同性距离）。"""
    x = h / a
    rho = 1.0 - 1.5 * x + 0.5 * x ** 3
    rho = np.where(h < a, rho, 0.0)
    return np.maximum(rho, 0.0)


def _gaussian_field(pos, sill, range_vec, nugget, seed):
    """按球形模型 + 各向异性变程生成高斯场（Cholesky 精确协方差）。"""
    n = pos.shape[0]
    rng = np.random.default_rng(seed)
    lx, ly, lz = range_vec
    scaled = pos / np.array([lx, ly, lz])
    # 成对各向同性距离（n=600 → 360k 元素，内存可控）
    d = np.linalg.norm(scaled[:, None, :] - scaled[None, :, :], axis=2)
    # 各向异性变程下的各向同性球形模型（range=1）
    C = sill * _spherical_rho(d, 1.0) + nugget * np.eye(n)
    L = np.linalg.cholesky(C)
    z = L @ rng.standard_normal(n)
    return z


def generate() -> list[Path]:
    FIX.mkdir(parents=True, exist_ok=True)

    def _points(n, seed, ranges=((0, 100), (0, 100), (0, 100))):
        rng = np.random.default_rng(seed)
        return np.column_stack([rng.uniform(*r, n) for r in ranges])

    out = []

    # 1) 各向同性（range 30, sill 1.0, nugget 0.05）
    pos = _points(600, 1)
    val = _gaussian_field(pos, sill=0.95, range_vec=(30, 30, 30),
                          nugget=0.05, seed=RNG_SEED)
    p = FIX / "field_iso_spherical.csv"
    np.savetxt(p, np.column_stack([pos, val]), delimiter=",",
               header="x,y,z,value", comments="")
    out.append(p)

    # 2) 各向异性（X 长变程 80，Y/Z 短 15）
    pos = _points(600, 2)
    val = _gaussian_field(pos, sill=0.95, range_vec=(80, 15, 15),
                          nugget=0.05, seed=RNG_SEED + 1)
    p = FIX / "field_anisotropic.csv"
    np.savetxt(p, np.column_stack([pos, val]), delimiter=",",
               header="x,y,z,value", comments="")
    out.append(p)

    # 3) 高块金（nugget 0.5, sill 1.0, range 30）
    pos = _points(600, 3)
    val = _gaussian_field(pos, sill=0.5, range_vec=(30, 30, 30),
                          nugget=0.5, seed=RNG_SEED + 2)
    p = FIX / "field_high_nugget.csv"
    np.savetxt(p, np.column_stack([pos, val]), delimiter=",",
               header="x,y,z,value", comments="")
    out.append(p)

    # 4) 短变程（range 8）
    pos = _points(600, 4)
    val = _gaussian_field(pos, sill=0.95, range_vec=(8, 8, 8),
                          nugget=0.05, seed=RNG_SEED + 3)
    p = FIX / "field_short_range.csv"
    np.savetxt(p, np.column_stack([pos, val]), delimiter=",",
               header="x,y,z,value", comments="")
    out.append(p)

    # 5) 非均匀采样密度（两簇 + 稀疏区，等向场）
    rng = np.random.default_rng(5)
    cl1 = rng.uniform([0, 0, 0], [25, 25, 25], (300, 3))
    cl2 = rng.uniform([70, 70, 70], [100, 100, 100], (300, 3))
    sparse = rng.uniform([0, 0, 0], [100, 100, 100], (200, 3))
    pos = np.vstack([cl1, cl2, sparse])
    val = _gaussian_field(pos, sill=0.95, range_vec=(30, 30, 30),
                          nugget=0.05, seed=RNG_SEED + 4)
    p = FIX / "field_clustered.csv"
    np.savetxt(p, np.column_stack([pos, val]), delimiter=",",
               header="x,y,z,value", comments="")
    out.append(p)

    # 6) 两个估值域（不同变程独立场）
    pos_a = _points(300, 6)
    val_a = _gaussian_field(pos_a, sill=0.95, range_vec=(25, 25, 25),
                            nugget=0.05, seed=RNG_SEED + 5)
    pos_b = _points(300, 7)
    val_b = _gaussian_field(pos_b, sill=1.45, range_vec=(12, 12, 12),
                            nugget=0.05, seed=RNG_SEED + 6)
    doms = np.array(["ED-A"] * 300 + ["ED-B"] * 300)
    p = FIX / "field_two_domains.csv"
    np.savetxt(p, np.column_stack([np.vstack([pos_a, pos_b]),
                                   np.concatenate([val_a, val_b]), doms]),
               delimiter=",", header="x,y,z,value,domain_id", comments="",
               fmt="%s")
    out.append(p)
    return out


if __name__ == "__main__":
    for p in generate():
        print("generated:", p)
