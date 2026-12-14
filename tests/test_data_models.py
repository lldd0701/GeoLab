"""GeoLab — 数据模型与读取标准化测试（合成数据）。"""

import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"

from data_engine import readers  # noqa: E402
from data_engine.schemas import AssayRow, CollarRow  # noqa: E402


def test_collar_valid_and_validation():
    c = CollarRow(hole_id="DH-1", x=1, y=2, z=3, total_depth=100,
                  coordinate_crs="EPSG:4547")
    assert c.hole_id == "DH-1"
    with pytest.raises(Exception):
        CollarRow(hole_id="DH-1", x=1, y=2, z=3, total_depth=-5)
    with pytest.raises(Exception):
        CollarRow(hole_id="  ", x=1, y=2, z=3, total_depth=5)


def test_assay_below_detection_not_zeroed():
    a = AssayRow(hole_id="H", sample_id="S1", from_depth=0, to_depth=2,
                 analyte="Mo", value=0.01, unit="%", detection_limit=0.05,
                 below_detection=True)
    assert a.value == 0.01  # 原值保留，绝不转零
    assert a.below_detection is True


def test_read_collar_csv_preserves_raw():
    rows, errors = readers.read_collar_csv(FIXTURES / "collar_good.csv")
    assert len(rows) == 2 and not errors
    assert rows[0].raw["total_depth"] == "200.0"  # 原始字符串原样保留
    assert rows[0].total_depth == 200.0            # 标准化数值


def test_read_survey_csv():
    rows, errors = readers.read_survey_csv(FIXTURES / "survey_good.csv")
    assert len(rows) == 10 and not errors
    assert rows[0].inclination_convention == "down_from_vertical"


def test_read_assay_csv_long_format_and_qualifier():
    rows, errors = readers.read_assay_csv(FIXTURES / "assay_good.csv")
    assert len(rows) == 7 and not errors
    analytes = {r.analyte for r in rows}
    assert {"Mo", "Cu", "Au"} <= analytes  # 长表多元素
    below = [r for r in rows if r.raw["value"].startswith("<")]
    assert len(below) == 1
    assert below[0].value == 0.01 and below[0].below_detection is True


def test_read_assay_parse_error_captured(tmp_path):
    """非数值化验值：行进入 parse_errors，不进入标准表，不推测。"""
    p = tmp_path / "bad_assay.csv"
    p.write_text(
        "hole_id,sample_id,from_depth,to_depth,analyte,value,unit\n"
        "H-1,S1,0,2,Mo,0.15,%\n"
        "H-1,S2,2,4,Mo,NOT_A_NUMBER,%\n",
        encoding="utf-8",
    )
    rows, errors = readers.read_assay_csv(p)
    assert len(rows) == 1
    assert len(errors) == 1
    assert errors[0]["value"] == "NOT_A_NUMBER"


def test_read_with_colmap():
    """原始字段名映射：原始列 X/Y/Z → 标准 x/y/z。"""
    import tempfile
    import os
    fd, path = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    Path(path).write_text(
        "HoleID,X,Y,Z,Depth\nDH-9,10,20,30,50\n", encoding="utf-8")
    try:
        rows, errors = readers.read_collar_csv(
            path, crs="EPSG:4547",
            colmap={"hole_id": "HoleID", "x": "X", "y": "Y", "z": "Z",
                    "total_depth": "Depth"})
        assert len(rows) == 1 and not errors
        assert rows[0].x == 10 and rows[0].total_depth == 50
        assert rows[0].coordinate_crs == "EPSG:4547"
    finally:
        Path(path).unlink(missing_ok=True)


def test_parse_qualified_number():
    from data_engine.readers import parse_qualified_number
    assert parse_qualified_number("<0.01") == (0.01, True, True)
    assert parse_qualified_number(">100") == (100.0, False, True)
    assert parse_qualified_number("0.5") == (0.5, False, False)
    assert parse_qualified_number("abc") == (None, False, False)
    assert parse_qualified_number(None) == (None, False, False)


def test_density_schema_units():
    from data_engine.schemas import DensityRow
    d = DensityRow(hole_id="H", sample_id="S", from_depth=0, to_depth=1,
                   density=2.7, density_unit="g/cm3")
    assert d.density == 2.7
    with pytest.raises(Exception):
        DensityRow(hole_id="H", sample_id="S", from_depth=0, to_depth=1,
                   density=-1.0)
