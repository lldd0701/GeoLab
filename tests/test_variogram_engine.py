"""GeoLab — 变异函数引擎测试（Phase 3F-1）。

合成场（tests/fixtures，SRF 固定种子生成）：
- field_iso_spherical: range 30, sill 1.0, nugget 0.05
- field_anisotropic:   X 向 range 80, Y/Z 15
- field_high_nugget:   nugget 0.5
- field_short_range:   range 8
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pandas as pd
import pytest

from variogram_engine import (
    VariogramConfig,
    aggregate_downhole,
    azplunge_to_vector,
    compute_all_directions,
    compute_experimental_variogram,
    cressie_semivariance,
    downhole_variogram,
    fit_models,
    matherson_semivariance,
)

FIX = PROJECT_ROOT / "tests" / "fixtures"


def _field(name: str) -> tuple[np.ndarray, np.ndarray]:
    df = pd.read_csv(FIX / f"{name}.csv")
    return df[["x", "y", "z"]].to_numpy(), df["value"].to_numpy()


BASE = VariogramConfig(lag_distance=5.0, max_lag=60.0)


# ------------------------------------------------------------------
# 方向向量与半方差公式
# ------------------------------------------------------------------
def test_azplunge_vector_math():
    v = azplunge_to_vector(90.0, 0.0)   # 正东
    assert np.allclose(v, [1.0, 0.0, 0.0], atol=1e-9)
    v = azplunge_to_vector(0.0, 0.0)    # 正北
    assert np.allclose(v, [0.0, 1.0, 0.0], atol=1e-9)
    v = azplunge_to_vector(0.0, 90.0)   # 竖直向下
    assert np.allclose(v, [0.0, 0.0, -1.0], atol=1e-9)


def test_matherson_hand():
    assert matherson_semivariance(np.array([1.0, -1.0])) == pytest.approx(0.5)
    assert matherson_semivariance(np.array([2.0])) == pytest.approx(2.0)


def test_cressie_hand():
    # 4 个差值 ±1：|d|^0.5 均值 = 1 → 0.5*1^4/(0.457+0.494/4)
    d = np.array([1.0, -1.0, 1.0, -1.0])
    expect = 0.5 / (0.457 + 0.494 / 4.0)
    assert cressie_semivariance(d) == pytest.approx(expect)


# ------------------------------------------------------------------
# 实验变异函数（GSTools）
# ------------------------------------------------------------------
def test_omnidirectional_output_columns():
    pts, vals = _field("field_iso_spherical")
    df = compute_experimental_variogram(pts, vals, BASE)
    assert list(df.columns) == ["lag_center", "semivariance", "pair_count",
                                "direction", "estimator", "domain_id",
                                "analyte"]
    assert (df["pair_count"] >= 0).all()
    assert df["pair_count"].sum() > 0
    assert df["direction"].iloc[0] == "omnidirectional"


def test_estimators_matheron_vs_cressie_differ():
    pts, vals = _field("field_iso_spherical")
    m = compute_experimental_variogram(pts, vals, BASE)
    c = compute_experimental_variogram(
        pts, vals, VariogramConfig(lag_distance=5.0, max_lag=60.0,
                                   estimator="cressie"))
    assert not np.allclose(m["semivariance"], c["semivariance"])


def test_isotropic_field_grows_with_lag():
    pts, vals = _field("field_iso_spherical")
    df = compute_experimental_variogram(pts, vals, BASE)
    df = df[df["pair_count"] > 0]
    assert df["semivariance"].iloc[0] < df["semivariance"].max()


def test_anisotropic_direction_contrast():
    pts, vals = _field("field_anisotropic")
    out = compute_all_directions(
        pts, vals, BASE,
        [(90.0, 0.0, "dirX"), (0.0, 0.0, "dirY"), (None, 0.0, "omni")])
    x = out[out["direction"] == "dirX"]
    y = out[out["direction"] == "dirY"]
    merged = x.merge(y, on="lag_center", suffixes=("_x", "_y"))
    merged = merged[(merged["pair_count_x"] > 10) &
                    (merged["pair_count_y"] > 10)]
    mid = merged[(merged["lag_center"] >= 15) &
                 (merged["lag_center"] <= 30)]
    assert len(mid) >= 2
    # X 向（长变程）在这些 lag 的半方差应低于 Y 向（短变程）
    assert mid["semivariance_x"].mean() < mid["semivariance_y"].mean()


def test_high_nugget_first_lag_larger():
    pts1, v1 = _field("field_iso_spherical")
    pts2, v2 = _field("field_high_nugget")
    g1 = compute_experimental_variogram(pts1, v1, BASE)
    g2 = compute_experimental_variogram(pts2, v2, BASE)
    first1 = g1[g1["pair_count"] > 0]["semivariance"].iloc[0]
    first2 = g2[g2["pair_count"] > 0]["semivariance"].iloc[0]
    assert first2 > first1


def test_short_range_reaches_sill_faster():
    pts1, v1 = _field("field_iso_spherical")
    pts2, v2 = _field("field_short_range")
    g1 = compute_experimental_variogram(pts1, v1, BASE)
    g2 = compute_experimental_variogram(pts2, v2, BASE)
    a = g1[(g1["lag_center"] <= 10) & (g1["pair_count"] > 10)]
    b = g2[(g2["lag_center"] <= 10) & (g2["pair_count"] > 10)]
    assert b["semivariance"].mean() > a["semivariance"].mean()


def test_sampling_reproducible_with_seed():
    pts, vals = _field("field_iso_spherical")
    cfg = VariogramConfig(lag_distance=5.0, max_lag=60.0,
                          sampling_size=300, seed=7)
    r1 = compute_experimental_variogram(pts, vals, cfg)
    r2 = compute_experimental_variogram(pts, vals, cfg)
    assert np.allclose(r1["semivariance"], r2["semivariance"])
    assert np.array_equal(r1["pair_count"], r2["pair_count"])


def test_pair_counts_within_bounds():
    pts, vals = _field("field_iso_spherical")
    df = compute_experimental_variogram(pts, vals, BASE)
    n = len(pts)
    assert df["pair_count"].sum() <= n * (n - 1) / 2


def test_missing_coordinates_blocked():
    pts, vals = _field("field_iso_spherical")
    pts[0, 0] = np.nan
    with pytest.raises(ValueError):
        compute_experimental_variogram(pts, vals, BASE)


def test_insufficient_samples_blocked():
    with pytest.raises(ValueError):
        compute_experimental_variogram(np.zeros((1, 3)), np.zeros(1), BASE)


# ------------------------------------------------------------------
# Downhole Variogram
# ------------------------------------------------------------------
def _downhole_frame():
    """两个垂直孔，各 4 个样品（mid_md 0/10/20/30 与 0/10/20/30）。"""
    rows = []
    for hole, x in (("A", 0.0), ("B", 100.0)):
        for i, g in enumerate([0.1, 0.2, 0.3, 0.4]):
            rows.append({"hole_id": hole, "mid_md": i * 10.0,
                         "grade": g, "x": x, "y": 0.0, "z": 500 - i * 10,
                         "estimation_domain_id": "ED-01",
                         "composite_id": f"{hole}-{i}"})
    return pd.DataFrame(rows)


def test_downhole_pairs_same_hole_only():
    df = _downhole_frame()
    out = downhole_variogram(df, lag_distance=10.0, max_lag=30.0)
    # 每孔内 4 样品 → 每 lag 内配对：同孔 md 差 = 10 的有 3 对 ×2 孔 = 6 对
    first = out[(out["lag_center"] == 10.0) &
                (out["estimator"] == "matheron")]
    assert first["pair_count"].sum() == 6  # 3 对/孔 × 2 孔，不跨孔
    # 跨孔空间距离（100m）绝不出现在 downhole 配对中
    assert (out["pair_count"] >= 0).all()


def test_downhole_hand_math():
    df = pd.DataFrame([
        {"hole_id": "A", "mid_md": 0.0, "grade": 0.0,
         "estimation_domain_id": "ED-01"},
        {"hole_id": "A", "mid_md": 10.0, "grade": 2.0,
         "estimation_domain_id": "ED-01"},
        {"hole_id": "A", "mid_md": 20.0, "grade": 4.0,
         "estimation_domain_id": "ED-01"},
    ])
    out = downhole_variogram(df, lag_distance=10.0, max_lag=20.0)
    r = out[(out["lag_center"] == 10.0)].iloc[0]
    # 配对：(0,10) diff=2、(10,20) diff=2 → γ = mean(0.5*4) = 2
    assert r["semivariance"] == pytest.approx(2.0)
    assert r["pair_count"] == 2


def test_downhole_domain_filter():
    df = _downhole_frame()
    df.loc[4:, "estimation_domain_id"] = "ED-02"
    out = downhole_variogram(df, lag_distance=10.0, max_lag=30.0,
                             domain_id="ED-01")
    assert (out["domain_id"] == "ED-01").all()
    first = out[(out["lag_center"] == 10.0) &
                (out["estimator"] == "matheron")]
    assert first["pair_count"].sum() == 3  # 仅孔 A 前 4 样


def test_aggregate_downhole_weights_by_pairs():
    df = _downhole_frame()
    out = downhole_variogram(df, lag_distance=10.0, max_lag=30.0)
    agg = aggregate_downhole(out)
    first = agg[agg["lag_center"] == 10.0].iloc[0]
    assert first["pair_count"] == 6


# ------------------------------------------------------------------
# 理论拟合
# ------------------------------------------------------------------
def _isotropic_lags():
    pts, vals = _field("field_iso_spherical")
    df = compute_experimental_variogram(pts, vals, BASE)
    df = df[df["pair_count"] > 10]
    return df["lag_center"].to_numpy(), df["semivariance"].to_numpy()


def test_fit_models_parameter_bounds():
    lags, gamma = _isotropic_lags()
    fits = fit_models(lags, gamma, max_lag=60.0)
    assert len(fits) == 3
    for f in fits:
        assert f.range_ > 0
        assert f.nugget >= 0
        assert f.sill > f.nugget
        assert np.isfinite(f.r2)
        assert f.n_points == len(lags)


def test_fit_range_within_reasonable_scale():
    lags, gamma = _isotropic_lags()
    fits = fit_models(lags, gamma, max_lag=60.0)
    for f in fits:
        # 合成场真值 range=30，允许 5~120 的宽松范围
        assert 5.0 <= f.range_ <= 120.0


def test_fit_curve_and_residuals():
    lags, gamma = _isotropic_lags()
    fits = fit_models(lags, gamma, max_lag=60.0)
    for f in fits:
        assert len(f.fitted_curve) == len(lags)
        assert f.residual_rms >= 0
        assert f.method == "scipy-leastsq(trf)"


def test_fit_manual_parameters_recorded():
    lags, gamma = _isotropic_lags()
    mask = np.isfinite(gamma) & (gamma > 0)
    lags, gamma = lags[mask], gamma[mask]
    fits = fit_models(lags, gamma, max_lag=60.0,
                      manual={"spherical": {"sill": 1.0, "range": 30.0,
                                            "nugget": 0.05}})
    f = fits[0]
    assert f.manual is True
    assert f.nugget == pytest.approx(0.05)
    assert f.sill == pytest.approx(1.0)
    assert f.range_ == pytest.approx(30.0)
    # r2 手动计算应与直接计算一致：γ(h)=nugget+var·(1−ρ(h))
    rho = np.where(lags < 30.0,
                   1.0 - 1.5 * (lags / 30.0) + 0.5 * (lags / 30.0) ** 3, 0.0)
    pred = 0.05 + 0.95 * (1.0 - rho)
    ss_res = np.sum((gamma - pred) ** 2)
    ss_tot = np.sum((gamma - gamma.mean()) ** 2)
    assert f.r2 == pytest.approx(1.0 - ss_res / ss_tot)


def test_fit_insufficient_points_returns_empty():
    assert fit_models(np.array([1.0]), np.array([0.5]), max_lag=10.0) == []
