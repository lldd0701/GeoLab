"""GeoLab — Phase 3H 密度模块测试（全部为合成数据，非真实矿床）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
import pandas as pd
import pytest

from resource_engine import (DENSITY_BASIS_DRY_BULK,
                             DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
                             DENSITY_METHOD_DOMAIN_MEAN_SAMPLES,
                             DensityConfig, assign_domain_densities,
                             density_frame_stats, density_map,
                             flag_density_outliers)


def mk_frame() -> pd.DataFrame:
    rng = np.random.default_rng(7)
    rows = []
    for dom, mu in (("1", 2.65), ("2", 2.85)):
        for i in range(20):
            rows.append({"hole_id": f"H{i % 5}", "sample_id": f"S{dom}-{i}",
                         "from_depth": 10.0 * i, "to_depth": 10.0 * i + 2.0,
                         "density": float(mu + rng.normal(0, 0.05)),
                         "density_unit": "g/cm3",
                         "measurement_method": "pycnometer",
                         "estimation_domain_id": dom})
    return pd.DataFrame(rows)


def test_domain_stats_synthetic():
    """按域统计密度样品（合成数据）。"""
    df = mk_frame()
    stats = density_frame_stats(df, "estimation_domain_id")
    by = {s.domain_id: s for s in stats}
    assert set(by) == {"1", "2"}
    assert by["1"].n == 20 and by["2"].n == 20
    assert abs(by["1"].mean - 2.65) < 0.1
    assert abs(by["2"].mean - 2.85) < 0.1
    assert by["1"].std > 0
    assert by["1"].density_basis == DENSITY_BASIS_DRY_BULK


def test_outlier_flagging_no_deletion():
    """异常检查只打标：物理越界 + 域内 k·σ，不删除、不截断。"""
    df = mk_frame()
    df.loc[len(df)] = {"hole_id": "HX", "sample_id": "SX1",
                       "from_depth": 0.0, "to_depth": 2.0, "density": 9.9,
                       "density_unit": "g/cm3", "measurement_method": "",
                       "estimation_domain_id": "1"}
    df.loc[len(df)] = {"hole_id": "HX", "sample_id": "SX2",
                       "from_depth": 0.0, "to_depth": 2.0, "density": 0.7,
                       "density_unit": "g/cm3", "measurement_method": "",
                       "estimation_domain_id": "2"}
    cfg = DensityConfig(physical_bounds=(1.0, 4.5), outlier_k=3.0)
    flagged, summary = flag_density_outliers(df, "estimation_domain_id", cfg)
    assert summary["1"]["n_physical_outliers"] == 1      # 9.9 越物理界
    assert summary["2"]["n_physical_outliers"] == 1      # 0.7 低于下界
    assert len(flagged) == len(df)                       # 未删除
    assert flagged["is_physical_outlier"].sum() == 2


def test_audited_method_requires_parameters():
    """AUDITED 方法必须显式提供域密度与审核人，禁止回退假设值。"""
    with pytest.raises(ValueError):
        DensityConfig(method=DENSITY_METHOD_AUDITED_DOMAIN_MEAN).validate()
    cfg = DensityConfig(method=DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
                        audited_domain_densities={"1": 2.66})
    with pytest.raises(ValueError):
        cfg.validate()                                   # 缺审核人
    cfg.reviewer = "QP-Demo"
    cfg.validate()


def test_audited_missing_domain_stays_null():
    """AUDITED 赋值：无经审核参数的域 → density=None（NULL 纪律）。"""
    df = mk_frame()
    stats = density_frame_stats(df, "estimation_domain_id")
    cfg = DensityConfig(method=DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
                        audited_domain_densities={"1": 2.66},
                        reviewer="QP-Demo", audited_note="合成审核参数")
    recs = assign_domain_densities(stats, cfg, run_id="R")
    by = {r.domain_id: r for r in recs}
    assert by["1"].density == pytest.approx(2.66)
    assert by["1"].audited is True
    assert by["2"].density is None                       # 无参数 → NULL
    assert by["2"].audited is True                       # 记录仍然存在
    m = density_map(recs)
    assert "2" not in m                                  # None 不入 map


def test_from_samples_method_records_source():
    """FROM_SAMPLES：密度取样品统计均值并记录来源/样本量/标准差。"""
    df = mk_frame()
    stats = density_frame_stats(df, "estimation_domain_id")
    cfg = DensityConfig(method=DENSITY_METHOD_DOMAIN_MEAN_SAMPLES)
    recs = assign_domain_densities(stats, cfg, run_id="R")
    by = {r.domain_id: r for r in recs}
    assert by["1"].n_samples == 20
    assert by["1"].density == pytest.approx(by["1"].sample_mean)
    assert by["1"].sample_std > 0
    assert by["1"].audited is False
    assert "异常值已标记未剔除" in by["1"].note
    m = density_map(recs)
    assert abs(m["1"] - 2.65) < 0.1 and abs(m["2"] - 2.85) < 0.1


def test_unit_passthrough():
    """密度口径与单位随记录传递（g/cm3 与 t/m3 数值一致但必须注明）。"""
    df = mk_frame()
    stats = density_frame_stats(df, "estimation_domain_id",
                                density_unit="g/cm3")
    recs = assign_domain_densities(stats, DensityConfig(
        method=DENSITY_METHOD_DOMAIN_MEAN_SAMPLES), run_id="R")
    assert all(r.density_unit == "g/cm3" for r in recs)
    assert all(r.density_basis == DENSITY_BASIS_DRY_BULK for r in recs)
