"""GeoLab — 组合样引擎测试（Phase 3E）。

手算基准（DH-001 Mo，L=10m，origin=0，ED-01 [0,100)/ED-02 [100,200]）：
- C[0,10) = (2×0.10 + 2×0.12 + 6×0.20)/10 = 0.164
- C[10,20) = (6×0.20 + 2×0.16 + 2×0.18)/10 = 0.188
- C[20,30) = (2×0.20 + 4×0.30)/6 = 0.266667（缺失区间 [22,26)，coverage 0.6）
- C[30,40) = 0.36；C[40,50) = 0.46；C[50,60) = 0.53（coverage 0.4）
- C[70,80) = (4×0.40 + 2×0.50)/6 = 0.433333（S22/S23 重叠，S23 裁剪为 [74,76)）
- C[80,90) = 0.30（S20 长样品跨 80/90 边界）、C[90,100) = 0.30
- S21 [96,106) 跨估值域 → MIXED 排除
- C[100,110) = 0.63（coverage 0.4）；C[190,200) = 0.70（残余 4m retain）
- S40 [180,182) 低于检出限（DL=0.02）
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pandas as pd
import pytest

from compositing_engine import (
    CompositeConfig,
    run_compositing,
    save_composites,
)
from compositing_engine.composite import PROCESSING_VERSION, composite_hole
from compositing_engine.units import UnitError, convert, default_target_unit
from data_engine.readers import read_assay_csv
from domain_engine import DomainRegistry
from domain_engine.schemas import DomainRow

FIX = str(PROJECT_ROOT / "tests" / "fixtures")


def _registry() -> DomainRegistry:
    reg = DomainRegistry()
    for d in (
        dict(domain_id="ED-01", domain_name="Upper", domain_type="ESTIMATION",
             domain_code="E1", source_type="manual_interval", confidence="high"),
        dict(domain_id="ED-02", domain_name="Lower A", domain_type="ESTIMATION",
             domain_code="E2", source_type="manual_interval", confidence="high"),
        dict(domain_id="ED-03", domain_name="Lower B", domain_type="ESTIMATION",
             domain_code="E3", source_type="manual_interval", confidence="high"),
    ):
        reg.add_domain(DomainRow(**d))
    reg.assign_interval("DH-001", 0, 100, "ED-01")
    reg.assign_interval("DH-001", 100, 193, "ED-02")
    reg.assign_interval("DH-002", 0, 150, "ED-01")
    reg.assign_interval("DH-002", 150, 300, "ED-03")
    return reg


def _mo_assays(hole="DH-001"):
    rows, errs = read_assay_csv(f"{FIX}/assay_multielement.csv")
    assert not errs
    return [r for r in rows if r.analyte == "Mo" and r.hole_id == hole]


def _composite_df(res, analyte="Mo", hole="DH-001"):
    return pd.DataFrame([r.to_dict() for r in res.rows if r.analyte == analyte
                         and r.hole_id == hole])


# ------------------------------------------------------------------
# 单位换算
# ------------------------------------------------------------------
def test_unit_conversion_percent_to_ppm():
    rec = convert(1.0, "%", "ppm")
    assert rec.converted_value == pytest.approx(10000.0)
    assert rec.factor == pytest.approx(10000.0)


def test_unit_conversion_ppm_equals_gt():
    rec = convert(100.0, "ppm", "g/t")
    assert rec.converted_value == pytest.approx(100.0)


def test_unit_conversion_roundtrip_record():
    rec = convert(0.5, "%", "%", "Mo")
    assert rec.original_unit == "%"
    assert rec.converted_value == pytest.approx(0.5)


def test_unknown_unit_raises():
    with pytest.raises(UnitError):
        convert(1.0, "oz/t", "%")
    with pytest.raises(UnitError):
        default_target_unit("U")


# ------------------------------------------------------------------
# 核心组合
# ------------------------------------------------------------------
def test_length_weighted_composite_baseline():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t1")
    df = _composite_df(res)
    expect = {0.0: 0.164, 10.0: 0.188, 20.0: 0.2666667, 30.0: 0.36,
              40.0: 0.46, 50.0: 0.53}
    for f, g in expect.items():
        row = df[df["from_depth"] == f].iloc[0]
        assert row["grade"] == pytest.approx(g, rel=1e-5)


def test_long_sample_splits_across_boundary():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t2")
    df = _composite_df(res)
    r8 = df[df["from_depth"] == 80].iloc[0]
    r9 = df[df["from_depth"] == 90].iloc[0]
    assert r8["grade"] == pytest.approx(0.30)
    assert r9["grade"] == pytest.approx(0.30)
    assert r8["valid_length"] == pytest.approx(2.0)
    assert r9["valid_length"] == pytest.approx(2.0)


def test_mixed_domain_sample_excluded():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t3")
    assert any(a.code == "MIXED_DOMAIN" for a in res.anomalies)
    df = _composite_df(res)
    assert "S21" not in "|".join(df["source_sample_ids"].astype(str).tolist())


def test_no_cross_domain_composite():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t4")
    df = _composite_df(res)
    for _, r in df.iterrows():
        if r["from_depth"] < 100:
            assert r["estimation_domain_id"] == "ED-01"
        else:
            assert r["estimation_domain_id"] == "ED-02"
        assert r["from_depth"] >= 0 and r["to_depth"] <= 200


def test_holes_composited_independently():
    reg = _registry()
    res = run_compositing(_mo_assays("DH-002"), reg,
                          CompositeConfig(composite_length_m=10), run_id="t5")
    df = _composite_df(res, hole="DH-002")
    assert (df["hole_id"] == "DH-002").all()
    r = df[df["from_depth"] == 140].iloc[0]
    assert r["grade"] == pytest.approx(0.80)
    assert r["estimation_domain_id"] == "ED-01"
    r2 = df[df["from_depth"] == 290].iloc[0]
    assert r2["grade"] == pytest.approx(1.40)
    assert r2["estimation_domain_id"] == "ED-03"


def test_raw_overlap_detected_and_clipped():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t6")
    assert any(a.code == "RAW_OVERLAP" for a in res.anomalies)
    df = _composite_df(res)
    r = df[df["from_depth"] == 70].iloc[0]
    assert r["grade"] == pytest.approx(0.4333333, rel=1e-5)
    assert r["valid_length"] == pytest.approx(6.0)


def test_missing_interval_not_bridged():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t7")
    assert any(a.code == "MISSING_INTERVAL" for a in res.anomalies)
    df = _composite_df(res)
    r = df[df["from_depth"] == 20].iloc[0]
    assert r["coverage_ratio"] == pytest.approx(0.6)
    assert r["grade"] == pytest.approx(0.2666667, rel=1e-5)


def test_coverage_ratio_and_valid_length_recorded():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t8")
    df = _composite_df(res)
    r = df[df["from_depth"] == 50].iloc[0]
    assert r["valid_length"] == pytest.approx(4.0)
    assert r["coverage_ratio"] == pytest.approx(0.4)


def test_residual_retain_default():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t9")
    df = _composite_df(res)
    r = df[df["from_depth"] == 190].iloc[0]
    assert r["composite_length"] == pytest.approx(3.0)  # 残余 3m retain
    assert r["to_depth"] == pytest.approx(193.0)
    assert r["grade"] == pytest.approx(0.70)


def test_residual_exclude():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10,
                                          residual_policy="exclude"),
                          run_id="t10")
    assert any(a.code == "RESIDUAL_EXCLUDED" for a in res.anomalies)
    df = _composite_df(res)
    assert not (df["from_depth"] == 190).any()
    kept = df[df["from_depth"] == 180].iloc[0]
    assert kept["grade"] == pytest.approx(0.66)  # S41 6m（S40 检出限排除）


def test_residual_merge_backward():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10,
                                          residual_policy="merge_backward"),
                          run_id="t11")
    df = _composite_df(res)
    merged = df[df["from_depth"] == 180].iloc[0]
    assert merged["to_depth"] == pytest.approx(193.0)
    # 合并区间 [180,193)：S41 [184,190] 6m×0.66 + S32 [190,193] 3m×0.70
    expect = (6 * 0.66 + 3 * 0.70) / 9.0
    assert merged["grade"] == pytest.approx(expect)
    assert any(a.code == "RESIDUAL_MERGED" for a in res.anomalies)


def test_below_detection_exclude_default():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t12")
    assert any(a.code == "BELOW_DL_EXCLUDED" for a in res.anomalies)
    df = _composite_df(res)
    r = df[df["from_depth"] == 180].iloc[0]
    # S40（低于检出限）被排除，C[180,190) 仅 S41 6m → 0.66
    assert r["grade"] == pytest.approx(0.66)
    assert r["valid_length"] == pytest.approx(6.0)


def test_below_detection_half_dl():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10,
                                          below_detection_policy="half_detection_limit"),
                          run_id="t13")
    df = _composite_df(res)
    r = df[df["from_depth"] == 180].iloc[0]
    # DL/2 = 0.01：S40 2m×0.01 + S41 6m×0.66 → 3.98/8
    assert r["grade"] == pytest.approx((0.02 + 3.96) / 8.0)
    assert r["valid_length"] == pytest.approx(8.0)
    assert "half_detection_limit" in r["below_detection_method"]


def test_below_detection_dl_sqrt2():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10,
                                          below_detection_policy="detection_limit_div_sqrt2"),
                          run_id="t14")
    df = _composite_df(res)
    r = df[df["from_depth"] == 180].iloc[0]
    dl = 0.02 / (2 ** 0.5)
    assert r["grade"] == pytest.approx((2 * dl + 6 * 0.66) / 8.0)
    assert r["valid_length"] == pytest.approx(8.0)


def test_minimum_coverage_drops_low_coverage():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10,
                                          minimum_coverage=0.5),
                          run_id="t15")
    assert any(a.code == "LOW_COVERAGE" for a in res.anomalies)
    df = _composite_df(res)
    assert (df["from_depth"] == 20).any()   # coverage 0.6 ≥ 0.5 → 保留
    assert not (df["from_depth"] == 80).any()  # coverage 0.2 < 0.5 → 丢弃
    assert not (df["from_depth"] == 50).any()  # coverage 0.4 < 0.5 → 丢弃


def test_composite_origin_offset():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10,
                                          composite_origin=2), run_id="t16")
    df = _composite_df(res)
    assert df["from_depth"].min() == pytest.approx(2.0)
    r = df[df["from_depth"] == 2].iloc[0]
    # [2,12)：S02 [2,4] 2m×0.12 + S03 [4,12] 8m×0.20 → 0.184
    assert r["grade"] == pytest.approx(0.184)


def test_unknown_unit_blocks_compositing():
    from data_engine.schemas import AssayRow
    reg = _registry()
    bad = [AssayRow(hole_id="DH-001", sample_id="X1", from_depth=0,
                    to_depth=2, analyte="Mo", value=0.1, unit="oz/t")]
    with pytest.raises(UnitError):
        run_compositing(bad, reg, CompositeConfig(composite_length_m=10),
                        run_id="t17")


def test_multi_element_compositing():
    reg = _registry()
    rows, errs = read_assay_csv(f"{FIX}/assay_multielement.csv")
    assert not errs
    res = run_compositing(rows, reg, CompositeConfig(composite_length_m=10),
                          run_id="t18",
                          analytes=["Mo", "Cu", "Re", "Au", "Ag"])
    analytes = {r.analyte for r in res.rows}
    assert {"Mo", "Cu", "Re", "Au", "Ag"} <= analytes


def test_ppm_converted_to_target_unit():
    reg = _registry()
    rows, errs = read_assay_csv(f"{FIX}/assay_multielement.csv")
    assert not errs
    res = run_compositing([r for r in rows if r.analyte == "Re"],
                          reg, CompositeConfig(composite_length_m=10,
                                               analyte="Re", target_unit="ppm"),
                          run_id="t19")
    assert res.rows
    r = res.rows[0]
    assert r.unit == "ppm"
    assert r.grade == pytest.approx(150.0)
    rec = [u for u in res.unit_records if u["sample_id"] == "S60"][0]
    assert rec["original_unit"] == "ppm" and rec["factor"] == 1.0


def test_source_sample_ids_and_run_id_recorded():
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="RUN-X")
    df = _composite_df(res)
    r = df[df["from_depth"] == 0].iloc[0]
    assert r["source_sample_ids"] == "S01|S02|S03"
    assert r["run_id"] == "RUN-X"
    assert r["processing_version"] == PROCESSING_VERSION


def test_save_parquet_and_csv(tmp_path):
    reg = _registry()
    res = run_compositing(_mo_assays(), reg,
                          CompositeConfig(composite_length_m=10), run_id="t20")
    paths = save_composites(res, tmp_path)
    assert paths["parquet"].exists() and paths["csv"].exists()
    back = pd.read_parquet(paths["parquet"])
    assert len(back) == len(res.rows)
    assert "grade" in back.columns and "source_sample_ids" in back.columns


def test_compositing_does_not_modify_original_assays():
    reg = _registry()
    assays = _mo_assays()
    before = [(a.sample_id, a.value, a.unit, a.from_depth) for a in assays]
    run_compositing(assays, reg, CompositeConfig(composite_length_m=10,
                                                 below_detection_policy="half_detection_limit"),
                    run_id="t21")
    after = [(a.sample_id, a.value, a.unit, a.from_depth) for a in assays]
    assert before == after
