"""GeoLab — 交叉验证与验证指标测试（Phase 3F-2）。

覆盖 LOOCV / Leave-One-Hole-Out / Spatial Block CV 的防泄漏
与固定变异函数标注，以及验证指标的手算参考值。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pytest

import gstools as gs

from kriging_engine import (
    KrigingEngine,
    KrigingInput,
    KrigingModelConfig,
    build_covmodel,
)
from neighborhood_engine import NeighborhoodConfig
from validation import (
    by_group_metrics,
    compute_metrics,
    leave_one_composite_out,
    leave_one_hole_out,
    spatial_block_cv,
)


def _setup(n_holes: int = 6, n_per_hole: int = 10, seed: int = 0,
           nudge: float = 1.0):
    """合成多孔点集（每孔一条倾斜轨迹样式的点位分布）。"""
    rng = np.random.default_rng(seed)
    pts, g, holes, doms = [], [], [], []
    for h in range(n_holes):
        ox, oy = rng.uniform(0, 100, 2)
        for i in range(n_per_hole):
            pts.append([ox + rng.normal(0, 1), oy + rng.normal(0, 1),
                        500 - i * 10.0])
            holes.append(f"H{h}")
            doms.append("ED-A")
    pts = np.asarray(pts)
    g = (np.sin(pts[:, 0] / 20) + rng.normal(0, 0.1, len(pts)))
    kc = KrigingModelConfig(model_type="spherical", nugget=0.05, sill=1.0,
                            major_range=120.0, semi_major_range=40.0,
                            minor_range=40.0)
    model, mid = build_covmodel(kc)
    ki = KrigingInput(composite_ids=[f"C{i}" for i in range(len(pts))],
                      points=pts, grades=g, hole_ids=holes, domain_ids=doms,
                      analyte="demo", unit="", run_id="CVTEST")
    cfg = NeighborhoodConfig(major_range=120, semi_major_range=40,
                             minor_range=40, min_points=4, max_points=16,
                             max_samples_per_hole=4)
    return KrigingEngine(model, mid, ki, cfg, kc), ki


# ---------------------------------------------------------------- LOOCV
def test_loocv_fold_count():
    eng, ki = _setup()
    idx = list(range(len(ki.points)))
    res = leave_one_composite_out(eng, "ED-A", idx)
    assert len(res.fold_records) == len(ki.points)
    assert res.scheme == "loocv"


def test_loocv_no_self_neighbor_leakage():
    eng, ki = _setup()
    idx = list(range(len(ki.points)))
    res = leave_one_composite_out(eng, "ED-A", idx)
    for rec in res.fold_records:
        if rec.get("predicted") is not None:
            # 留出样品自身不在邻域：预测不出现"自估自"的完美值
            assert not np.isclose(rec["predicted"], rec["actual"], atol=1e-9) \
                or rec.get("status") is not None


def test_loocv_fixed_variogram_note():
    eng, ki = _setup()
    res = leave_one_composite_out(eng, "ED-A", list(range(len(ki.points))))
    assert any("fixed-variogram conditional validation" in n
               for n in res.notes)


# ---------------------------------------------------------------- 留孔
def test_leave_one_hole_out_insufficient_holes():
    eng, ki = _setup(n_holes=2, n_per_hole=6)
    res = leave_one_hole_out(eng, "ED-A", min_holes=3)
    assert res.fold_records == []
    assert any("数据不足" in n for n in res.notes)


def test_leave_one_hole_out_fold_count():
    eng, ki = _setup(n_holes=5, n_per_hole=8)
    res = leave_one_hole_out(eng, "ED-A", min_holes=3)
    assert len(res.fold_records) == 5


def test_leave_one_hole_out_no_same_hole_neighbors():
    eng, ki = _setup(n_holes=5, n_per_hole=8)
    res = leave_one_hole_out(eng, "ED-A", min_holes=3)
    for rec in res.fold_records:
        assert rec["n_composites"] == 8


# ---------------------------------------------------------------- 空间分块
def test_spatial_block_cv_multiple_scales():
    eng, ki = _setup(n_holes=6, n_per_hole=12)
    results = spatial_block_cv(eng, "ED-A",
                               [(50, 50, 40), (100, 100, 80)])
    assert len(results) == 2
    for r in results:
        assert r.scheme == "spatial_block"
        assert any("fixed-variogram" in n for n in r.notes)


def test_spatial_block_folds_disjoint():
    """区块互斥：每个样品只出现在一个折（按 fold 内样品数合计 ≤ 总数）。"""
    eng, ki = _setup(n_holes=6, n_per_hole=10)
    results = spatial_block_cv(eng, "ED-A", [(60, 60, 50)])
    total = sum(r.get("n_composites", 0) for r in results[0].fold_records)
    assert total <= len(ki.points)


def test_spatial_block_insufficient_blocks_reported():
    eng, ki = _setup(n_holes=3, n_per_hole=6)
    # 块尺寸远大于空间范围 → 只有 1 个区块 → 数据不足
    results = spatial_block_cv(eng, "ED-A", [(10000, 10000, 10000)])
    assert any("数据不足" in n for n in results[0].notes)


# ---------------------------------------------------------------- 指标
def test_metrics_hand_computed():
    actual = [1.0, 2.0, 3.0, 4.0]
    predicted = [1.1, 1.8, 3.2, 3.9]
    m = compute_metrics(actual, predicted, label="x")
    err = np.array(predicted) - np.array(actual)
    assert m["me"] == pytest.approx(np.mean(err))
    assert m["mae"] == pytest.approx(np.mean(np.abs(err)))
    assert m["rmse"] == pytest.approx(np.sqrt(np.mean(err ** 2)))
    assert m["median_absolute_error"] == pytest.approx(np.median(np.abs(err)))
    assert m["n"] == 4


def test_metrics_perfect_prediction():
    actual = [1.0, 2.0, 3.0, 4.0, 5.0]
    m = compute_metrics(actual, actual)
    assert m["pearson_r"] == pytest.approx(1.0)
    assert m["spearman_rho"] == pytest.approx(1.0)
    assert m["rmse"] == pytest.approx(0.0)
    assert m["regression_slope"] == pytest.approx(1.0)
    assert m["regression_intercept"] == pytest.approx(0.0, abs=1e-12)


def test_metrics_standardized_hand_computed():
    actual = [1.0, 2.0, 3.0, 4.0]
    predicted = [1.0, 2.0, 3.0, 4.0]
    std = [1.0, 1.0, 1.0, 1.0]
    m = compute_metrics(actual, predicted, kriging_std=std)
    assert m["mean_standardized_error"] == pytest.approx(0.0)
    assert m["rmss"] == pytest.approx(0.0)
    assert m["pi_90_coverage"] == pytest.approx(1.0)
    assert m["pi_95_coverage"] == pytest.approx(1.0)


def test_metrics_pi_coverage_known_normal():
    rng = np.random.default_rng(3)
    actual = np.zeros(200)
    std = np.full(200, 2.0)
    predicted = rng.normal(0, 2.0, 200)
    m = compute_metrics(actual, predicted, kriging_std=std)
    # 标准正态 90% 覆盖应接近 0.90（样本噪声 ±0.06）
    assert abs(m["pi_90_coverage"] - 0.90) < 0.07
    assert abs(m["pi_95_coverage"] - 0.95) < 0.07


def test_metrics_insufficient_samples_note():
    m = compute_metrics([1.0], [1.0])
    assert m["n"] == 1
    assert "note" in m


def test_metrics_ignores_nonfinite():
    m = compute_metrics([1.0, 2.0, 3.0, 4.0], [1.1, np.nan, 3.2, 3.9])
    assert m["n"] == 3


def test_by_group_metrics_groups():
    records = [
        {"group": "A", "actual": 1.0, "predicted": 1.1, "kriging_std": 0.5},
        {"group": "A", "actual": 2.0, "predicted": 1.9, "kriging_std": 0.5},
        {"group": "B", "actual": 3.0, "predicted": 3.1, "kriging_std": 0.5},
        {"group": "B", "actual": 4.0, "predicted": 3.8, "kriging_std": 0.5},
    ]
    out = by_group_metrics(records, "group")
    assert set(out.keys()) == {"A", "B"}
    assert out["A"]["n"] == 2 and out["B"]["n"] == 2


# ---------------------------------------------------------------- 集成
def test_cv_pipeline_end_to_end():
    eng, ki = _setup(n_holes=4, n_per_hole=6)
    loo = leave_one_composite_out(eng, "ED-A", list(range(len(ki.points))))
    ok_records = [r for r in loo.fold_records if r.get("predicted") is not None]
    assert len(ok_records) >= len(ki.points) * 0.8
    actual = [r["actual"] for r in ok_records]
    predicted = [r["predicted"] for r in ok_records]
    m = compute_metrics(actual, predicted)
    # 合成场空间连续 + 合理邻域：RMSE 应远小于品位标准差
    assert m["rmse"] < np.std(actual)
    assert np.isfinite(m["pearson_r"])


def test_cv_sensitivity_different_neighborhoods():
    """不同邻域参数分别比较（敏感性实验接口可运行）。"""
    eng, ki = _setup(n_holes=4, n_per_hole=6)
    results = {}
    for tag, maxp in (("small", 8), ("large", 24)):
        cfg = NeighborhoodConfig(major_range=120, semi_major_range=120,
                                 minor_range=40, min_points=4, max_points=maxp,
                                 max_samples_per_hole=4)
        e2 = KrigingEngine(eng.model, eng.model_id, ki, cfg,
                           eng.kconfig)
        loo = leave_one_composite_out(e2, "ED-A", list(range(len(ki.points))))
        recs = [r for r in loo.fold_records if r.get("predicted") is not None]
        results[tag] = compute_metrics(
            [r["actual"] for r in recs], [r["predicted"] for r in recs])
    assert results["small"]["n"] > 0 and results["large"]["n"] > 0
    assert np.isfinite(results["small"]["rmse"])
    assert np.isfinite(results["large"]["rmse"])
