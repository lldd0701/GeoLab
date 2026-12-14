"""GeoLab — 品位统计引擎测试（Phase 3E）。"""

from __future__ import annotations

import math
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pytest
from scipy import stats as sps

from grade_statistics_engine import (
    DeclusteringInterface,
    capping_sensitivity,
    correlation_matrix,
    cumulative_frequency,
    describe,
    detect_high_grades,
    histogram,
    weighted_quantile,
)

VALUES = [0.10, 0.12, 0.20, 0.30, 0.40, 0.50, 0.60, 1.00, 1.50, 5.00]
LENGTHS = [2.0] * 10


def test_describe_basics_vs_numpy():
    s = describe(VALUES)
    v = np.asarray(VALUES, dtype=float)
    assert s["n"] == 10
    assert s["min"] == pytest.approx(0.10)
    assert s["max"] == pytest.approx(5.00)
    assert s["mean"] == pytest.approx(v.mean())
    assert s["std"] == pytest.approx(v.std())
    assert s["median"] == pytest.approx(np.median(v))
    assert s["cv"] == pytest.approx(v.std() / v.mean())
    assert s["weighted"] is False


def test_describe_length_weighted():
    s = describe(VALUES, LENGTHS)
    assert s["total_length"] == pytest.approx(20.0)
    assert s["weighted"] is True
    assert s["mean"] == pytest.approx(np.average(VALUES, weights=LENGTHS))


def test_weighted_quantile_reference():
    q = weighted_quantile(VALUES, LENGTHS, 0.5)
    assert q == pytest.approx(np.median(VALUES))


def test_percentiles_p10_p90_p99():
    s = describe(VALUES)
    # 手算参考（H&F 加权分位数，等权，n=10）：
    # cw=(i+0.5)/10 → p10 落在 v0(0.10) 与 v1(0.12) 之间
    assert s["p10"] == pytest.approx(0.11)
    assert s["p50"] == pytest.approx(0.45)
    assert s["p90"] == pytest.approx(3.25)
    assert s["p99"] == pytest.approx(5.00)


def test_skewness_kurtosis_vs_scipy():
    s = describe(VALUES)
    assert s["skewness"] == pytest.approx(sps.skew(VALUES, bias=False), rel=1e-6)
    assert s["kurtosis"] == pytest.approx(sps.kurtosis(VALUES, bias=False), rel=1e-6)


def test_histogram_shape_and_weighting():
    h = histogram(VALUES, LENGTHS, bins=5)
    assert len(h["counts"]) == 5
    assert sum(h["counts"]) == pytest.approx(sum(LENGTHS))


def test_cumulative_frequency_monotonic():
    c = cumulative_frequency(VALUES)
    assert c["values"][0] == pytest.approx(0.10)
    assert c["cum_freq"][-1] == pytest.approx(1.0)
    assert all(b >= a for a, b in zip(c["cum_freq"], c["cum_freq"][1:]))


def test_correlation_matrix_diagonal_and_range():
    m = correlation_matrix({"Mo": VALUES, "Cu": [v * 2 for v in VALUES]})
    assert m.shape == (2, 2)
    assert m.loc["Mo", "Cu"] == pytest.approx(1.0)  # 完全线性相关
    assert m.loc["Mo", "Mo"] == pytest.approx(1.0)


def test_high_grade_detection_only_flags():
    before = list(VALUES)
    flagged = detect_high_grades(VALUES, 97.5)
    assert flagged["n_flagged"] >= 1
    assert flagged["values"] == [5.00]  # 仅 5.0 超 P97.5
    assert list(VALUES) == before  # 原始数据未变


def test_capping_sensitivity_table():
    rows = capping_sensitivity(VALUES, LENGTHS, candidates=(99.0, 95.0, 90.0))
    assert len(rows) == 3
    mean0 = np.mean(VALUES)
    for r in rows:
        assert r["mean_before"] == pytest.approx(mean0)
        capped = np.clip(VALUES, None, r["cap_value"])
        assert r["mean_after"] == pytest.approx(capped.mean())
        assert r["n_capped"] == int(np.sum(np.asarray(VALUES) > r["cap_value"]))
    # 截顶只会降低（或持平）均值
    assert rows[0]["mean_change_pct"] <= 0


def test_capping_never_modifies_input():
    v = list(VALUES)
    capping_sensitivity(v, LENGTHS, candidates=(99.0, 95.0))
    assert v == VALUES


def test_declustering_stub_not_implemented():
    d = DeclusteringInterface()
    with pytest.raises(NotImplementedError):
        d.decluster_weights()


def test_describe_empty_guard():
    assert describe([])["n"] == 0
    assert histogram([]) == {"error": "empty"}
    assert capping_sensitivity([]) == []


def test_length_weighted_mean_reference():
    # 独立参考：手工加权
    v = [0.2, 0.4, 0.8]
    l = [1.0, 2.0, 1.0]
    s = describe(v, l)
    expect = (0.2 * 1 + 0.4 * 2 + 0.8 * 1) / 4.0
    assert s["mean"] == pytest.approx(expect)
    assert s["total_length"] == pytest.approx(4.0)
