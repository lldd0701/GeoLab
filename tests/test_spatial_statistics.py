"""GeoLab — 空间定位与空间统计测试（Phase 3F-1）。"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pandas as pd
import pytest

from data_engine.readers import read_collar_csv, read_survey_csv
from spatial_statistics_engine import (
    domain_density,
    hole_spacing,
    locate_composites,
    nn_statistics,
    pair_distance_stats,
    search_distance_pair_counts,
    xyz_summary,
)
from spatial_statistics_engine.spatial_samples import SPATIAL_COLUMNS

FIX = PROJECT_ROOT / "tests" / "fixtures"


def _composites_df() -> pd.DataFrame:
    return pd.DataFrame([
        {"composite_id": "DH-001-C000", "hole_id": "DH-001",
         "from_depth": 0.0, "to_depth": 10.0, "analyte": "Mo",
         "grade": 0.164, "unit": "%", "composite_length": 10.0,
         "valid_length": 10.0, "coverage_ratio": 1.0,
         "estimation_domain_id": "ED-01", "source_sample_ids": "S01|S02|S03",
         "run_id": "E3-TEST"},
        {"composite_id": "DH-001-C001", "hole_id": "DH-001",
         "from_depth": 10.0, "to_depth": 20.0, "analyte": "Mo",
         "grade": 0.188, "unit": "%", "composite_length": 10.0,
         "valid_length": 10.0, "coverage_ratio": 1.0,
         "estimation_domain_id": "ED-01", "source_sample_ids": "S04",
         "run_id": "E3-TEST"},
        {"composite_id": "DH-002-C000", "hole_id": "DH-002",
         "from_depth": 0.0, "to_depth": 10.0, "analyte": "Mo",
         "grade": 0.5, "unit": "%", "composite_length": 10.0,
         "valid_length": 10.0, "coverage_ratio": 1.0,
         "estimation_domain_id": "ED-01", "source_sample_ids": "S10",
         "run_id": "E3-TEST"},
    ])


def _collars_surveys():
    collars, err1 = read_collar_csv(FIX / "collar_good.csv")
    surveys, err2 = read_survey_csv(FIX / "survey_good.csv")
    assert not err1 and not err2
    return collars, surveys


# ------------------------------------------------------------------
# 组合样空间定位
# ------------------------------------------------------------------
def test_locate_columns_complete():
    collars, surveys = _collars_surveys()
    res = locate_composites(_composites_df(), collars, surveys, run_id="T1")
    assert list(res.frame.columns) == SPATIAL_COLUMNS
    assert len(res.frame) == 3


def test_vertical_hole_z_equals_collar_minus_mid_md():
    collars, surveys = _collars_surveys()
    res = locate_composites(_composites_df(), collars, surveys, run_id="T2")
    row = res.frame[res.frame["composite_id"] == "DH-001-C000"].iloc[0]
    assert row["mid_md"] == pytest.approx(5.0)
    assert row["z"] == pytest.approx(500.0 - 5.0)  # 垂直孔
    assert row["x"] == pytest.approx(5000.0)
    assert row["y"] == pytest.approx(5000.0)


def test_mid_md_is_interval_midpoint():
    collars, surveys = _collars_surveys()
    res = locate_composites(_composites_df(), collars, surveys, run_id="T3")
    r = res.frame[res.frame["composite_id"] == "DH-001-C001"].iloc[0]
    assert r["mid_md"] == pytest.approx(15.0)
    assert r["z"] == pytest.approx(500.0 - 15.0)


def test_source_traceability_preserved():
    collars, surveys = _collars_surveys()
    res = locate_composites(_composites_df(), collars, surveys, run_id="T4")
    r = res.frame[res.frame["composite_id"] == "DH-001-C000"].iloc[0]
    assert r["source_sample_ids"] == "S01|S02|S03"
    assert r["run_id"] == "T4"


def test_unit_mismatch_blocks():
    collars, surveys = _collars_surveys()
    df = _composites_df()
    df.loc[2, "unit"] = "ppm"
    res = locate_composites(df, collars, surveys, run_id="T5")
    assert res.unit_errors
    assert res.frame.empty


def test_missing_trajectory_excluded():
    collars, surveys = _collars_surveys()
    df = _composites_df()
    df.loc[2, "hole_id"] = "DH-999"
    res = locate_composites(df, collars, surveys, run_id="T6")
    assert len(res.frame) == 2
    assert any(e["reason"] == "missing_trajectory"
               for e in res.excluded)


def test_extrapolation_flagged():
    collars, surveys = _collars_surveys()
    df = _composites_df()
    df.loc[0, "to_depth"] = 500.0  # 超出 DH-001 测斜末点
    res = locate_composites(df, collars, surveys, run_id="T7")
    ex = [e for e in res.excluded if e["composite_id"] == "DH-001-C000"]
    assert ex and ex[0]["reason"].startswith("extrapolated")


# ------------------------------------------------------------------
# 空间统计
# ------------------------------------------------------------------
def test_xyz_summary_hand():
    s = xyz_summary(np.array([[0, 0, 0], [10, 20, 30]]))
    assert s["n"] == 2
    assert s["x_max"] == 10 and s["z_max"] == 30
    assert s["bbox_volume"] == pytest.approx(10 * 20 * 30)


def test_nn_statistics_hand():
    # 边长为 2 的立方体 8 顶点：每个顶点最近邻距离 = 2
    pts = np.array([[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0],
                    [0, 0, 2], [2, 0, 2], [2, 2, 2], [0, 2, 2]],
                   dtype=float)
    s = nn_statistics(pts)
    assert s["nn_mean"] == pytest.approx(2.0)
    assert s["n"] == 8
    assert s["bbox_volume"] == pytest.approx(8.0)


def test_pair_distance_stats_hand():
    pts = np.array([[0, 0, 0], [3, 0, 0], [0, 4, 0], [3, 4, 0]])
    s = pair_distance_stats(pts, max_distance=10.0)
    assert s["n_pairs"] == 6
    assert s["pair_max"] == pytest.approx(5.0)
    assert s["pair_min"] == pytest.approx(3.0)


def test_pair_distance_max_distance_bounded():
    pts = np.array([[0, 0, 0], [3, 0, 0], [0, 100, 0]])
    s = pair_distance_stats(pts, max_distance=5.0)
    assert s["n_pairs"] == 1
    assert s["pair_mean"] == pytest.approx(3.0)


def test_search_distance_pair_counts_hand():
    pts = np.array([[0, 0, 0], [1, 0, 0], [10, 0, 0]])
    rows = search_distance_pair_counts(pts, radii=[2.0, 20.0])
    assert rows[0]["pair_count"] == 1
    assert rows[1]["pair_count"] == 3


def test_hole_spacing_two_holes():
    pts = np.array([[0, 0, 100], [0, 0, 90], [50, 0, 100], [50, 0, 90]])
    holes = ["A", "A", "B", "B"]
    g = hole_spacing(pts, holes)
    assert len(g) == 2
    a = g[g["hole_id"] == "A"].iloc[0]
    assert a["nearest_hole"] == "B"
    assert a["nearest_distance"] == pytest.approx(50.0)


def test_domain_density_rows():
    pts = np.array([[0, 0, 0]] * 4 + [[100, 100, 100]] * 2)
    doms = ["ED-01"] * 4 + ["ED-02"] * 2
    rows = domain_density(pts, doms)
    by_dom = {r["estimation_domain_id"]: r for r in rows}
    assert by_dom["ED-01"]["n_samples"] == 4
    assert by_dom["ED-02"]["n_samples"] == 2
    # ED-02 包围盒体积 0（单点）→ density nan 或 n=2？两点同位置体积 0
