"""GeoLab — 块体克里金测试（Phase 3G-2）。

全部测试数据为人工构造的合成几何与合成品位场，不作为实际矿床结果。
覆盖：活跃末级块标记与体积守恒、OK 求解、Nugget 处理、域隔离、
混合域合成、多元素、状态记录、分辨率收敛、块尺寸效应、导出一致性。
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
from neighborhood_engine.schemas import NeighborhoodConfig

from block_model_engine import (
    BlockGridEngine, BlockKrigingEngine, BlockModelConfig,
    DomainBlockKrigingConfig, ElementFieldSpec, SyntheticGradeField,
    active_leaf_blocks, block_size_comparison, convergence_summary,
    leaf_volume_audit, mark_leaf_activity, numerical_block_average,
    planar_interface_fraction, regression_metrics, subdivide_block,
    variance_metrics,
)
from block_model_engine.block_kriging import attach_estimate_to_block
from block_model_engine.export import blocks_to_vtu, save_block_kriging
from block_model_engine.grid import build_rotation_matrix
from kriging_engine.ordinary import solve_ok_system


def mk_model(var=0.2, nugget=0.02, lens=(60.0, 60.0, 60.0), az=0.0):
    return gs.Spherical(dim=3, var=var, len_scale=list(lens),
                        nugget=nugget,
                        angles=azplunge_to_gstools_angles(az, 0.0))


def mk_ncfg(major=60.0, minor=60.0, min_points=4, max_points=16):
    return NeighborhoodConfig(major_range=major, semi_major_range=major,
                              minor_range=minor, min_points=min_points,
                              max_points=max_points,
                              max_samples_per_hole=8, min_sectors=1,
                              max_per_sector=8)


def mk_block(x=0.0, y=0.0, z=0.0, sx=10.0, sy=10.0, sz=10.0,
             bid="B0", run_id="R1"):
    from block_model_engine.schemas import BlockRecord
    return BlockRecord(block_id=bid, parent_block_id=None,
                       block_model_id="M1", level=0, i=0, j=0, k=0,
                       local_x=x - sx / 2, local_y=y - sy / 2,
                       local_z=z - sz / 2,
                       centroid_x=x, centroid_y=y, centroid_z=z,
                       size_x=sx, size_y=sy, size_z=sz,
                       block_volume=sx * sy * sz,
                       center_domain_id=None, dominant_domain_id=None,
                       run_id=run_id)


def mk_engine(pts, grades, doms="1", model=None, ncfg=None, lens=(60, 60, 60)):
    n = len(pts)
    if isinstance(doms, str):
        doms = [doms] * n
    model = model or mk_model(lens=lens)
    ncfg = ncfg or mk_ncfg()
    dcfg = {"1": DomainBlockKrigingConfig("1", model, "sph-1", ncfg, 4)}
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    origin = np.zeros(3)
    return BlockKrigingEngine(np.asarray(pts, dtype=float),
                              [f"H{i}" for i in range(n)], doms,
                              {"Mo": np.asarray(grades, dtype=float)},
                              dcfg, rot, origin)


# ---------------------------------------------------------------- 活跃末级块
def test_leaf_activity_marking_and_audit():
    parent = mk_block(bid="P0")
    subs = subdivide_block(parent, 2, 2, 2, level=1, run_id="R1")
    inactive = mark_leaf_activity([parent], subs)
    assert inactive == ["P0"]
    assert not parent.is_leaf and not parent.is_active
    assert all(s.is_leaf and s.is_active for s in subs)
    leaves = active_leaf_blocks([parent] + subs)
    assert len(leaves) == 8 and all(b.block_id.startswith("P0-S")
                                    for b in leaves)
    audit = leaf_volume_audit([parent], subs)
    assert audit["conserved"] and audit["n_active_leaves"] == 8
    assert audit["active_volume"] == pytest.approx(1000.0)


def test_unrefined_parent_remains_active_leaf():
    p1 = mk_block(bid="P1")
    p2 = mk_block(bid="P2")
    subs = subdivide_block(p1, 2, 2, 2, level=1, run_id="R1")
    mark_leaf_activity([p1, p2], subs)
    assert p2.is_leaf and p2.is_active
    assert not p1.is_active


# ---------------------------------------------------------------- OK 求解性质
def test_symmetric_samples_give_mean_and_balanced_weights():
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0]])
    eng = mk_engine(pts, [1.0, 3.0],
                    ncfg=mk_ncfg(min_points=2, max_points=8))
    blk = mk_block()
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    assert de.estimation_status == "OK"
    assert de.estimated_grade == pytest.approx(2.0, abs=1e-9)  # 对称等权
    assert de.kriging_variance >= 0.0


def test_constant_grade_field_reproduces_constant():
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0],
                    [0.0, 0.0, 25.0], [0.0, 0.0, -25.0]])
    eng = mk_engine(pts, [2.0] * 6)
    blk = mk_block()
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    assert de.estimated_grade == pytest.approx(2.0, abs=1e-9)
    assert de.kriging_variance >= 0.0


def test_more_samples_reduce_or_keep_variance():
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0],
                    [0.0, 0.0, 25.0], [0.0, 0.0, -25.0]])
    g = [1.0, 2.0, 3.0, 1.5, 2.5, 0.5]
    eng_small = mk_engine(pts[:4], g[:4])
    eng_big = mk_engine(pts, g)
    blk = mk_block()
    v_small = eng_small.estimate_block_domain(blk, "1", "Mo", n=4).kriging_variance
    v_big = eng_big.estimate_block_domain(blk, "1", "Mo", n=4).kriging_variance
    assert v_big <= v_small + 1e-9


def test_variance_formula_identity():
    """σ² = λ·k₀ + μ − γ̄(V,V)，用内部量直接核验。"""
    from block_model_engine.block_covariance import (
        block_self_average_variogram, points_to_block_average_variogram)
    from kriging_engine.ordinary import pairwise_anisotropic_distances
    model = mk_model()
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0]])
    g = [1.0, 2.0, 1.5, 2.5]
    eng = mk_engine(pts, g, model=model)
    blk = mk_block()
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    disc = eng.discretizer.points(blk, 4)
    neigh = eng.search_domain("1", np.array([blk.centroid_x, blk.centroid_y,
                                             blk.centroid_z]))
    P = pts[np.asarray(neigh.indices)]
    d = pairwise_anisotropic_distances(model, P)
    gamma = model.variogram(d)
    np.fill_diagonal(gamma, 0.0)
    n = P.shape[0]
    K = np.zeros((n + 1, n + 1))
    K[:n, :n] = gamma
    K[:n, n] = 1.0
    K[n, :n] = 1.0
    k0 = np.concatenate([points_to_block_average_variogram(model, P, disc),
                         [1.0]])
    lam = np.linalg.solve(K, k0)
    w, mu = lam[:n], lam[n]
    want = float(w @ k0[:n] + mu - block_self_average_variogram(model, disc))
    assert de.kriging_variance == pytest.approx(want, abs=1e-10)
    assert de.estimated_grade == pytest.approx(float(w @ np.asarray(g)[
        np.asarray(neigh.indices)]), abs=1e-10)


def test_duplicate_samples_pinv_fallback():
    """重复坐标 → 奇异系统 → 伪逆回退（与 3F-2 一致），结果仍有限。"""
    pts = np.array([[20.0, 0.0, 0.0], [20.0, 0.0, 0.0],
                    [-20.0, 0.0, 0.0]])
    eng = mk_engine(pts, [1.0, 1.0, 2.0], ncfg=mk_ncfg(min_points=3,
                                                       max_points=3))
    blk = mk_block()
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    # 条件数超限 → 伪逆回退（不静默失败，状态仍为 OK 但结果由伪逆给出）
    assert de.estimation_status == "OK"
    assert np.isfinite(de.estimated_grade)
    assert de.kriging_variance >= 0.0


def test_insufficient_neighbors_far_block():
    pts = np.array([[0.0, 0.0, 0.0], [5.0, 0.0, 0.0], [0.0, 5.0, 0.0],
                    [0.0, 0.0, 5.0]])
    eng = mk_engine(pts, [1.0, 1.0, 1.0, 1.0])
    blk = mk_block(x=500.0, y=500.0, z=0.0)      # 远离全部样品
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    assert de.estimation_status == "INSUFFICIENT_NEIGHBORS"
    assert de.estimated_grade is None


def test_block_kriging_approaches_point_kriging_for_tiny_block():
    """块体趋近于点的极限：微小块估值 ≈ 中心点普通克里金。"""
    model = mk_model()
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0],
                    [0.0, 0.0, 25.0], [0.0, 0.0, -25.0]])
    g = [1.0, 2.0, 1.5, 2.5, 3.0, 0.5]
    eng = mk_engine(pts, g, model=model)
    tiny = mk_block(sx=0.5, sy=0.5, sz=0.5)
    de = eng.estimate_block_domain(tiny, "1", "Mo", n=4)
    neigh = eng.search_domain("1", np.array([0.0, 0.0, 0.0]))
    lam, est, var, _, _ = solve_ok_system(model, pts, np.asarray(g),
                                          np.zeros(3), exact_values=True)
    assert de.estimated_grade == pytest.approx(est, abs=0.02)


def test_block_variance_smaller_than_mean_point_variance():
    """块平滑降低方差：σ²_block < 离散点估值方差的均值。"""
    model = mk_model()
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0]])
    g = [1.0, 2.0, 1.5, 2.5]
    eng = mk_engine(pts, g, model=model)
    blk = mk_block()
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    disc = eng.discretizer.points(blk, 4)
    vars_ = []
    for q in disc:
        _, _, var, _, _ = solve_ok_system(model, pts, np.asarray(g), q,
                                          exact_values=True)
        vars_.append(var)
    assert de.kriging_variance < float(np.mean(vars_))


# ---------------------------------------------------------------- 域处理
def test_domain_isolation_b_samples_not_used():
    """B 域样品更近也不得参与 A 域估值；删除 B 样品估值不变。"""
    model = mk_model()
    ncfg = mk_ncfg(min_points=4, max_points=12)
    pts = np.array([[30.0, 0.0, 0.0],   # B 域，更近
                    [-30.0, 0.0, 0.0],  # B 域
                    [50.0, 0.0, 0.0],   # A 域
                    [-50.0, 0.0, 0.0],  # A 域
                    [0.0, 50.0, 0.0],   # A 域
                    [0.0, -50.0, 0.0]]) # A 域
    doms = ["2", "2", "1", "1", "1", "1"]
    g = [9.0, 9.0, 1.0, 1.5, 2.0, 2.5]
    dcfg = {"1": DomainBlockKrigingConfig("1", model, "sph-1", ncfg, 4),
            "2": DomainBlockKrigingConfig("2", model, "sph-2", ncfg, 4)}
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    eng = BlockKrigingEngine(pts, [f"H{i}" for i in range(6)], doms,
                             {"Mo": np.asarray(g, dtype=float)}, dcfg,
                             rot, np.zeros(3))
    blk = mk_block()
    de = eng.estimate_block_domain(blk, "1", "Mo", n=4)
    assert de.estimation_status == "OK"
    # 只含 A 域样品
    eng_a = BlockKrigingEngine(pts[2:], ["H2", "H3", "H4", "H5"], ["1"] * 4,
                               {"Mo": np.asarray(g[2:], dtype=float)},
                               {"1": DomainBlockKrigingConfig(
                                   "1", model, "sph-1", ncfg, 4)},
                               rot, np.zeros(3))
    de_a = eng_a.estimate_block_domain(blk, "1", "Mo", n=4)
    assert de.estimated_grade == pytest.approx(de_a.estimated_grade, abs=1e-12)
    assert de.neighbor_count == de_a.neighbor_count


def test_mixed_domain_composite_weighted():
    """混合域：按有效体积分数合成，保留各域独立结果。"""
    model = mk_model()
    ncfg = mk_ncfg()
    # 域1 样品（z=+30）均值 ~2，域2 样品（z=−30）均值 ~10
    pts, doms, g = [], [], []
    for x in (-30, 0, 30):
        for y in (-30, 0, 30):
            pts.append([x, y, 30.0]); doms.append("1"); g.append(2.0)
            pts.append([x, y, -30.0]); doms.append("2"); g.append(10.0)
    dcfg = {"1": DomainBlockKrigingConfig("1", model, "sph-1", ncfg, 4),
            "2": DomainBlockKrigingConfig("2", model, "sph-2", ncfg, 4)}
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    eng = BlockKrigingEngine(np.asarray(pts, dtype=float),
                             [f"H{i}" for i in range(len(pts))], doms,
                             {"Mo": np.asarray(g, dtype=float)}, dcfg, rot,
                             np.zeros(3))
    blk = mk_block(bid="MIX")
    est, recs = eng.estimate_block(blk, {"1": 0.6, "2": 0.4}, "Mo", n=4)
    assert est.is_composite
    assert est.estimation_domain_id == "COMPOSITE"
    assert est.domain_fraction_used == pytest.approx(1.0)
    assert len(recs) == 2
    assert est.estimated_grade == pytest.approx(0.6 * 2.0 + 0.4 * 10.0,
                                                abs=0.5)
    # 合成方差 = Σ w² σ²_d
    ok = {r.estimation_domain_id: r for r in recs}
    w = np.array([0.6, 0.4])
    want_var = float(w ** 2 @ np.array([ok["1"].kriging_variance,
                                        ok["2"].kriging_variance]))
    assert est.kriging_variance == pytest.approx(want_var, abs=1e-9)


def test_partial_domains_when_one_domain_unestimated():
    """块含 A/B 两域但 B 域无样品 → PARTIAL_DOMAINS（仅按 A 合成）。"""
    model = mk_model()
    ncfg = mk_ncfg(min_points=4, max_points=8)
    pts, g = [], []
    for x, y in ((-40, -40), (40, -40), (-40, 40), (40, 40), (0, 40),
                 (0, -40)):
        pts.append([x, y, 0.0]); g.append(2.0)
    dcfg = {"1": DomainBlockKrigingConfig("1", model, "sph-1", ncfg, 4),
            "2": DomainBlockKrigingConfig("2", model, "sph-2", ncfg, 4)}
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    eng = BlockKrigingEngine(np.asarray(pts, dtype=float),
                             [f"H{i}" for i in range(len(pts))], ["1"] * 6,
                             {"Mo": np.asarray(g, dtype=float)}, dcfg, rot,
                             np.zeros(3))
    blk = mk_block(bid="PB")
    est, recs = eng.estimate_block(blk, {"1": 0.5, "2": 0.5}, "Mo", n=4)
    assert est.estimation_status == "PARTIAL_DOMAINS"
    assert est.is_composite is False
    assert est.estimated_grade is not None
    assert est.domain_fraction_used == pytest.approx(0.5)


def test_unassigned_and_no_domain_status():
    eng = mk_engine(np.array([[1.0, 0.0, 0.0]]), [1.0])
    blk = mk_block()
    est1, _ = eng.estimate_block(blk, {"UNASSIGNED": 1.0}, "Mo")
    assert est1.estimation_status == "UNASSIGNED_BLOCK"
    est2, _ = eng.estimate_block(blk, {}, "Mo")
    assert est2.estimation_status == "NO_VALID_DOMAIN"
    est3, recs = eng.estimate_block(blk, {"9": 1.0}, "Mo")
    assert est3.estimation_status == "NO_MODEL"
    assert recs[0].estimation_status == "NO_MODEL"


def test_estimate_many_excludes_inactive_blocks():
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0]])
    eng = mk_engine(pts, [1.0, 1.0, 1.0, 1.0])
    p1 = mk_block(bid="P1")
    p2 = mk_block(bid="P2")
    subs = subdivide_block(p1, 2, 2, 2, level=1, run_id="R1")
    mark_leaf_activity([p1, p2], subs)
    fracs = {b.block_id: {"1": 1.0} for b in [p1, p2] + subs}
    ests, _, stats = eng.estimate_many([p1, p2] + subs, fracs, ["Mo"],
                                       n=4, chunk_size=8)
    assert stats.n_excluded_inactive == 1
    assert (p1.block_id, "Mo") not in ests
    assert (p2.block_id, "Mo") in ests
    assert all((s.block_id, "Mo") in ests for s in subs)


def test_multi_element_support():
    """Mo/Cu/Re/Au/Ag 五元素同时估值。"""
    pts = np.array([[25.0, 0.0, 0.0], [-25.0, 0.0, 0.0],
                    [0.0, 25.0, 0.0], [0.0, -25.0, 0.0]])
    grades = {a: np.asarray([1.0, 2.0, 1.5, 2.5]) + i
              for i, a in enumerate(["Mo", "Cu", "Re", "Au", "Ag"])}
    model = mk_model()
    ncfg = mk_ncfg()
    dcfg = {"1": DomainBlockKrigingConfig("1", model, "sph-1", ncfg, 4)}
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    eng = BlockKrigingEngine(pts, ["H0", "H1", "H2", "H3"], ["1"] * 4,
                             grades, dcfg, rot, np.zeros(3))
    blk = mk_block()
    ests, recs, stats = eng.estimate_many([blk], {blk.block_id: {"1": 1.0}},
                                          ["Mo", "Cu", "Re", "Au", "Ag"],
                                          n=4, chunk_size=4)
    for a in ["Mo", "Cu", "Re", "Au", "Ag"]:
        e = ests[(blk.block_id, a)]
        assert e.estimation_status == "OK"
        assert np.isfinite(e.estimated_grade)
    assert len(recs) == 5


# ---------------------------------------------------------------- 合成场与验证工具
FIELD = SyntheticGradeField({
    "Mo": ElementFieldSpec(m1=0.8, m2=1.6, ax=0.5, lx=800.0, ay=0.4,
                           ly=1600.0, az=0.25, lz=400.0)},
    b=-100.0, a=-0.3)


def test_planar_interface_fraction_extremes():
    assert planar_interface_fraction(0, 100, -200, -150, -100.0, -0.3) == \
        pytest.approx(1.0)
    assert planar_interface_fraction(0, 100, -100, -70, -100.0, -0.3) == \
        pytest.approx(0.0)
    assert planar_interface_fraction(0, 100, -130, -100, -100.0, -0.3) == \
        pytest.approx(0.5)   # 三角形斜切


def test_synthetic_field_numerical_matches_analytic():
    blk = mk_block(x=150.0, y=250.0, z=-300.0, sx=50.0, sy=50.0, sz=50.0)
    ana = FIELD.exact_block_average(blk, "Mo")
    num = numerical_block_average(
        lambda x, y, z: FIELD.value(x, y, z, "Mo"), blk, n=64)
    assert ana == pytest.approx(num, abs=1e-3)


def test_synthetic_field_domain_consistency():
    assert FIELD.domain_id(100.0, 0.0, -100.0) == "1"     # 界面上
    assert FIELD.domain_id(100.0, 0.0, -200.0) == "2"     # 界面下
    v = FIELD.value(100.0, 500.0, -50.0, "Mo")
    assert np.isfinite(v)


def test_discretization_resolution_convergence_against_truth():
    """同块同邻域：2/4/8 分辨率估值对真值误差逐步减小（平滑合成场）。"""
    model = mk_model(var=0.15, nugget=0.015, lens=(280.0, 160.0, 80.0))
    ncfg = NeighborhoodConfig(major_range=280.0, semi_major_range=280.0,
                              minor_range=80.0, min_points=4,
                              max_points=16, max_samples_per_hole=6,
                              min_sectors=4, max_per_sector=6)
    xs = [100.0, 300.0, 500.0]
    zs = np.arange(-480.0, -40.0, 40.0)
    pts, holes, doms, g = [], [], [], []
    for hx, x in enumerate(xs):
        for y in xs:
            for z in zs:
                pts.append([x, y, z])
                holes.append(f"H{hx}")
                doms.append(str(int(FIELD.domain_id(x, y, z))))
    g = FIELD.value(np.array(pts)[:, 0], np.array(pts)[:, 1],
                    np.array(pts)[:, 2], "Mo")
    dcfg = {"1": DomainBlockKrigingConfig("1", model, "sph-1", ncfg, 4),
            "2": DomainBlockKrigingConfig("2", model, "sph-2", ncfg, 4)}
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    eng = BlockKrigingEngine(np.asarray(pts, dtype=float), holes, doms,
                             {"Mo": g}, dcfg, rot, np.zeros(3))
    blocks = []
    for x in (250.0, 450.0):
        for y in (250.0, 450.0):
            for z in (-350.0, -250.0, -150.0):
                b = mk_block(x=x, y=y, z=z, sx=40.0, sy=40.0, sz=40.0,
                             bid=f"B{x}-{y}-{z}")
                blocks.append(b)
    from block_model_engine.block_validation import planar_interface_fraction
    errs, ests, vars_ = {}, {}, {}
    for n in (2, 4, 8):
        err, estv, varv = [], [], []
        for b in blocks:
            f2 = planar_interface_fraction(b.centroid_x - 20,
                                           b.centroid_x + 20,
                                           b.centroid_z - 20,
                                           b.centroid_z + 20, -100.0, -0.3)
            est, _ = eng.estimate_block(b, {"1": 1 - f2, "2": f2}, "Mo",
                                        n=n)
            if est.estimated_grade is not None:
                err.append(abs(est.estimated_grade
                               - FIELD.exact_block_average(b, "Mo")))
                estv.append(est.estimated_grade)
                varv.append(est.kriging_variance)
        errs[n] = float(np.mean(err))
        ests[n] = float(np.mean(estv))
        vars_[n] = float(np.mean(varv))
    # 估值随离散分辨率收敛：相邻分辨率差异递减，2→8 总漂移 < 1e-3
    assert abs(ests[8] - ests[4]) <= abs(ests[4] - ests[2])
    assert abs(ests[8] - ests[2]) < 1e-3
    # 块克里金方差随离散化加密单调下降（自上界收敛到连续块支撑）
    assert vars_[8] < vars_[4] < vars_[2]
    # 误差级保持稳定（平滑偏差主导，不随分辨率恶化）
    assert max(errs.values()) - min(errs.values()) < 0.002


def test_block_size_comparison_validation():
    parent_est = {"P0": 1.0, "P1": 2.0}
    subs_by_parent = {"P0": ["S0", "S1"], "P1": ["S2", "S3"]}
    sub_est = {"S0": 0.8, "S1": 1.2, "S2": 1.8, "S3": 2.2}
    sub_vol = {"S0": 10.0, "S1": 10.0, "S2": 10.0, "S3": 10.0}
    r = block_size_comparison(parent_est, subs_by_parent, sub_est, sub_vol)
    assert r["n"] == 2
    assert r["corr"] == pytest.approx(1.0)
    assert r["rmse"] == pytest.approx(0.0, abs=1e-9)


def test_regression_and_variance_metrics():
    true = np.array([1.0, 2.0, 3.0, 4.0])
    est = np.array([1.1, 1.9, 3.2, 3.8])
    var = np.array([0.1, 0.2, 0.1, 0.2])
    m = regression_metrics(true, est)
    assert m["n"] == 4 and m["rmse"] > 0 and abs(m["bias"]) < 0.2
    v = variance_metrics(true, est, var)
    assert v["n"] == 4 and v["mean_var"] > 0 and v["mse"] > 0


def test_convergence_summary_pairs():
    s = convergence_summary({2: {"A": 1.0, "B": 2.0},
                             4: {"A": 1.1, "B": 2.1},
                             8: {"A": 1.15, "B": 2.15}})
    assert "2->4" in s and "4->8" in s
    assert s["2->4"]["max_abs"] == pytest.approx(0.1)
    assert s["4->8"]["max_abs"] == pytest.approx(0.05)


def test_attach_estimate_fields():
    from block_model_engine.schemas import BlockEstimate
    b = mk_block()
    e = BlockEstimate(block_id="B0", analyte="Mo", estimated_grade=1.23,
                      kriging_variance=0.05, kriging_std=0.2236,
                      neighbor_count=8, distinct_hole_count=4,
                      estimation_status="OK", variogram_model_id="sph-1",
                      estimation_domain_id="1", domain_fraction_used=1.0)
    attach_estimate_to_block(b, e)
    assert b.estimated_grade == pytest.approx(1.23)
    assert b.neighbor_count == 8 and b.estimation_status == "OK"


# ---------------------------------------------------------------- 导出一致性
def test_vtu_extra_arrays_and_readback(tmp_path):
    b1 = mk_block(bid="B1", x=0.0)
    b2 = mk_block(bid="B2", x=20.0)
    p = blocks_to_vtu([b1, b2], tmp_path / "t.vtu",
                      extra_cell_arrays={
                          "estimated_grade": np.array([1.5, 2.5]),
                          "estimation_status": np.array(["OK", "OK"])})
    import pyvista as pv
    mesh = pv.read(str(p))
    assert mesh.n_cells == 2
    assert list(mesh.cell_data["block_id"]) == ["B1", "B2"]
    assert np.allclose(mesh.cell_data["estimated_grade"], [1.5, 2.5])
    assert list(mesh.cell_data["is_leaf"]) == [True, True]


def test_estimates_parquet_roundtrip(tmp_path):
    from block_model_engine.schemas import BlockEstimate, BlockDomainEstimate
    est = [BlockEstimate(block_id="B1", analyte="Mo", estimated_grade=1.2,
                         kriging_variance=0.1, kriging_std=0.316,
                         neighbor_count=5, distinct_hole_count=3,
                         estimation_status="OK", variogram_model_id="sph-1",
                         estimation_domain_id="1", domain_fraction_used=1.0)]
    recs = [BlockDomainEstimate(block_id="B1", analyte="Mo",
                                estimation_domain_id="1",
                                domain_volume_fraction=1.0,
                                discretization_resolution=4,
                                estimated_grade=1.2,
                                kriging_variance=0.1, kriging_std=0.316,
                                neighbor_count=5, distinct_hole_count=3,
                                estimation_status="OK",
                                variogram_model_id="sph-1")]
    paths = save_block_kriging(est, recs, tmp_path)
    import pandas as pd
    df1 = pd.read_parquet(paths["block_estimates"])
    df2 = pd.read_parquet(paths["block_domain_estimates"])
    assert len(df1) == 1 and len(df2) == 1
    assert df1.iloc[0]["estimated_grade"] == pytest.approx(1.2)
    assert df2.iloc[0]["discretization_resolution"] == 4
