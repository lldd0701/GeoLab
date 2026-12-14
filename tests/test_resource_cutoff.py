"""GeoLab — Phase 3H 边界品位分析测试（全部为合成数据，非真实矿床）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
import pandas as pd
import pytest

from resource_engine import (SCOPE_BLOCK, SCOPE_DOMAIN, GRADE_UNIT_PERCENT,
                             cutoff_analysis)

RUN = "H-TEST"


def mk_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """块 B0(grade 0.20, ton 100), B1 混合(域1 grade 0.04 ton 60,
    域2 grade 0.10 ton 40, 合成 0.064), B2(grade 0.06, ton 50)。"""
    block_records = pd.DataFrame([
        dict(block_id="B0", tonnage=100.0, grade=0.20),
        dict(block_id="B1", tonnage=100.0, grade=0.064),
        dict(block_id="B2", tonnage=50.0, grade=0.06),
    ])
    domain_records = pd.DataFrame([
        dict(block_id="B0", domain_id="1", tonnage=100.0),
        dict(block_id="B1", domain_id="1", tonnage=60.0),
        dict(block_id="B1", domain_id="2", tonnage=40.0),
        dict(block_id="B2", domain_id="2", tonnage=50.0),
    ])
    metals = pd.DataFrame([
        dict(block_id="B0", domain_id="1", analyte="Mo", grade=0.20,
             metal_tonnes=0.20),
        dict(block_id="B1", domain_id="1", analyte="Mo", grade=0.04,
             metal_tonnes=0.024),
        dict(block_id="B1", domain_id="2", analyte="Mo", grade=0.10,
             metal_tonnes=0.040),
        dict(block_id="B2", domain_id="2", analyte="Mo", grade=0.06,
             metal_tonnes=0.030),
    ])
    return block_records, domain_records, metals


def test_block_scope_selection():
    """BLOCK 口径：按块合成品位选矿，整块吨位计入。"""
    b, d, m = mk_inputs()
    res = cutoff_analysis(b, d, m, "Mo", GRADE_UNIT_PERCENT, [0.10],
                          scope=SCOPE_BLOCK, run_id=RUN)
    r = res[0]
    assert r.ore_tonnage == pytest.approx(100.0)          # 仅 B0
    assert r.average_grade == pytest.approx(0.20)
    assert r.metal_tonnes == pytest.approx(0.20)
    assert r.n_blocks == 1
    assert r.scope == "BLOCK"


def test_tonnage_monotone_with_cutoff():
    """cutoff 升高 → 矿石吨位不增；低 cutoff 全选。"""
    b, d, m = mk_inputs()
    res = cutoff_analysis(b, d, m, "Mo", GRADE_UNIT_PERCENT,
                          [0.0, 0.07, 0.10, 0.30],
                          scope=SCOPE_BLOCK, run_id=RUN)
    tons = [r.ore_tonnage for r in res]
    assert tons[0] == pytest.approx(250.0)                # 全部块
    assert tons[1] == pytest.approx(100.0)                # 仅 B0(0.20)
    assert tons[2] == pytest.approx(100.0)                # 仅 B0
    assert tons[3] == pytest.approx(0.0)                  # 无块
    assert all(tons[i] >= tons[i + 1] for i in range(3))


def test_domain_scope_and_filter():
    """DOMAIN 口径：以域品位选域，仅该域吨位计入；支持单域统计。"""
    b, d, m = mk_inputs()
    res = cutoff_analysis(b, d, m, "Mo", GRADE_UNIT_PERCENT, [0.08],
                          scope=SCOPE_DOMAIN, run_id=RUN)
    r = res[0]
    # 域品位 ≥0.08：B0(域1 0.20)、B1(域2 0.10)；不含 B2(0.06)、B1 域1(0.04)
    assert r.ore_tonnage == pytest.approx(100.0 + 40.0)
    assert r.average_grade == pytest.approx(
        (0.20 * 100.0 + 0.10 * 40.0) / 140.0)
    assert r.metal_tonnes == pytest.approx(0.20 + 0.040)
    assert r.n_blocks == 2
    assert r.domain_tonnage == {"1": 100.0, "2": 40.0}
    # 单域统计：域 2 口径
    res2 = cutoff_analysis(b, d, m, "Mo", GRADE_UNIT_PERCENT, [0.08],
                           scope=SCOPE_DOMAIN, domain_filter="2", run_id=RUN)
    r2 = res2[0]
    assert r2.scope_value == "2"
    assert r2.ore_tonnage == pytest.approx(40.0)
    assert r2.n_blocks == 1


def test_no_economic_assumption_labels():
    """cutoff 为测试参数：结果必须明确标注不构成经济边界结论。"""
    b, d, m = mk_inputs()
    res = cutoff_analysis(b, d, m, "Mo", GRADE_UNIT_PERCENT, [0.05],
                          scope=SCOPE_BLOCK, run_id=RUN)
    assert "不构成经济边界结论" in res[0].note
    assert "测试参数" in res[0].note


def test_multi_element_independent():
    """不同元素独立分析（同一输入换 analyte）。"""
    b, d, m = mk_inputs()
    m = m.copy()
    m["analyte"] = "Cu"
    res = cutoff_analysis(b, d, m, "Cu", GRADE_UNIT_PERCENT, [0.10],
                          scope=SCOPE_BLOCK, run_id=RUN)
    assert res[0].analyte == "Cu"
    assert res[0].ore_tonnage == pytest.approx(100.0)
