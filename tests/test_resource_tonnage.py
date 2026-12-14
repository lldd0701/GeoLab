"""GeoLab — Phase 3H 吨位与金属量测试（全部为合成数据，非真实矿床）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
import pandas as pd
import pytest

from resource_engine import (GRADE_UNIT_GT, GRADE_UNIT_PERCENT,
                             aggregate_domain_summaries, compute_domain_metals,
                             compute_domain_resources, total_summary)

RUN = "H-TEST"


def mk_blocks() -> pd.DataFrame:
    """4 块：B0 单域、B1 混合（0.6/0.4）、B2 单域、B3 单域（域缺密度）。
    另含一个 inactive 父块 P9（已细分，不得计量）与其 2 个子块。"""
    rows = [
        dict(block_id="B0", is_active=True, is_leaf=True, block_volume=100.0,
             dominant_domain_id="1"),
        dict(block_id="B1", is_active=True, is_leaf=True, block_volume=200.0,
             dominant_domain_id="1"),
        dict(block_id="B2", is_active=True, is_leaf=True, block_volume=50.0,
             dominant_domain_id="2"),
        dict(block_id="B3", is_active=True, is_leaf=True, block_volume=80.0,
             dominant_domain_id="3"),          # 域 3 无密度 → NULL
        dict(block_id="P9", is_active=False, is_leaf=False,
             block_volume=1000.0, dominant_domain_id="1"),   # inactive 父块
        dict(block_id="S9a", is_active=True, is_leaf=True, block_volume=500.0,
             dominant_domain_id="1"),
        dict(block_id="S9b", is_active=True, is_leaf=True, block_volume=500.0,
             dominant_domain_id="1"),
    ]
    return pd.DataFrame(rows)


def mk_fractions() -> pd.DataFrame:
    return pd.DataFrame([
        dict(block_id="B0", domain_id="1", volume_fraction=1.0),
        dict(block_id="B1", domain_id="1", volume_fraction=0.6),
        dict(block_id="B1", domain_id="2", volume_fraction=0.4),
        dict(block_id="B2", domain_id="2", volume_fraction=1.0),
        dict(block_id="B3", domain_id="3", volume_fraction=1.0),
        dict(block_id="P9", domain_id="1", volume_fraction=1.0),  # 不得计量
        dict(block_id="S9a", domain_id="1", volume_fraction=1.0),
        dict(block_id="S9b", domain_id="1", volume_fraction=1.0),
    ])


DENSITY = {"1": 2.5, "2": 3.0}


def test_only_active_leaves_counted():
    """只计量 active leaf：inactive 父块 P9 排除，其子块正常计入。"""
    recs, audit = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    ids = {r.block_id for r in recs}
    assert "P9" not in ids                       # inactive 父块被排除
    assert "S9a" in ids and "S9b" in ids         # 子块计入
    assert audit["n_skipped_inactive"] == 1
    assert audit["conserved"] is True


def test_tonnage_formula_and_mixed_domain():
    """吨位=体积×密度；混合域按占比分域、各域单独保留。"""
    recs, _ = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    by = {(r.block_id, r.domain_id): r for r in recs}
    assert by[("B0", "1")].effective_volume == pytest.approx(100.0)
    assert by[("B0", "1")].tonnage == pytest.approx(250.0)
    assert by[("B1", "1")].effective_volume == pytest.approx(120.0)
    assert by[("B1", "1")].tonnage == pytest.approx(300.0)
    assert by[("B1", "2")].effective_volume == pytest.approx(80.0)
    assert by[("B1", "2")].tonnage == pytest.approx(240.0)
    # 两个域的结果均保留
    assert {r.domain_id for r in recs if r.block_id == "B1"} == {"1", "2"}


def test_null_density_discipline():
    """域无真实密度 → tonnage=None；UNASSIGNED 体积 → tonnage=None。"""
    recs, _ = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    by = {(r.block_id, r.domain_id): r for r in recs}
    assert by[("B3", "3")].density is None
    assert by[("B3", "3")].tonnage is None
    assert by[("B3", "3")].density_status == "NULL_DOMAIN_NOT_CONFIGURED"


def _mk_domain_estimates() -> pd.DataFrame:
    rows = []
    for bid, dom, frac, grade in (("B0", "1", 1.0, 1.0),
                                  ("B1", "1", 0.6, 0.5),
                                  ("B1", "2", 0.4, 2.0),
                                  ("B2", "2", 1.0, 1.5),
                                  ("B3", "3", 1.0, 1.0)):
        rows.append(dict(block_id=bid, estimation_domain_id=dom,
                         domain_volume_fraction=frac, estimated_grade=grade,
                         estimation_status="OK", analyte="Mo"))
    return pd.DataFrame(rows)


def test_metal_percent_formula():
    """百分数品位：Metal = Tonnes × Grade/100。"""
    recs, _ = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    metals = compute_domain_metals(recs, _mk_domain_estimates(),
                                   {"Mo": GRADE_UNIT_PERCENT}, RUN)
    by = {(m.block_id, m.domain_id): m for m in metals}
    assert by[("B0", "1")].metal_tonnes == pytest.approx(250.0 * 1.0 / 100.0)
    assert by[("B1", "1")].metal_tonnes == pytest.approx(300.0 * 0.5 / 100.0)
    assert by[("B1", "2")].metal_tonnes == pytest.approx(240.0 * 2.0 / 100.0)


def test_metal_gt_formula():
    """g/t 品位：Metal = Tonnes × Grade/1,000,000。"""
    recs, _ = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    metals = compute_domain_metals(recs, _mk_domain_estimates(),
                                   {"Mo": GRADE_UNIT_GT}, RUN)
    by = {(m.block_id, m.domain_id): m for m in metals}
    assert by[("B0", "1")].metal_tonnes == pytest.approx(
        250.0 * 1.0 / 1_000_000.0)


def test_null_metal_when_no_grade_or_tonnage():
    """品位缺失（无域估值）或吨位缺失 → metal=None。"""
    recs, _ = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    est = _mk_domain_estimates()
    est = est[est["block_id"] != "B2"]            # B2 域估值缺失
    metals = compute_domain_metals(recs, est, {"Mo": GRADE_UNIT_PERCENT}, RUN)
    by = {(m.block_id, m.domain_id): m for m in metals}
    assert by[("B2", "2")].grade is None
    assert by[("B2", "2")].metal_tonnes is None
    assert by[("B2", "2")].grade_source == "NULL_NO_ESTIMATE"
    assert by[("B3", "3")].tonnage is None
    assert by[("B3", "3")].metal_tonnes is None   # 吨位 NULL → 金属量 NULL


def test_aggregate_and_total():
    """域汇总 + 全域汇总（吨位加权平均品位、金属量求和）。"""
    recs, _ = compute_domain_resources(
        mk_blocks(), mk_fractions(), DENSITY, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    metals = compute_domain_metals(recs, _mk_domain_estimates(),
                                   {"Mo": GRADE_UNIT_PERCENT}, RUN)
    sums = aggregate_domain_summaries(recs, metals, RUN)
    by = {s.domain_id: s for s in sums}
    # 域 1 吨位 = B0(100×2.5) + B1(120×2.5) + S9a(500×2.5) + S9b(500×2.5)
    assert by["1"].total_tonnage == pytest.approx(250.0 + 300.0 + 1250.0
                                                  + 1250.0)
    # 精确断言：域 1 金属量 = B0(250×1%) + B1(300×0.5%)，S9a/S9b 无估值行不计
    assert by["1"].metal["Mo"] == pytest.approx(2.5 + 1.5)
    assert by["1"].grade["Mo"] == pytest.approx(
        (1.0 * 250.0 + 0.5 * 300.0) / 550.0)
    assert by["2"].total_tonnage == pytest.approx(240.0 + 150.0)
    assert by["2"].metal["Mo"] == pytest.approx(
        240.0 * 2.0 / 100.0 + 150.0 * 1.5 / 100.0)
    assert by["3"].total_tonnage is None
    total = total_summary(sums)
    assert total["total_tonnage_t"] == pytest.approx(3050.0 + 390.0)
    assert total["metal_tonnes"]["Mo"] == pytest.approx(4.0 + 7.05)


def test_unassigned_volume_not_counted():
    """UNASSIGNED 域体积保留记录但 tonnage=NULL，不进入汇总吨位。"""
    blocks = pd.DataFrame([
        dict(block_id="U1", is_active=True, is_leaf=True, block_volume=100.0,
             dominant_domain_id=None)])
    fracs = pd.DataFrame([
        dict(block_id="U1", domain_id="UNASSIGNED", volume_fraction=0.3),
        dict(block_id="U1", domain_id="1", volume_fraction=0.7)])
    recs, _ = compute_domain_resources(
        blocks, fracs, {"1": 2.5}, "DRY_BULK_DENSITY",
        "DOMAIN_MEAN_FROM_SAMPLES", RUN)
    by = {(r.block_id, r.domain_id): r for r in recs}
    assert by[("U1", "UNASSIGNED")].tonnage is None
    assert by[("U1", "1")].tonnage == pytest.approx(70.0 * 2.5)
