"""GeoLab — 搜索邻域引擎测试（Phase 3F-2）。

合成三维点集，验证：方向约定、各向异性搜索椭球、域隔离、
每孔配额、分区搜索、不足邻域状态。全部为人工构造数据。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pytest

from neighborhood_engine import (
    NeighborhoodConfig,
    NeighborhoodSearch,
    azplunge_to_axes,
    azplunge_to_gstools_angles,
    azplunge_to_vector,
    build_anisotropy_transform,
)


def _grid(n_axis: int = 10) -> np.ndarray:
    """规则网格点集 [0,100]^3。"""
    xs = np.linspace(0, 100, n_axis)
    grid = np.stack(np.meshgrid(xs, xs, xs, indexing="ij"), axis=-1)
    return grid.reshape(-1, 3)


# ---------------------------------------------------------------- 方向约定
def test_azplunge_vector_known_values():
    assert np.allclose(azplunge_to_vector(90, 0), [1, 0, 0], atol=1e-9)
    assert np.allclose(azplunge_to_vector(0, 0), [0, 1, 0], atol=1e-9)
    assert np.allclose(azplunge_to_vector(0, 90), [0, 0, -1], atol=1e-9)


def test_azplunge_axes_orthonormal():
    for az in (0, 30, 135, 270):
        u, v, w = azplunge_to_axes(az, 20)
        for a in (u, v, w):
            assert abs(np.linalg.norm(a) - 1) < 1e-9
        assert abs(u @ v) < 1e-9 and abs(u @ w) < 1e-9 and abs(v @ w) < 1e-9


def test_azplunge_to_gstools_angles_known():
    # az=30, pl=20 → θz=arcsin(cos30·cos20), θy=atan2(sin20, sin30·cos20)
    th = azplunge_to_gstools_angles(30.0, 20.0)
    expect_z = np.arcsin(np.cos(np.deg2rad(30)) * np.cos(np.deg2rad(20)))
    expect_y = np.arctan2(np.sin(np.deg2rad(20)),
                          np.sin(np.deg2rad(30)) * np.cos(np.deg2rad(20)))
    assert th[0] == pytest.approx(expect_z, abs=1e-9)
    assert th[1] == pytest.approx(expect_y, abs=1e-9)
    assert th[2] == 0.0


def test_azplunge_gstools_major_axis_matches():
    """azplunge 转换后的 GSTools 模型主轴方向 == azplunge 向量。"""
    import gstools as gs
    az, pl = 45.0, 15.0
    angles = azplunge_to_gstools_angles(az, pl)
    model = gs.Spherical(dim=3, var=1.0, len_scale=[80.0, 20.0, 20.0],
                         angles=angles)
    u = azplunge_to_vector(az, pl)
    # 沿主轴方向的等效各向同性距离最小（h=10 时）
    h_main = np.linalg.norm(model.isometrize((10.0 * u)[:, None]).ravel())
    assert h_main == pytest.approx(10.0 / 80.0 * 80.0, abs=1e-6) or \
        h_main < 1.0
    # 垂直方向（水平面内垂直）等效距离更大
    v = azplunge_to_axes(az, pl)[1]
    h_perp = np.linalg.norm(model.isometrize((10.0 * v)[:, None]).ravel())
    assert h_perp > h_main


# ---------------------------------------------------------------- 搜索椭球
def test_ellipsoid_major_direction_reaches_farther():
    """主轴方向搜索范围最长、短轴方向最短（各向异性搜索椭球）。"""
    cfg = NeighborhoodConfig(major_range=80.0, semi_major_range=40.0,
                             minor_range=20.0, major_azimuth_deg=0.0,
                             major_plunge_deg=0.0, min_points=1,
                             max_points=1000, max_samples_per_hole=1000,
                             min_sectors=1, max_per_sector=1000)
    # 主轴方位 0 → 主轴沿 +Y（北）
    pts = np.array([[0, 0, 0],      # 原点
                    [0, 70, 0],     # 主轴方向 70m（应可纳入）
                    [70, 0, 0],     # X 方向 70m > semi 40（应排除）
                    [0, 0, 35]])    # Z 方向 35m > minor 20（应排除）
    holes = [f"H{i}" for i in range(4)]
    doms = ["D"] * 4
    ns = NeighborhoodSearch(pts, holes, doms, cfg)
    r = ns.search(np.array([0.0, 0.0, 0.0]), "D")
    assert 1 in r.indices          # 主轴 70m 纳入
    assert 2 not in r.indices      # 70m 超出 semi 方向
    assert 3 not in r.indices      # 35m 超出 minor 方向


def test_rotated_ellipsoid_follows_azimuth():
    """旋转椭球方向与理论主方向一致（az=90 → 主轴沿 +X）。"""
    cfg = NeighborhoodConfig(major_range=80.0, semi_major_range=40.0,
                             minor_range=20.0, major_azimuth_deg=90.0,
                             major_plunge_deg=0.0, min_points=1,
                             max_points=1000, max_samples_per_hole=1000,
                             min_sectors=1, max_per_sector=1000)
    pts = np.array([[0, 0, 0], [70, 0, 0], [0, 70, 0], [0, 0, 30]])
    holes = [f"H{i}" for i in range(4)]
    ns = NeighborhoodSearch(pts, holes, ["D"] * 4, cfg)
    r = ns.search(np.array([0.0, 0.0, 0.0]), "D")
    assert 1 in r.indices
    assert 2 not in r.indices
    assert 3 not in r.indices


def test_transform_requires_ordered_ranges():
    with pytest.raises(ValueError):
        build_anisotropy_transform(20.0, 40.0, 80.0, 0.0, 0.0)


def test_config_validation_rejects_bad_ranges():
    cfg = NeighborhoodConfig(major_range=10.0, semi_major_range=50.0,
                             minor_range=5.0)
    with pytest.raises(ValueError):
        cfg.validate()


# ---------------------------------------------------------------- 域隔离与配额
def test_domain_isolation():
    pts = _grid(6)
    n = len(pts)
    holes = [f"H{i % 4}" for i in range(n)]
    doms = ["ED-A" if i % 2 == 0 else "ED-B" for i in range(n)]
    cfg = NeighborhoodConfig(major_range=50, semi_major_range=50,
                             minor_range=50, min_points=1, max_points=50,
                             max_samples_per_hole=50, min_sectors=1,
                             max_per_sector=50)
    ns = NeighborhoodSearch(pts, holes, doms, cfg)
    r = ns.search(np.array([50.0, 50.0, 50.0]), "ED-A")
    assert r.status == "OK"
    assert all(doms[i] == "ED-A" for i in r.indices)


def test_max_samples_per_hole():
    pts = _grid(5)
    n = len(pts)
    holes = ["H0"] * n           # 全部同孔
    cfg = NeighborhoodConfig(major_range=100, semi_major_range=100,
                             minor_range=100, min_points=1, max_points=100,
                             max_samples_per_hole=5, min_sectors=1,
                             max_per_sector=100)
    ns = NeighborhoodSearch(pts, holes, ["D"] * n, cfg)
    r = ns.search(np.array([50.0, 50.0, 50.0]), "D")
    assert len(r.indices) <= 5
    assert len(set(r.hole_ids)) == 1


def test_insufficient_neighbors_status():
    pts = _grid(3)   # 27 点，远离目标
    n = len(pts)
    cfg = NeighborhoodConfig(major_range=5.0, semi_major_range=5.0,
                             minor_range=5.0, min_points=4, max_points=16,
                             max_samples_per_hole=4, min_sectors=4,
                             max_per_sector=4)
    ns = NeighborhoodSearch(pts, [f"H{i}" for i in range(n)], ["D"] * n, cfg)
    r = ns.search(np.array([50.0, 50.0, 50.0]), "D")
    assert r.status == "INSUFFICIENT_NEIGHBORS"


def test_sector_counts_sum_equals_neighborhood():
    pts = _grid(8)
    n = len(pts)
    cfg = NeighborhoodConfig(major_range=60, semi_major_range=60,
                             minor_range=60, min_points=4, max_points=24,
                             max_samples_per_hole=8, min_sectors=4,
                             max_per_sector=6)
    ns = NeighborhoodSearch(pts, [f"H{i % 6}" for i in range(n)],
                            ["D"] * n, cfg)
    r = ns.search(np.array([50.0, 50.0, 50.0]), "D")
    assert r.status == "OK"
    assert sum(r.sector_counts) == len(r.indices)


def test_max_points_respected():
    pts = _grid(8)
    n = len(pts)
    cfg = NeighborhoodConfig(major_range=100, semi_major_range=100,
                             minor_range=100, min_points=1, max_points=10,
                             max_samples_per_hole=100, min_sectors=1,
                             max_per_sector=100)
    ns = NeighborhoodSearch(pts, [f"H{i}" for i in range(n)], ["D"] * n, cfg)
    r = ns.search(np.array([50.0, 50.0, 50.0]), "D")
    assert len(r.indices) == 10


def test_search_distance_in_original_space():
    pts = _grid(6)
    n = len(pts)
    cfg = NeighborhoodConfig(major_range=50, semi_major_range=50,
                             minor_range=50, min_points=1, max_points=20,
                             max_samples_per_hole=20, min_sectors=1,
                             max_per_sector=20)
    ns = NeighborhoodSearch(pts, [f"H{i}" for i in range(n)], ["D"] * n, cfg)
    target = np.array([50.0, 50.0, 50.0])
    r = ns.search(target, "D")
    # 最远样品原始欧氏距离与记录一致
    d_max = max(np.linalg.norm(pts[i] - target) for i in r.indices)
    assert r.max_distance == pytest.approx(d_max)


def test_exclude_indices_blacklist():
    pts = _grid(5)
    n = len(pts)
    cfg = NeighborhoodConfig(major_range=100, semi_major_range=100,
                             minor_range=100, min_points=1, max_points=50,
                             max_samples_per_hole=50, min_sectors=1,
                             max_per_sector=50)
    ns = NeighborhoodSearch(pts, [f"H{i}" for i in range(n)], ["D"] * n, cfg)
    target = np.array([50.0, 50.0, 50.0])
    nearest = np.argmin(np.linalg.norm(pts - target, axis=1))
    r = ns.search(target, "D", exclude_indices=[int(nearest)])
    assert int(nearest) not in r.indices
