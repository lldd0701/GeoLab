"""GeoLab — Phase 3C：GemPy 模型自动化测试（10 项）。

覆盖：导入、模型初始化、界面点、产状、计算、网格有效、单元提取、
PyVista 转换、切片、保存。全部使用合成演示数据（Synthetic Demo）。
"""

import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))


@pytest.fixture(scope="module")
def demo_model():
    from geology_engine.gempy_smoke_test import build_demo_model
    return build_demo_model()


@pytest.fixture(scope="module")
def image_grid(demo_model):
    from visualization.gempy_visualization import lith_to_image_data
    geo_model, sol = demo_model
    return lith_to_image_data(geo_model, sol)


def test_01_gempy_import():
    import gempy as gp
    import gempy_engine
    import gempy_viewer
    assert gp.__version__ == "2026.0.3"
    assert gempy_engine.__version__.startswith("2026.0.3")
    assert gempy_viewer.__version__.startswith("2026.0")


def test_02_model_initialized(demo_model):
    geo_model, _ = demo_model
    assert geo_model.meta.name == "GeoLab_Phase3C_Demo"
    assert list(geo_model.grid.regular_grid.resolution) == [20, 20, 15]
    assert list(geo_model.grid.regular_grid.extent) == [0, 1000, 0, 1000, -500, 0]


def test_03_surface_points(demo_model):
    geo_model, _ = demo_model
    el = geo_model.structural_frame.structural_groups[0].elements[0]
    sp = el.surface_points
    assert sp is not None
    assert len(sp.df) == 15


def test_04_orientations(demo_model):
    geo_model, _ = demo_model
    el = geo_model.structural_frame.structural_groups[0].elements[0]
    ori = el.orientations
    assert ori is not None
    assert len(ori.df) == 1


def test_05_model_computed(demo_model):
    _, sol = demo_model
    assert sol is not None
    assert sol.raw_arrays.lith_block is not None


def test_06_output_grid_valid(demo_model):
    _, sol = demo_model
    lith = sol.raw_arrays.lith_block
    assert lith.shape == (6000,)
    assert set(np.unique(lith).tolist()) == {1, 2}
    assert not np.isnan(lith).any()


def test_07_extract_units(image_grid):
    from visualization.gempy_visualization import _unit_threshold
    for uid in (1, 2):
        sub = _unit_threshold(image_grid, uid, preference="cell")
        assert sub.n_cells > 0
        assert set(np.unique(sub.cell_data["lith_id"]).tolist()) == {uid}


def test_08_pyvista_conversion(image_grid):
    import pyvista as pv
    assert isinstance(image_grid, pv.ImageData)
    assert image_grid.dimensions == (21, 21, 16)
    assert image_grid.n_cells == 6000
    assert "lith_id" in image_grid.cell_data
    # 坐标校验：bounds 与原模型 extent 一致（保留原始坐标）
    assert list(np.round(image_grid.bounds, 3)) == [0.0, 1000.0, 0.0, 1000.0, -500.0, 0.0]


def test_09_slices(image_grid):
    h = image_grid.slice(normal="z", origin=(500.0, 500.0, -250.0))
    v = image_grid.slice(normal="y", origin=(500.0, 500.0, -250.0))
    assert h.n_points > 0
    assert v.n_points > 0
    assert set(np.unique(np.round(h["lith_id"]))).issubset({1, 2})
    assert set(np.unique(np.round(v["lith_id"]))).issubset({1, 2})


def test_10_save_model(demo_model, tmp_path):
    import gempy as gp
    geo_model, _ = demo_model
    path = tmp_path / "phase3c_demo.gempy"
    gp.save_model(geo_model, path=str(path))
    assert path.exists()
    assert path.stat().st_size > 1024
