"""GeoLab — QA/QC 规则测试（合成数据）。"""

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"

from data_engine import readers  # noqa: E402
from data_engine.schemas import (  # noqa: E402
    AssayRow,
    CollarRow,
    DensityRow,
    LithologyRow,
    SurveyRow,
)
from qaqc_engine import rules  # noqa: E402
from qaqc_engine.runner import run_qaqc  # noqa: E402


def _load_good_dataset():
    collars, e1 = readers.read_collar_csv(FIXTURES / "collar_good.csv")
    surveys, e2 = readers.read_survey_csv(FIXTURES / "survey_good.csv")
    lith, e3 = readers.read_lithology_csv(FIXTURES / "lithology_good.csv")
    assays, e4 = readers.read_assay_csv(FIXTURES / "assay_good.csv")
    assert not (e1 or e2 or e3 or e4)
    return collars, surveys, lith, assays


def _collar(hole="DH-1", x=1.0, y=2.0, z=3.0, depth=100.0, crs="EPSG:4547"):
    return CollarRow(hole_id=hole, x=x, y=y, z=z, total_depth=depth,
                     coordinate_crs=crs, elevation_datum="")


def test_clean_dataset_passes():
    collars, surveys, lith, assays = _load_good_dataset()
    result = run_qaqc(collars, surveys, lith, assays, [], [])
    assert not result.blocked
    assert result.counts["ERROR"] == 0
    assert result.counts["WARNING"] == 0
    # 低于检出限 INFO 应出现且原值保留
    info_ids = {f.rule_id for f in result.findings if f.severity == "INFO"}
    assert "ASY-005" in info_ids


def test_duplicate_hole_id():
    collars = [_collar("DH-1"), _collar("DH-1")]
    result = run_qaqc(collars, [], [], [], [], [])
    assert result.blocked
    assert any(f.rule_id == "DUP-HOLE-001" and f.severity == "ERROR"
               for f in result.findings)


def test_collar_coord_missing():
    collars = [_collar("DH-1"), _collar("DH-2", x=float("nan"))]
    result = run_qaqc(collars, [], [], [], [], [])
    assert any(f.rule_id == "CLR-001" for f in result.findings)


def test_collar_total_depth_anomaly():
    collars = [_collar("DH-1", depth=9999.0)]
    # 原始层异常（缺失 / 非数值 / <=0）在解析时被模型层拦截，进入 parse_errors
    parse_errors = [
        {"hole_id": "DH-2", "value": "", "row": {"hole_id": "DH-2"},
         "error": "ValidationError: total_depth\n  Input should be a valid number"},
        {"hole_id": "DH-3", "value": "0", "row": {"hole_id": "DH-3"},
         "error": "ValidationError: total_depth\n  Input should be greater than 0"},
    ]
    result = run_qaqc(collars, [], [], [], [], [], collar_parse_errors=parse_errors)
    assert any(f.rule_id == "CLR-002" and f.severity == "ERROR"
               for f in result.findings)   # 异常（<=0）→ ERROR
    assert any(f.rule_id == "CLR-003" and f.severity == "WARNING"
               for f in result.findings)   # 缺失 → WARNING
    assert any(f.rule_id == "CLR-004" for f in result.findings)  # 超阈值 → WARNING


def test_survey_md_and_angles():
    collars = [_collar("DH-1")]
    bad_surveys = [
        SurveyRow(hole_id="DH-1", md=0, azimuth=0, inclination=0),
        SurveyRow(hole_id="DH-1", md=0, azimuth=0, inclination=0),      # 重复
        SurveyRow(hole_id="DH-1", md=30, azimuth=360.0, inclination=0),  # 方位角越界
        SurveyRow(hole_id="DH-1", md=50, azimuth=0, inclination=200.0),  # 倾角越界
    ]
    result = run_qaqc(collars, bad_surveys, [], [], [], [])
    assert any(f.rule_id == "SUR-001" for f in result.findings)
    assert any(f.rule_id == "SUR-002" for f in result.findings)
    assert any(f.rule_id == "SUR-003" for f in result.findings)


def test_lithology_rules_no_autofill():
    collars = [_collar("DH-1", depth=100.0)]
    lith = [
        LithologyRow(hole_id="DH-1", from_depth=0, to_depth=50,
                     lithology_code="A"),
        LithologyRow(hole_id="DH-1", from_depth=50, to_depth=50,
                     lithology_code="B"),      # from>=to
        LithologyRow(hole_id="DH-1", from_depth=20, to_depth=40,
                     lithology_code="C"),      # 重叠
        LithologyRow(hole_id="DH-1", from_depth=80, to_depth=120,
                     lithology_code="D"),      # 超出孔深
    ]
    result = run_qaqc(collars, [], lith, [], [], [])
    assert any(f.rule_id == "LIT-001" for f in result.findings)
    assert any(f.rule_id == "LIT-002" for f in result.findings)
    assert any(f.rule_id == "LIT-003" for f in result.findings)
    # 间隔：仅 WARNING，且数据行未被修改（不自动补齐）
    gaps = [f for f in result.findings if f.rule_id == "LIT-004"]
    assert len(gaps) >= 1 and all(f.severity == "WARNING" for f in gaps)
    assert len(lith) == 4


def test_assay_rules():
    collars = [_collar("DH-1", depth=100.0)]
    assays = [
        AssayRow(hole_id="DH-1", sample_id="S1", from_depth=0, to_depth=5,
                 analyte="Mo", value=0.1, unit="%"),
        AssayRow(hole_id="DH-1", sample_id="S2", from_depth=0, to_depth=5,
                 analyte="Mo", value=0.2, unit="%"),      # 区间重复
        AssayRow(hole_id="DH-1", sample_id="S3", from_depth=4, to_depth=9,
                 analyte="Mo", value=0.3, unit="%"),      # 重叠
        AssayRow(hole_id="DH-1", sample_id="S4", from_depth=90, to_depth=110,
                 analyte="Mo", value=0.4, unit="%"),      # 超出孔深
        AssayRow(hole_id="DH-1", sample_id="S4", from_depth=10, to_depth=20,
                 analyte="Mo", value=0.5, unit="ppm"),    # 单位不一致 + sample 重复
        AssayRow(hole_id="DH-1", sample_id="S5", from_depth=10, to_depth=20,
                 analyte="Cu", value=0.001, unit="%", detection_limit=0.01),
    ]
    result = run_qaqc(collars, [], [], assays, [], [])
    ids = {f.rule_id for f in result.findings}
    assert "ASY-001" in ids  # 重复/重叠区间
    assert "ASY-002" in ids  # 超出孔深
    assert "ASY-003" in ids  # sample 重复（同 analyte）
    assert "ASY-007" in ids  # Mo 单位不一致 WARNING
    # 低于检出限：INFO + 原值保留
    below = [f for f in result.findings if f.rule_id == "ASY-005"]
    assert below and below[0].severity == "INFO"
    assert any(a.sample_id == "S5" and a.value == 0.001 for a in assays)


def test_assay_non_numeric_value():
    collars = [_collar("DH-1")]
    parse_errors = [{"hole_id": "DH-1", "analyte": "Mo", "value": "abc", "row": {}}]
    result = run_qaqc(collars, [], [], [], [], [], assay_parse_errors=parse_errors)
    assert any(f.rule_id == "ASY-004" and f.severity == "ERROR"
               for f in result.findings)


def test_crs_rules():
    collars = [_collar("DH-1", crs=""), _collar("DH-2", crs="EPSG:99999")]
    result = run_qaqc(collars, [], [], [], [], [])
    assert any(f.rule_id == "CRS-001" and f.severity == "WARNING"
               for f in result.findings)
    assert any(f.rule_id == "CRS-002" and f.severity == "ERROR"
               for f in result.findings)


def test_structure_and_density():
    collars = [_collar("DH-1", depth=100.0)]
    from data_engine.schemas import StructureRow
    structures = [StructureRow(hole_id="DH-1", md=150.0, structure_type="fault",
                               dip=60.0, dip_direction=90.0)]
    densities = [
        DensityRow(hole_id="DH-1", sample_id="D1", from_depth=0, to_depth=2,
                   density=2.7, density_unit="g/cm3"),
        DensityRow(hole_id="DH-1", sample_id="D2", from_depth=2, to_depth=4,
                   density=2.71, density_unit="t/m3"),  # 单位混用
    ]
    result = run_qaqc(collars, [], [], [], structures, densities)
    ids = {f.rule_id for f in result.findings}
    assert "STR-001" in ids
    assert "DEN-002" in ids  # 单位不统一 WARNING


def test_runner_save_reports(tmp_path):
    collars, surveys, lith, assays = _load_good_dataset()
    result = run_qaqc(collars, surveys, lith, assays, [], [])
    md_path, json_path = result.save(tmp_path)
    assert md_path.exists() and json_path.exists()
    text = md_path.read_text(encoding="utf-8")
    assert result.run_id in text and "通过" in text
