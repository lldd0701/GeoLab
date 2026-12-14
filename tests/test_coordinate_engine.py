"""GeoLab — 坐标引擎测试。"""

import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from coordinate_engine import crs as crs_mod  # noqa: E402


def test_normalize_crs_label():
    assert crs_mod.normalize_crs_label("epsg:4547") == "EPSG:4547"
    assert crs_mod.normalize_crs_label("4547") == "EPSG:4547"
    assert crs_mod.normalize_crs_label("") is None
    assert crs_mod.normalize_crs_label(None) is None


def test_supported():
    assert crs_mod.is_supported("EPSG:4547")
    assert crs_mod.is_supported("EPSG:4326")
    assert not crs_mod.is_supported("EPSG:99999")


def test_crs_axis_unit():
    assert crs_mod.crs_axis_unit("EPSG:4547") == "metre"
    assert crs_mod.crs_axis_unit("EPSG:4326") == "degree"


def test_transform_roundtrip():
    """WGS84 地理坐标 → CGCS2000 3度带投影 → 回投，位置复原。"""
    xyz = np.array([[114.0, 30.0, 50.0], [114.5, 30.5, 100.0]])
    proj = crs_mod.transform_points(xyz, "EPSG:4326", "EPSG:4547")
    assert crs_mod.crs_axis_unit("EPSG:4547") == "metre"
    back = crs_mod.transform_points(proj, "EPSG:4547", "EPSG:4326")
    assert np.allclose(back, xyz, atol=1e-6)


def test_length_unit_check():
    assert crs_mod.check_length_unit(np.array([[5000.0, 5000.0, 500.0]]),
                                    "EPSG:4547") == "OK"
    assert crs_mod.check_length_unit(np.array([[5000.0, 5000.0, 500.0]]),
                                    None) == "CRS_UNKNOWN"
