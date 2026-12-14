"""GeoLab — Phase 3B VTK/PyVista 冒烟测试。

所有几何体均为软件功能验证用的演示几何体（Demo Geometry），
不含任何虚构矿体、钻孔数据或真实地质数据。
"""

import numpy as np
import pytest

import vtk
import pyvista as pv

DEMO_TAG = "Demo Geometry"


def demo_surface():
    """演示曲面（三角网格）：z = 2 * sin(x) * cos(y)。"""
    x = np.linspace(0, 10, 41)
    y = np.linspace(0, 10, 41)
    xx, yy = np.meshgrid(x, y)
    zz = np.sin(xx) * np.cos(yy) * 2.0
    grid = pv.StructuredGrid(xx, yy, zz)
    surf = grid.extract_surface(algorithm=None).triangulate()
    surf["demo_scalar"] = surf.points[:, 2]
    return surf


def demo_image_data():
    """演示 ImageData（三维规则网格）。"""
    vol = pv.ImageData(dimensions=(30, 30, 20), spacing=(1.0, 1.0, 1.0), origin=(0.0, 0.0, 0.0))
    rng = np.random.default_rng(42)
    vol["demo_scalar"] = rng.normal(0.0, 1.0, vol.n_points)
    return vol


def test_imports():
    """1. VTK 与 PyVista 可正常导入，版本符合锁定。"""
    assert vtk.vtkVersion.GetVTKVersion() == "9.7.2"
    assert pv.__version__ == "0.49.3"
    assert np.__version__ >= "2.0"


def test_triangular_mesh():
    """2. 可创建三角网格。"""
    surf = demo_surface()
    assert surf.n_points > 0
    assert surf.n_cells > 0
    cell_types = {surf.GetCellType(i) for i in range(surf.n_cells)}
    assert cell_types <= {vtk.VTK_TRIANGLE, vtk.VTK_EMPTY_CELL}


def test_image_data():
    """3. 可创建三维规则网格 ImageData。"""
    vol = demo_image_data()
    assert vol.n_points == 30 * 30 * 20
    assert vol.n_cells == 29 * 29 * 19
    assert list(vol.extent) == [0, 29, 0, 29, 0, 19]


def test_scalar_attributes():
    """4. 可为网格添加标量属性。"""
    surf = demo_surface()
    assert "demo_scalar" in surf.array_names
    assert surf["demo_scalar"].size == surf.n_points


def test_arbitrary_slice():
    """5. 可执行任意方向切片。"""
    vol = demo_image_data()
    slc = vol.slice(normal=(1.0, 1.0, 1.0), origin=(15.0, 15.0, 9.5))
    assert slc.n_points > 0
    assert "demo_scalar" in slc.array_names


def test_threshold():
    """6. 可执行 Threshold 阈值过滤。"""
    vol = demo_image_data()
    th = vol.threshold(value=0.5, scalars="demo_scalar", preference="point")
    assert 0 < th.n_points < vol.n_points
    assert th["demo_scalar"].max() >= 0.5 - 1e-12


def test_clip():
    """7. 可执行 Clip 网格裁剪。"""
    vol = demo_image_data()
    clipped = vol.clip(normal=(0, 0, 1), origin=(0, 0, 9.5), invert=False)
    assert clipped.n_points > 0
    assert clipped.bounds[4] >= 9.5 - 1e-9


def test_bounds_and_extent():
    """8. 可提取网格边界和空间范围。"""
    surf = demo_surface()
    b = surf.bounds
    assert len(b) == 6
    assert np.all(np.isfinite(b))
    assert b[0] < b[1] and b[2] < b[3] and b[4] <= b[5]
    vol = demo_image_data()
    e = vol.extent
    assert len(e) == 6
    assert list(e) == [0, 29, 0, 29, 0, 19]


def test_mesh_stats():
    """9. 可获取网格点数、单元数和属性数组。"""
    surf = demo_surface()
    assert isinstance(surf.n_points, int) and surf.n_points > 0
    assert isinstance(surf.n_cells, int) and surf.n_cells > 0
    assert "demo_scalar" in surf.array_names
    assert DEMO_TAG == "Demo Geometry"
