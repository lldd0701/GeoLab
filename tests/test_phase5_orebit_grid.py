"""Phase 5 Orebit 网格导出的回归测试。

背景：`cell_centers()` 曾用 meshgrid(indexing="ij") 的 C 序展平（k 最快），
而 `pyvista.ImageData.cell_data` 的单元编号是 i 最快。两者错位会把岩性/
蚀变/距离场整体打散——三维里矿脉单元"散成一片"，厚度方向展布 91 m，
而真实矿脉仅约 3.5 m 厚。本测试锁定顺序契约。
"""
from __future__ import annotations

import numpy as np
import pyvista as pv

from run_engine.phase5_orebit01_pipeline import GRID_RES, cell_centers

EXTENT = [682306.4, 682766.6, 9242543.6, 9243483.0, 534.0, 961.0]


def _image() -> pv.ImageData:
    nx, ny, nz = GRID_RES
    return pv.ImageData(
        dimensions=(nx + 1, ny + 1, nz + 1),
        spacing=((EXTENT[1] - EXTENT[0]) / nx,
                 (EXTENT[3] - EXTENT[2]) / ny,
                 (EXTENT[5] - EXTENT[4]) / nz),
        origin=(EXTENT[0], EXTENT[2], EXTENT[4]))


def test_cell_centers_match_vtk_cell_order():
    """中心点顺序必须与 VTK 单元编号逐点一致。"""
    centers = cell_centers(EXTENT, GRID_RES)
    vtk_centers = _image().cell_centers().points
    assert centers.shape == vtk_centers.shape
    assert np.abs(centers - vtk_centers).max() < 1e-6


def test_x_varies_fastest():
    """VTK 顺序下 x 变化最快，z 最慢。"""
    centers = cell_centers(EXTENT, GRID_RES)
    assert centers[1, 0] != centers[0, 0]          # 相邻单元 x 不同
    assert centers[1, 1] == centers[0, 1]          # y 相同
    nx, ny, _ = GRID_RES
    step = nx * ny                                  # 跨一层 z
    assert centers[step, 2] > centers[0, 2]
    assert centers[step, 0] == centers[0, 0]


def test_class_field_keeps_spatial_continuity():
    """把一组"矿脉面"单元按索引写回网格，位置必须仍在一张薄片上。

    用解析平面 dist=|x-中间| 造一个 1.76 m 厚的假矿脉，验证 写入→读出
    后单元的厚度方向展布仍是亚单元级，而不是被拉成几十米的散点。
    """
    nx, ny, nz = GRID_RES
    centers = cell_centers(EXTENT, GRID_RES)
    thickness = 1.76
    class_arr = (np.abs(centers[:, 0] - np.median(centers[:, 0]))
                 <= thickness).astype(np.int8)

    img = _image()
    img.cell_data["lith_class"] = class_arr
    back = np.asarray(img.cell_data["lith_class"])
    assert np.array_equal(back, class_arr)

    # 读回后按空间位置取单元，展布应仍是"薄片"
    pts = img.cell_centers().points[back == 1]
    assert len(pts) > 100
    sigma = np.linalg.svd(pts - pts.mean(0), compute_uv=False) / np.sqrt(len(pts))
    assert sigma[-1] < 5.0, f"厚度方向展布 {sigma[-1]:.1f} m，疑似索引错位"
