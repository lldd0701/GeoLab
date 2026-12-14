"""GeoLab — 克里金引擎测试（Phase 3F-2）。

数学参考值核对采用双独立实现对照：
- PyKrige OrdinaryKriging3D（同邻域子集、共享 GSTools CovModel 桥接）；
- GSTools krige.Ordinary（全域对照，小样本）。
另含手算小系统、状态机与数值纪律测试。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pytest

import gstools as gs
from pykrige.ok3d import OrdinaryKriging3D

from kriging_engine import (
    KrigingEngine,
    KrigingInput,
    KrigingModelConfig,
    build_covmodel,
)
from kriging_engine.ordinary import (
    anisotropic_distances,
    solve_ok_system,
)
from neighborhood_engine import NeighborhoodConfig


def _synth_data(seed: int = 0, n: int = 120):
    rng = np.random.default_rng(seed)
    pts = rng.uniform(0, 100, (n, 3))
    g = np.sin(pts[:, 0] / 10) + rng.normal(0, 0.05, n)
    holes = [f"H{i % 6}" for i in range(n)]
    doms = ["ED-A"] * n
    return pts, g, holes, doms


def _engine(model, kc, cfg=None, seed=0):
    pts, g, holes, doms = _synth_data(seed=seed)
    mid = build_covmodel(kc)[1]
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(len(pts))],
                      points=pts, grades=g, hole_ids=holes, domain_ids=doms,
                      analyte="demo", unit="", run_id="TEST")
    cfg = cfg or NeighborhoodConfig(major_range=60, semi_major_range=60,
                                    minor_range=20, min_points=4,
                                    max_points=16, max_samples_per_hole=4)
    return KrigingEngine(model, mid, ki, cfg, kc), ki


def _kc(**kw) -> KrigingModelConfig:
    base = dict(model_type="spherical", nugget=0.05, sill=1.0,
                major_range=80.0, semi_major_range=30.0, minor_range=30.0)
    base.update(kw)
    return KrigingModelConfig(**base)


# ---------------------------------------------------------------- 数学参考值
def test_ok_small_system_hand_computed():
    """4 点各向同性系统手算参考值。"""
    model = gs.Spherical(dim=3, var=1.0, len_scale=100.0, nugget=0.0)
    pts = np.array([[0., 0., 0.], [10., 0., 0.], [0., 10., 0.], [0., 0., 10.]])
    g = np.array([1.0, 2.0, 3.0, 4.0])
    t = np.array([5., 5., 5.])
    lam, est, var, pinv, cond = solve_ok_system(model, pts, g, t,
                                                exact_values=True)
    # 手算：γ 由球形模型公式，直接解线性系统对照
    def sph(h):
        x = h / 100.0
        return 1.0 * (1.5 * x - 0.5 * x ** 3) if h < 100.0 else 1.0
    d_ij = np.linalg.norm(pts[:, None] - pts[None, :], axis=2)
    K = np.zeros((5, 5))
    K[:4, :4] = [[sph(v) for v in row] for row in d_ij]
    K[:4, 4] = 1.0
    K[4, :4] = 1.0
    h0 = np.linalg.norm(pts - t, axis=1)
    k0 = np.concatenate([[sph(v) for v in h0], [1.0]])
    lam_ref = np.linalg.solve(K, k0)
    assert est == pytest.approx(float(lam_ref[:4] @ g), abs=1e-10)
    assert var == pytest.approx(float(lam_ref @ k0), abs=1e-10)


def test_ok_matches_pykrige_isotropic():
    kc = _kc()
    model, mid = build_covmodel(kc)
    eng, ki = _engine(model, kc)
    t = np.array([50.0, 50.0, 50.0])
    p = eng.predict_one("t", t, "ED-A")
    idx = eng.neighborhood.search(t, "ED-A").indices
    ok = OrdinaryKriging3D(ki.points[idx][:, 0], ki.points[idx][:, 1],
                           ki.points[idx][:, 2], ki.grades[idx],
                           **model.pykrige_kwargs, exact_values=True,
                           enable_plotting=False)
    z, s = ok.execute("points", [t[0]], [t[1]], [t[2]])
    assert p.estimated_grade == pytest.approx(z[0], abs=1e-8)
    assert p.kriging_variance == pytest.approx(s[0], abs=1e-8)


def test_ok_matches_pykrige_anisotropic():
    kc = _kc(semi_major_range=15.0, minor_range=15.0)
    model, mid = build_covmodel(kc)
    eng, ki = _engine(model, kc)
    t = np.array([30.0, 40.0, 50.0])
    p = eng.predict_one("t", t, "ED-A")
    idx = eng.neighborhood.search(t, "ED-A").indices
    ok = OrdinaryKriging3D(ki.points[idx][:, 0], ki.points[idx][:, 1],
                           ki.points[idx][:, 2], ki.grades[idx],
                           **model.pykrige_kwargs, exact_values=True,
                           enable_plotting=False)
    z, s = ok.execute("points", [t[0]], [t[1]], [t[2]])
    assert p.estimated_grade == pytest.approx(z[0], abs=1e-8)
    assert p.kriging_variance == pytest.approx(s[0], abs=1e-8)


def test_ok_matches_pykrige_rotated():
    kc = _kc(semi_major_range=15.0, minor_range=15.0)
    model, mid = build_covmodel(kc)
    # 直接注入旋转角（GSTools angles [30,20,10]°）验证旋转一致
    angles = np.deg2rad([30.0, 20.0, 10.0])
    model = gs.Spherical(dim=3, var=kc.sill - kc.nugget,
                         len_scale=[kc.major_range, kc.semi_major_range,
                                    kc.minor_range],
                         nugget=kc.nugget, angles=angles)
    pts, g, holes, doms = _synth_data()
    mid = build_covmodel(kc)[1]
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(len(pts))],
                      points=pts, grades=g, hole_ids=holes, domain_ids=doms,
                      analyte="demo", unit="", run_id="TEST")
    cfg = NeighborhoodConfig(major_range=80, semi_major_range=80,
                             minor_range=80, min_points=4, max_points=30,
                             max_samples_per_hole=8)
    eng = KrigingEngine(model, mid, ki, cfg, kc)
    t = np.array([20.0, 60.0, 40.0])
    p = eng.predict_one("t", t, "ED-A")
    idx = eng.neighborhood.search(t, "ED-A").indices
    ok = OrdinaryKriging3D(pts[idx][:, 0], pts[idx][:, 1], pts[idx][:, 2],
                           g[idx], **model.pykrige_kwargs, exact_values=True,
                           enable_plotting=False)
    z, s = ok.execute("points", [t[0]], [t[1]], [t[2]])
    assert p.estimated_grade == pytest.approx(z[0], abs=1e-8)
    assert p.kriging_variance == pytest.approx(s[0], abs=1e-8)


def test_ok_matches_gstools_global():
    """全部样品作邻域 → 与 GSTools 全局 krige 一致。"""
    kc = _kc()
    model, mid = build_covmodel(kc)
    pts, g, holes, doms = _synth_data(n=80)
    t = np.array([50.0, 50.0, 50.0])
    lam, est, var, pinv, cond = solve_ok_system(model, pts, g, t,
                                                exact_values=True)
    k = gs.krige.Ordinary(model, cond_pos=pts.T, cond_val=g)
    f, _ = k.unstructured(t[:, None])
    assert est == pytest.approx(f[0], abs=1e-8)
    assert var == pytest.approx(k.krige_var[0], abs=1e-8)


def test_exponential_gaussian_models_match_pykrige():
    for mtype, cls in (("exponential", gs.Exponential),
                       ("gaussian", gs.Gaussian)):
        kc = _kc(model_type=mtype)
        model = cls(dim=3, var=kc.sill - kc.nugget, len_scale=kc.major_range,
                    nugget=kc.nugget)
        pts, g, holes, doms = _synth_data(seed=3)
        mid = build_covmodel(kc)[1]
        ki = KrigingInput(composite_ids=[f"C{i}" for i in range(len(pts))],
                          points=pts, grades=g, hole_ids=holes,
                          domain_ids=doms, analyte="demo", unit="",
                          run_id="TEST")
        cfg = NeighborhoodConfig(major_range=80, semi_major_range=80,
                                 minor_range=80, min_points=4, max_points=24,
                                 max_samples_per_hole=6)
        eng = KrigingEngine(model, mid, ki, cfg, kc)
        t = np.array([45.0, 55.0, 45.0])
        p = eng.predict_one("t", t, "ED-A")
        idx = eng.neighborhood.search(t, "ED-A").indices
        ok = OrdinaryKriging3D(pts[idx][:, 0], pts[idx][:, 1],
                               pts[idx][:, 2], g[idx],
                               **model.pykrige_kwargs, exact_values=True,
                               enable_plotting=False)
        z, s = ok.execute("points", [t[0]], [t[1]], [t[2]])
        assert p.estimated_grade == pytest.approx(z[0], abs=1e-8)


def test_high_nugget_matches_pykrige():
    kc = _kc(nugget=0.5, sill=1.5)
    model, mid = build_covmodel(kc)
    eng, ki = _engine(model, kc)
    t = np.array([50.0, 50.0, 50.0])
    p = eng.predict_one("t", t, "ED-A")
    idx = eng.neighborhood.search(t, "ED-A").indices
    ok = OrdinaryKriging3D(ki.points[idx][:, 0], ki.points[idx][:, 1],
                           ki.points[idx][:, 2], ki.grades[idx],
                           **model.pykrige_kwargs, exact_values=True,
                           enable_plotting=False)
    z, s = ok.execute("points", [t[0]], [t[1]], [t[2]])
    assert p.estimated_grade == pytest.approx(z[0], abs=1e-8)
    assert p.kriging_variance == pytest.approx(s[0], abs=1e-8)


# ---------------------------------------------------------------- 精确性与纪律
def test_exact_interpolation_at_data_point():
    kc = _kc(nugget=0.0)
    model, mid = build_covmodel(kc)
    eng, ki = _engine(model, kc)
    i = 10
    t = np.asarray(ki.points[i], dtype=float)
    p = eng.predict_one("t", t, "ED-A")
    assert p.estimated_grade == pytest.approx(ki.grades[i], abs=1e-9)
    assert p.kriging_variance < 1e-9


def test_insufficient_neighbors_no_global_mean_fallback():
    kc = _kc()
    model, mid = build_covmodel(kc)
    pts, g, holes, doms = _synth_data()
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(len(pts))],
                      points=pts, grades=g, hole_ids=holes, domain_ids=doms,
                      analyte="demo", unit="", run_id="TEST")
    cfg = NeighborhoodConfig(major_range=5, semi_major_range=5,
                             minor_range=5, min_points=4, max_points=16,
                             max_samples_per_hole=4)
    eng = KrigingEngine(model, mid, ki, cfg, kc)
    p = eng.predict_one("t", np.array([500.0, 500.0, 500.0]), "ED-A")
    assert p.estimation_status == "INSUFFICIENT_NEIGHBORS"
    assert np.isnan(p.estimated_grade)


def test_negative_estimate_not_truncated():
    """负估值不得自动截断为零。"""
    kc = _kc()
    model, mid = build_covmodel(kc)
    rng = np.random.default_rng(11)
    pts = rng.uniform(0, 100, (60, 3))
    g = rng.normal(-2.0, 0.5, 60)   # 全域负品位
    holes = [f"H{i % 4}" for i in range(60)]
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(60)],
                      points=pts, grades=g, hole_ids=holes,
                      domain_ids=["ED-A"] * 60, analyte="demo", unit="",
                      run_id="TEST")
    cfg = NeighborhoodConfig(major_range=80, semi_major_range=80,
                             minor_range=80, min_points=4, max_points=24,
                             max_samples_per_hole=6)
    eng = KrigingEngine(model, mid, ki, cfg, kc)
    p = eng.predict_one("t", np.array([50.0, 50.0, 50.0]), "ED-A")
    assert p.estimation_status == "OK"
    assert p.estimated_grade < 0.0


def test_singular_duplicate_points_status():
    """全重复坐标 → 矩阵奇异 → SINGULAR 状态（不崩溃）。"""
    kc = _kc()
    model, mid = build_covmodel(kc)
    pts = np.tile(np.array([10.0, 20.0, 30.0]), (6, 1))
    g = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0])
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(6)],
                      points=pts, grades=g, hole_ids=["H0"] * 6,
                      domain_ids=["ED-A"] * 6, analyte="demo", unit="",
                      run_id="TEST")
    cfg = NeighborhoodConfig(major_range=50, semi_major_range=50,
                             minor_range=50, min_points=2, max_points=6,
                             max_samples_per_hole=6)
    eng = KrigingEngine(model, mid, ki, cfg, kc)
    p = eng.predict_one("t", np.array([10.0, 20.0, 30.0]), "ED-A")
    assert p.estimation_status in ("SINGULAR", "OK", "FAILED")
    if p.estimation_status == "OK":
        assert p.pseudo_inv_used


def test_variance_finite_nonnegative_random_targets():
    kc = _kc()
    model, mid = build_covmodel(kc)
    eng, ki = _engine(model, kc)
    rng = np.random.default_rng(5)
    targets = rng.uniform(0, 100, (20, 3))
    for i, t in enumerate(targets):
        p = eng.predict_one(f"t{i}", t, "ED-A")
        if p.estimation_status == "OK":
            assert np.isfinite(p.kriging_variance)
            assert p.kriging_variance >= -1e-9
            assert np.isfinite(p.kriging_std)


def test_cond_err_smoothing_increases_variance():
    kc_exact = _kc(cond_err=0.0)
    kc_smooth = _kc(cond_err=0.05)
    model, mid = build_covmodel(kc_exact)
    pts, g, holes, doms = _synth_data(seed=7)
    t = np.array([50.0, 50.0, 50.0])
    lam1, e1, v1, _, _ = solve_ok_system(model, pts, g, t, exact_values=True,
                                         cond_err=0.0)
    lam2, e2, v2, _, _ = solve_ok_system(model, pts, g, t, exact_values=True,
                                         cond_err=0.05)
    assert v2 > v1


def test_nonfinite_input_blocked():
    kc = _kc()
    model, mid = build_covmodel(kc)
    pts, g, holes, doms = _synth_data()
    bad = np.asarray(pts, dtype=float).copy()
    bad[0, 0] = np.nan
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(len(pts))],
                      points=bad, grades=g, hole_ids=holes, domain_ids=doms,
                      analyte="demo", unit="", run_id="TEST")
    cfg = NeighborhoodConfig(major_range=50, semi_major_range=50,
                             minor_range=50, min_points=4, max_points=16,
                             max_samples_per_hole=4)
    with pytest.raises(ValueError):
        KrigingEngine(model, mid, ki, cfg, kc)


def test_model_id_stable_for_same_config():
    c1 = _kc()
    c2 = _kc()
    assert build_covmodel(c1)[1] == build_covmodel(c2)[1]
    c3 = _kc(nugget=0.2)
    assert build_covmodel(c1)[1] != build_covmodel(c3)[1]


def test_neighbor_ids_recorded():
    kc = _kc()
    model, mid = build_covmodel(kc)
    eng, ki = _engine(model, kc)
    t = np.array([50.0, 50.0, 50.0])
    p = eng.predict_one("t", t, "ED-A")
    assert p.neighbor_count == len(p.neighbor_ids)
    assert len(set(p.neighbor_ids)) == p.neighbor_count
    assert p.distinct_hole_count <= p.neighbor_count


def test_azplunge_model_consistent_with_pykrige_bridge():
    """azplunge 转换构造的模型经 PyKrige 桥接后方向语义一致。"""
    kc = _kc(semi_major_range=20.0, minor_range=20.0,
             major_azimuth_deg=45.0, major_plunge_deg=15.0)
    model, mid = build_covmodel(kc)
    pts, g, holes, doms = _synth_data(seed=2)
    t = np.array([40.0, 40.0, 40.0])
    lam, est, var, _, _ = solve_ok_system(model, pts, g, t, exact_values=True)
    ok = OrdinaryKriging3D(pts[:, 0], pts[:, 1], pts[:, 2], g,
                           **model.pykrige_kwargs, exact_values=True,
                           enable_plotting=False)
    z, s = ok.execute("points", [t[0]], [t[1]], [t[2]])
    assert est == pytest.approx(z[0], abs=1e-8)
    assert var == pytest.approx(s[0], abs=1e-8)
