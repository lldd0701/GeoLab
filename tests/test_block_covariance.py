"""GeoLab — 块协方差与离散化测试（Phase 3G-2）。

全部测试数据为人工构造的合成几何/合成模型，不作为实际矿床结果。
重点验证 Nugget 纪律：块金只经重合点对进入块体平均协方差
（离散极限 nugget/N），禁止重复计入。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import gstools as gs
from neighborhood_engine.direction_convention import azplunge_to_gstools_angles

from block_model_engine.block_covariance import (
    _cov_matrix,
    _variogram_matrix,
    block_pair_covariance,
    block_self_average_variogram,
    block_self_covariance,
    covariance_scalar,
    point_to_block_covariance,
    points_to_block_average_variogram,
)
from block_model_engine.block_support import (
    BlockDiscretizer,
    block_discretization_points,
    regular_unit_points,
    validate_discretization,
)
from block_model_engine.grid import BlockGridEngine, build_rotation_matrix
from block_model_engine.schemas import BlockModelConfig
from kriging_engine.ordinary import anisotropic_distances


def make_model(var=0.2, nugget=0.05, lens=(60.0, 60.0, 60.0), az=0.0):
    return gs.Spherical(dim=3, var=var, len_scale=list(lens),
                        nugget=nugget,
                        angles=azplunge_to_gstools_angles(az, 0.0))


PURE = make_model(var=1e-9, nugget=0.2)
UNIT8 = np.array([[0.25, 0.25, 0.25], [0.75, 0.25, 0.25],
                  [0.25, 0.75, 0.25], [0.75, 0.75, 0.25],
                  [0.25, 0.25, 0.75], [0.75, 0.25, 0.75],
                  [0.25, 0.75, 0.75], [0.75, 0.75, 0.75]])


# ---------------------------------------------------------------- 纯块金 Nugget 纪律
def test_pure_nugget_block_self_is_nugget_over_n():
    got = block_self_covariance(PURE, UNIT8)
    assert got == pytest.approx(0.2 / 8, abs=1e-9)


def test_pure_nugget_gvv_is_nugget_times_one_minus_one_over_n():
    got = block_self_average_variogram(PURE, UNIT8)
    assert got == pytest.approx(0.2 * (1 - 1 / 8), abs=1e-9)


def test_pure_nugget_point_block_coincident():
    p = np.array([0.25, 0.25, 0.25])
    assert point_to_block_covariance(PURE, p, UNIT8) == pytest.approx(
        0.2 / 8, abs=1e-9)


def test_pure_nugget_point_block_interior_is_zero():
    p = np.array([0.5, 0.5, 0.5])
    assert point_to_block_covariance(PURE, p, UNIT8) == pytest.approx(
        0.0, abs=1e-9)


def test_pure_nugget_gamma_bar_point_block():
    interior = np.array([0.5, 0.5, 0.5])
    coincident = np.array([0.25, 0.25, 0.25])
    got_i = points_to_block_average_variogram(
        PURE, interior[None, :], UNIT8)[0]
    got_c = points_to_block_average_variogram(
        PURE, coincident[None, :], UNIT8)[0]
    assert got_i == pytest.approx(0.2, abs=1e-9)          # 内部点：整份块金
    assert got_c == pytest.approx(0.2 * 7 / 8, abs=1e-9)  # 重合点：γ(0)=0


def test_covariance_scalar_zero_distance_equals_sill():
    m = make_model(var=0.2, nugget=0.05)
    assert covariance_scalar(m, 0.0) == pytest.approx(0.25, abs=1e-12)
    assert float(covariance_scalar(m, np.array([0.0, 1e-13]))[0]) == \
        pytest.approx(0.25, abs=1e-12)
    d = np.array([10.0])
    assert float(covariance_scalar(m, d)[0]) == pytest.approx(
        0.25 - m.variogram(10.0), abs=1e-12)


# ---------------------------------------------------------------- 结构化模型性质
def test_nugget_contribution_isolated():
    """块金对 C̄(V,V) 的贡献恰为 nugget/N（结构化部分与无块金模型一致）。"""
    m_no = make_model(var=0.2, nugget=0.0)
    m_nu = make_model(var=0.2, nugget=0.05)
    c_no = block_self_covariance(m_no, UNIT8)
    c_nu = block_self_covariance(m_nu, UNIT8)
    assert c_nu - c_no == pytest.approx(0.05 / 8, abs=1e-9)


def test_block_covariance_symmetric_matrix():
    m = make_model()
    pts = regular_unit_points(4) * 10.0
    cm = _cov_matrix(m, pts, pts, chunk=3)
    assert np.allclose(cm, cm.T, atol=1e-12)


def test_block_pair_covariance_self_equals_self():
    m = make_model()
    pts = regular_unit_points(4) * 10.0
    a = block_pair_covariance(m, pts, pts)
    b = block_self_covariance(m, pts)
    assert a == pytest.approx(b, abs=1e-12)


def test_block_pair_covariance_symmetric_between_blocks():
    m = make_model()
    pts_a = regular_unit_points(2) * 10.0
    pts_b = regular_unit_points(2) * 10.0 + np.array([30.0, 0.0, 0.0])
    assert block_pair_covariance(m, pts_a, pts_b) == pytest.approx(
        block_pair_covariance(m, pts_b, pts_a), abs=1e-12)


def test_self_covariance_exceeds_cross_block_covariance():
    m = make_model()
    pts_a = regular_unit_points(2) * 10.0
    pts_b = regular_unit_points(2) * 10.0 + np.array([30.0, 0.0, 0.0])
    assert block_self_covariance(m, pts_a) > block_pair_covariance(
        m, pts_a, pts_b)


def test_block_self_covariance_bounded_by_sill():
    m = make_model()
    pts = regular_unit_points(4) * 10.0
    c = block_self_covariance(m, pts)
    assert 0.0 < c <= m.var + m.nugget


def test_structured_part_converges_with_resolution():
    m = make_model(var=0.2, nugget=0.0)
    c4 = block_self_covariance(m, regular_unit_points(4) * 10.0)
    c8 = block_self_covariance(m, regular_unit_points(8) * 10.0)
    c16 = block_self_covariance(m, regular_unit_points(16) * 10.0)
    assert abs(c8 - c4) < 1e-3
    assert abs(c16 - c8) < abs(c8 - c4)          # 收敛加速


def test_chunking_equals_full_matrix():
    m = make_model()
    pts = regular_unit_points(4) * 10.0
    small = _cov_matrix(m, pts, pts, chunk=2)
    big = _cov_matrix(m, pts, pts, chunk=64)
    assert np.allclose(small, big, atol=1e-12)
    smallv = _variogram_matrix(m, pts, pts, chunk=2)
    bigv = _variogram_matrix(m, pts, pts, chunk=64)
    assert np.allclose(smallv, bigv, atol=1e-12)


def test_average_variogram_matches_bruteforce():
    m = make_model()
    pts = regular_unit_points(4) * 10.0
    q = np.array([[0.0, 0.0, 0.0], [5.0, 5.0, 5.0]])
    got = points_to_block_average_variogram(m, q, pts)
    # 直算：γ̄(qᵢ,V) = mean_j γ(qᵢ,uⱼ)（重合点 γ(0)=0）
    want = np.zeros(2)
    for i, qq in enumerate(q):
        d = np.linalg.norm(m.isometrize((pts - qq).T), axis=0)
        gam = m.variogram(d)
        gam[d <= 1e-12] = 0.0
        want[i] = gam.mean()
    assert np.allclose(got, want, atol=1e-12)


# ---------------------------------------------------------------- 各向异性方向
def test_anisotropic_covariance_direction_ordering():
    """主轴（Y，az=0）方向协方差 > 次轴（X）方向协方差（同距离）。"""
    m = make_model(var=0.2, nugget=0.0, lens=(100.0, 40.0, 40.0), az=0.0)
    o = np.zeros(3)
    along_major = np.array([0.0, 30.0, 0.0])
    along_minor = np.array([30.0, 0.0, 0.0])
    d1 = anisotropic_distances(m, along_major[None, :], o)
    d2 = anisotropic_distances(m, along_minor[None, :], o)
    assert d1[0] < d2[0]                          # 等效距离：主轴方向更短
    c1 = covariance_scalar(m, d1)[0]
    c2 = covariance_scalar(m, d2)[0]
    assert c1 > c2                                # 协方差：主轴方向更大


def test_anisotropic_block_covariance_ordering():
    """块离散点沿主轴散布 → 块内平均协方差更高（方向性正确进入块协方差）。"""
    m = make_model(var=0.2, nugget=0.0, lens=(100.0, 40.0, 40.0), az=0.0)
    u = regular_unit_points(4)
    along_y = u.copy()
    along_y[:, 1] = along_y[:, 1] * 30.0          # 沿 Y（主轴）拉伸
    along_x = u.copy()
    along_x[:, 0] = along_x[:, 0] * 30.0          # 沿 X（次轴）拉伸
    assert block_self_covariance(m, along_y) > block_self_covariance(
        m, along_x)


# ---------------------------------------------------------------- 离散化
def test_regular_unit_points_count_and_range():
    for n in (2, 4, 8, 16):
        pts = regular_unit_points(n)
        assert pts.shape == (n ** 3, 3)
        assert pts.min() >= 0.0 and pts.max() <= 1.0
    with pytest.raises(ValueError):
        regular_unit_points(3)


def test_discretization_points_inside_rotated_block():
    cfg = BlockModelConfig(model_name="T", origin_x=100.0, origin_y=200.0,
                           origin_z=-300.0, extent_x=60.0, extent_y=40.0,
                           extent_z=30.0, parent_block_size_x=20.0,
                           parent_block_size_y=20.0, parent_block_size_z=15.0,
                           rotation_azimuth=30.0, rotation_dip=10.0,
                           rotation_roll=5.0)
    eng = BlockGridEngine(cfg)
    blocks = eng.generate_blocks("T-M1", "T-R1", "v1")
    for b in blocks[:4]:
        pts = block_discretization_points(b, eng.rot, eng.origin, 4)
        rep = validate_discretization(b, eng.rot, eng.origin, pts)
        assert rep["ok"] and rep["n_inside"] == 64


def test_discretizer_cache_reuse():
    cfg = BlockModelConfig(model_name="T", origin_x=0.0, origin_y=0.0,
                           origin_z=0.0, extent_x=20.0, extent_y=20.0,
                           extent_z=20.0, parent_block_size_x=10.0,
                           parent_block_size_y=10.0, parent_block_size_z=10.0,
                           rotation_azimuth=90.0)
    eng = BlockGridEngine(cfg)
    blocks = eng.generate_blocks("T-M1", "T-R1", "v1")
    d = BlockDiscretizer(eng.rot, eng.origin)
    p1 = d.points(blocks[0], 4)
    p2 = d.points(blocks[0], 4)
    assert p1 is p2 or np.array_equal(p1, p2)
    assert d.unit_points(4) is d.unit_points(4)


def test_distance_matrix_matches_kriging_engine():
    m = make_model()
    pts = regular_unit_points(4) * 10.0
    q = np.array([[0.0, 0.0, 0.0], [3.0, -2.0, 7.0]])
    dm = _cov_matrix.__globals__["_distance_matrix"](m, q, pts, chunk=4)
    for i, qq in enumerate(q):
        d = anisotropic_distances(m, pts, qq)
        assert np.allclose(dm[i], d, atol=1e-12)
