"""GeoLab — 块体模型三维可视化（Phase 3G-1，PyVista/VTK）。

功能：
- 规则块体网格、父块/子块层级展示；
- 按地质域（Lithology/Estimation Domain）着色；
- 混合域块、未赋值块单独显示；
- 显示/隐藏指定地质域；
- 单击查询 block_id（交互模式）；
- 查看块体中心坐标、尺寸、体积（pick 回调）；
- 水平/垂直切片（clip）、局部放大（clip_box）。

纪律：禁止在渲染中修改原始块体坐标。
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from .export import blocks_to_vtu
from .schemas import BlockRecord


def build_block_mesh(blocks: Sequence[BlockRecord]):
    """块体 → PyVista UnstructuredGrid（复用导出器，不修改原坐标）。"""
    import pyvista as pv
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = blocks_to_vtu(blocks, Path(td) / "tmp.vtu")
        return pv.read(str(p))


def domain_colors(blocks: Sequence[BlockRecord],
                  color_by: str = "dominant_domain_id"):
    """按域着色映射（None→灰、混合→橙、未赋值→浅灰）。"""
    from .schemas import DOMAIN_CONFLICT, DOMAIN_MIXED, DOMAIN_UNASSIGNED
    palette = {}
    idx = 0
    base = ["tab:blue", "tab:green", "tab:red", "tab:purple", "tab:cyan",
            "tab:orange", "tab:brown", "tab:pink"]
    for b in blocks:
        key = getattr(b, color_by)
        if key is None or key in (DOMAIN_UNASSIGNED, DOMAIN_MIXED,
                                  DOMAIN_CONFLICT):
            continue
        if key not in palette:
            palette[key] = base[idx % len(base)]
            idx += 1
    palette[DOMAIN_UNASSIGNED] = "#cccccc"
    palette[DOMAIN_MIXED] = "#ff8c00"
    palette[DOMAIN_CONFLICT] = "#d62728"
    return palette


def add_blocks_to_plotter(plotter, mesh, blocks: Sequence[BlockRecord],
                          color_by: str = "dominant_domain_id",
                          opacity: float = 0.85, show_legend: bool = True,
                          domain_filter: Optional[set] = None) -> dict:
    """按域分组添加块体（支持域过滤显示/隐藏）。返回 {域: actor}。"""
    from .schemas import DOMAIN_CONFLICT, DOMAIN_MIXED, DOMAIN_UNASSIGNED
    palette = domain_colors(blocks, color_by)
    actors = {}
    for key, color in palette.items():
        if domain_filter is not None and key not in domain_filter:
            continue
        mask = np.zeros(mesh.n_cells, dtype=bool)
        for ci, b in enumerate(blocks):
            v = getattr(b, color_by) or DOMAIN_UNASSIGNED
            mask[ci] = v == key
        if not mask.any():
            continue
        sub = mesh.extract_cells(np.flatnonzero(mask))
        actors[key] = plotter.add_mesh(sub, color=color, opacity=opacity,
                                       label=str(key), show_edges=False)
    if show_legend and actors:
        plotter.add_legend()
    return actors


def render_scalar_scene(blocks: Sequence[BlockRecord], values: np.ndarray,
                        out_png: Path, cmap: str = "viridis",
                        clim: Optional[tuple] = None, title: str = "",
                        window_size=(1400, 900),
                        clip_plane: Optional[tuple] = None,
                        clip_box: Optional[Sequence[float]] = None,
                        nan_color: str = "#bbbbbb",
                        nan_label: str = "未估值") -> Path:
    """按连续标量（品位/克里金方差等）着色渲染块体场景。

    values 与 blocks 顺序对齐；NaN/None 的块以 nan_color 单独渲染。
    只读块记录，不修改原始块体坐标。
    """
    import pyvista as pv
    vals = np.asarray(values, dtype=float)
    if len(vals) != len(blocks):
        raise ValueError("values 长度须与 blocks 一致")
    blocks = list(blocks)
    valid = np.isfinite(vals)
    selected = list(blocks)
    # 切片/局部放大（中心过滤，保留全部单元数据）
    if clip_box is not None:
        box = list(clip_box)
        sel = np.array([box[0] <= b.centroid_x <= box[1]
                        and box[2] <= b.centroid_y <= box[3]
                        and box[4] <= b.centroid_z <= box[5]
                        for b in selected])
        valid &= sel
    if clip_plane is not None:
        origin, normal = clip_plane
        o = np.asarray(origin, dtype=float)
        n = np.asarray(normal, dtype=float)
        n = n / np.linalg.norm(n)
        sel = np.array([np.dot([b.centroid_x, b.centroid_y, b.centroid_z] - o,
                               n) > 0 for b in selected])
        valid &= sel
    plotter = pv.Plotter(off_screen=True, window_size=window_size)
    if valid.any():
        mesh = build_block_mesh([b for b, v in zip(selected, valid) if v])
        arr = vals[valid]
        plotter.add_mesh(mesh, scalars=arr, cmap=cmap, clim=clim,
                         opacity=0.9, show_edges=False,
                         scalar_bar_args={"title": title or "value"})
    if (~valid).any():
        mesh_nan = build_block_mesh(
            [b for b, v in zip(selected, valid) if not v])
        plotter.add_mesh(mesh_nan, color=nan_color, opacity=0.55,
                         label=nan_label)
        plotter.add_legend()
    if title:
        plotter.add_text(title, font_size=12)
    plotter.show_bounds(grid=True, xtitle="X (Easting)", ytitle="Y (Northing)",
                        ztitle="Z (Elevation)")
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    plotter.show(screenshot=str(out_png))
    plotter.close()
    return out_png


def render_block_scene(blocks: Sequence[BlockRecord], out_png: Path,
                       color_by: str = "dominant_domain_id",
                       window_size=(1400, 900),
                       clip_plane: Optional[tuple] = None,
                       clip_box: Optional[Sequence[float]] = None,
                       title: str = "") -> Path:
    """离屏渲染块体场景（可选切片与局部放大）。

    切片/局部放大通过过滤块列表实现（保留全部单元数据，且不修改
    原始块体坐标）；未过滤的渲染路径同样只读块记录。
    """
    import pyvista as pv
    selected = list(blocks)
    # 局部放大：仅保留中心在盒内的块
    if clip_box is not None:
        box = list(clip_box)   # xmin,xmax,ymin,ymax,zmin,zmax
        selected = [b for b in selected
                    if box[0] <= b.centroid_x <= box[1]
                    and box[2] <= b.centroid_y <= box[3]
                    and box[4] <= b.centroid_z <= box[5]]
    # 切片：仅保留中心在平面正向一侧的块
    if clip_plane is not None:
        origin, normal = clip_plane
        o = np.asarray(origin, dtype=float)
        n = np.asarray(normal, dtype=float)
        n = n / np.linalg.norm(n)
        selected = [b for b in selected
                    if np.dot([b.centroid_x, b.centroid_y, b.centroid_z] - o,
                              n) > 0]
    mesh = build_block_mesh(selected)
    plotter = pv.Plotter(off_screen=True, window_size=window_size)
    add_blocks_to_plotter(plotter, mesh, selected, color_by=color_by)
    if title:
        plotter.add_text(title, font_size=12)
    plotter.show_bounds(grid=True, xtitle="X (Easting)", ytitle="Y (Northing)",
                        ztitle="Z (Elevation)")
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    plotter.show(screenshot=str(out_png))
    plotter.close()
    return out_png


def interactive_block_viewer(blocks: Sequence[BlockRecord],
                             color_by: str = "dominant_domain_id") -> None:
    """交互模式：单击查询 block_id / 中心坐标 / 尺寸 / 体积。

    调用方式：python -c "from block_model_engine.visualization import
    interactive_block_viewer; ..."（在 GUI 桌面运行，弹出窗口）。
    """
    import pyvista as pv
    mesh = build_block_mesh(blocks)
    plotter = pv.Plotter()
    add_blocks_to_plotter(plotter, mesh, blocks, color_by=color_by)

    by_id = {b.block_id: b for b in blocks}

    def _pick_cb(picked):
        cid = picked.get("cell_id") if isinstance(picked, dict) else None
        if cid is None:
            return
        bid = mesh.cell_data["block_id"][cid]
        b = by_id[bid]
        if b is not None:
            plotter.add_text(
                f"{bid}\n"
                f"center=({b.centroid_x:.1f}, {b.centroid_y:.1f}, "
                f"{b.centroid_z:.1f})\n"
                f"size=({b.size_x:.1f}, {b.size_y:.1f}, {b.size_z:.1f}) "
                f"vol={b.block_volume:.1f}",
                name="info", font_size=11)

    plotter.enable_cell_picking(callback=_pick_cb, through=False)
    plotter.add_text("单击块体查询 block_id / 中心 / 尺寸 / 体积（Esc 退出）",
                     font_size=10, position="lower_left")
    plotter.show()
