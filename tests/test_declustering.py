"""GeoLab — 3D 单元去丛集测试（Phase 3F-1）。"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pandas as pd
import pytest

from declustering_engine import (
    CellDeclusteringConfig,
    cell_declustering,
    save_declustering,
    sensitivity_analysis,
)

FIX = PROJECT_ROOT / "tests" / "fixtures"


def _grid(step=10.0):
    """4×4×4 均匀网格点。"""
    c = np.arange(0, 40, step)
    pts = np.array([[x, y, z] for x in c for y in c for z in c], dtype=float)
    vals = np.ones(len(pts))
    return pts, vals


# ------------------------------------------------------------------
# 权重正确性
# ------------------------------------------------------------------
def test_weights_sum_to_n():
    pts, vals = _grid()
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(10, 10, 10),
                                                   n_offsets=1))
    assert res.diagnostics["weight_sum"] == pytest.approx(len(pts))


def test_single_cell_all_weight_one():
    pts = np.array([[1, 1, 1], [2, 2, 2], [3, 3, 3]], dtype=float)
    vals = np.array([1.0, 2.0, 3.0])
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(100, 100, 100),
                                                   n_offsets=1))
    assert np.allclose(res.frame["declustering_weight"], 1.0)
    assert res.diagnostics["weighted_mean_all"] == pytest.approx(
        vals.mean())  # 同单元等价算术平均


def test_two_cells_weight_math():
    # 2 个样品在单元 A，1 个在单元 B；Σw = n = 3
    # → A 内 w = 3/(2*2) = 0.75，B 内 w = 3/(2*1) = 1.5
    pts = np.array([[0, 0, 0], [1, 0, 0], [100, 0, 0]], dtype=float)
    vals = np.array([0.0, 1.0, 3.0])
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(10, 10, 10),
                                                   n_offsets=1))
    w = res.frame["declustering_weight"].to_numpy()
    assert w[0] == pytest.approx(0.75)
    assert w[1] == pytest.approx(0.75)
    assert w[2] == pytest.approx(1.5)
    assert w.sum() == pytest.approx(3.0)


def test_multiple_offsets_normalized():
    pts, vals = _grid()
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(10, 10, 10),
                                                   n_offsets=3))
    assert res.diagnostics["n_offsets"] == 27
    assert res.diagnostics["weight_sum"] == pytest.approx(len(pts))


def test_different_offsets_change_weights():
    # offset 平移改变单元归属：offset=0 时前两点同单元；offset=1 时三点各占单元
    pts = np.array([[0.5, 0, 0], [1.5, 0, 0], [100, 0, 0]], dtype=float)
    vals = np.ones(3)
    r1 = cell_declustering(pts, vals,
                           CellDeclusteringConfig(cell_size=(10, 10, 10),
                                                  n_offsets=1,
                                                  origin_offsets=[(0, 0, 0)]))
    r2 = cell_declustering(pts, vals,
                           CellDeclusteringConfig(cell_size=(10, 10, 10),
                                                  n_offsets=1,
                                                  origin_offsets=[(1, 0, 0)]))
    assert not np.allclose(r1.frame["declustering_weight"],
                           r2.frame["declustering_weight"])


def test_clustered_data_gets_lower_weight():
    df = pd.read_csv(FIX / "field_clustered.csv")
    pts = df[["x", "y", "z"]].to_numpy()
    vals = df["value"].to_numpy()
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(20, 20, 20)))
    w = res.frame["declustering_weight"].to_numpy()
    in_cluster = (pts[:, 0] < 25) | (pts[:, 0] > 70)  # 两簇
    sparse = ~in_cluster
    assert w[in_cluster].mean() < w[sparse].mean()


def test_sensitivity_analysis_rows_and_fields():
    pts, vals = _grid()
    rows = sensitivity_analysis(pts, vals,
                                [(10, 10, 10), (20, 20, 20), (40, 40, 40)])
    assert len(rows) == 3
    for r in rows:
        assert "weighted_mean" in r and "mean_change_pct" in r
        assert r["weight_cv"] >= 0


def test_per_domain_independent_normalization():
    pts = np.array([[0, 0, 0], [1, 0, 0], [100, 0, 0], [101, 0, 0]],
                   dtype=float)
    vals = np.array([1.0, 2.0, 3.0, 4.0])
    doms = ["ED-01", "ED-01", "ED-02", "ED-02"]
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(10, 10, 10),
                                                   n_offsets=1),
                            domain_ids=doms)
    w = res.frame["declustering_weight"].to_numpy()
    assert w[:2].sum() == pytest.approx(2.0)
    assert w[2:].sum() == pytest.approx(2.0)
    d = res.diagnostics["per_domain"]
    assert d["ED-01"]["n_samples"] == 2 and d["ED-02"]["n_samples"] == 2


def test_invalid_input_raises():
    with pytest.raises(ValueError):
        cell_declustering(np.zeros((3, 2)), np.ones(3),
                          CellDeclusteringConfig(cell_size=(1, 1, 1)))
    with pytest.raises(ValueError):
        cell_declustering(np.zeros((3, 3)), np.ones(4),
                          CellDeclusteringConfig(cell_size=(1, 1, 1)))


def test_save_declustering_files(tmp_path):
    pts, vals = _grid()
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=(10, 10, 10)))
    paths = save_declustering(res, tmp_path, "DC-TEST")
    assert paths["parquet"].exists() and paths["csv"].exists()
    back = pd.read_parquet(paths["parquet"])
    assert len(back) == len(pts)
    assert "declustering_weight" in back.columns
