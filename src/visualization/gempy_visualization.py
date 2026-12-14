"""GeoLab — Phase 3C：GemPy 结果 → PyVista 转换与三维展示（Synthetic Demo）。

将 GemPy cell-centered 规则网格结果转换为 PyVista ImageData：
- 保留原始坐标（真实 origin / spacing / extent）
- lith_id 作为 cell_data 保留
- 支持单元显隐、水平/垂直切片、离屏截图与交互查看
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pyvista as pv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCREENSHOT = str(PROJECT_ROOT / "outputs" / "renders" / "phase3c_gempy_demo.png")
MODEL_DIR = PROJECT_ROOT / "outputs" / "models" / "phase3c_demo"

UNIT_NAMES = {1: "Unit 1 (above interface)", 2: "Unit 2 (below interface)"}
UNIT_COLORS = {1: "#e0a458", 2: "#4a6fa5"}


def lith_to_image_data(geo_model, sol) -> pv.ImageData:
    """将 GemPy dense grid 解转换为 PyVista ImageData（cell-centered）。

    GemPy regular_grid.values 的排列为 Z 轴最快（ix, iy, iz 嵌套）；
    VTK ImageData 的 cell 顺序为 X 轴最快，因此做轴转置后再展平。
    """
    rg = geo_model.grid.regular_grid
    extent = np.asarray(rg.extent, dtype=float)          # [xmin, xmax, ymin, ymax, zmin, zmax]
    res = np.asarray(rg.resolution, dtype=int)           # [nx, ny, nz]
    spacing = (extent[1::2] - extent[0::2]) / res        # [dx, dy, dz]
    origin = np.array([extent[0], extent[2], extent[4]])

    lith = sol.raw_arrays.lith_block.astype(np.int16)
    arr3d = lith.reshape((res[0], res[1], res[2]))      # GemPy: z fastest
    vtk_flat = arr3d.transpose((2, 1, 0)).ravel(order="C")  # VTK: x fastest

    grid = pv.ImageData()
    grid.dimensions = (res[0] + 1, res[1] + 1, res[2] + 1)
    grid.spacing = spacing
    grid.origin = origin
    grid.cell_data["lith_id"] = vtk_flat
    return grid


def _unit_threshold(grid: pv.ImageData, unit_id: int, preference: str = "cell"):
    return grid.threshold([unit_id, unit_id], scalars="lith_id", preference=preference)


def plot_model(grid: pv.ImageData, screenshot: str | None = None,
               interactive: bool = False, show_units=(1, 2)):
    """三维展示：单元分布、双色、坐标轴、边界、切片、单元显隐开关。"""
    pl = pv.Plotter(off_screen=not interactive, window_size=[1600, 900])
    actors = {}

    for uid in sorted(show_units):
        sub = _unit_threshold(grid, uid, preference="cell")
        actors[uid] = pl.add_mesh(
            sub,
            color=UNIT_COLORS[uid],
            name=f"unit_{uid}",
            show_edges=False,
            smooth_shading=True,
            label=UNIT_NAMES[uid],
        )

    # 水平切片（z=-250，穿过界面）与垂直切片（y=500）
    slice_h = grid.slice(normal="z", origin=(500.0, 500.0, -250.0))
    slice_v = grid.slice(normal="y", origin=(500.0, 500.0, -250.0))
    for slc, name in ((slice_h, "slice_horizontal"), (slice_v, "slice_vertical")):
        for uid in sorted(show_units):
            sub = slc.threshold([uid, uid], scalars="lith_id", preference="point")
            if sub.n_points == 0:
                continue
            pl.add_mesh(sub, color=UNIT_COLORS[uid], name=f"{name}_unit{uid}",
                        show_edges=True, opacity=0.9)

    pl.add_legend(bcolor="w", face=None)
    pl.show_axes()
    pl.show_bounds(grid="back", xtitle="X (m)", ytitle="Y (m)", ztitle="Z (m)",
                   location="outer")
    pl.add_text(
        "GeoLab Phase 3C — Synthetic Demo\n"
        f"extent {grid.bounds[0]:.0f}-{grid.bounds[1]:.0f}, {grid.bounds[2]:.0f}-{grid.bounds[3]:.0f}, "
        f"{grid.bounds[4]:.0f}-{grid.bounds[5]:.0f} m\n"
        f"n_cells={grid.n_cells}",
        position="upper_left", font_size=10,
    )

    if interactive:
        for uid, actor in actors.items():
            def _toggle(flag, a=actor):
                a.SetVisibility(flag)
                pl.render()
            pl.add_checkbox_button_widget(
                _toggle, value=True, position=(5.0, 5.0 + 30.0 * uid),
                size=25, color_on="green", color_off="red",
            )
        pl.show()
    else:
        pl.camera_position = "iso"
        pl.screenshot(screenshot)
        pl.close()
    return pl


def main():
    parser = argparse.ArgumentParser(description="Phase 3C PyVista 展示")
    parser.add_argument("--screenshot", default=SCREENSHOT)
    parser.add_argument("--interactive", action="store_true",
                        help="打开交互窗口（默认离屏渲染截图）")
    args = parser.parse_args()

    sys.path.insert(0, str(PROJECT_ROOT / "src"))
    from geology_engine.gempy_smoke_test import build_demo_model  # noqa: E402

    geo_model, sol = build_demo_model()
    grid = lith_to_image_data(geo_model, sol)
    out = args.screenshot
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    plot_model(grid, screenshot=out, interactive=args.interactive)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    vti = MODEL_DIR / "lith_block.vti"
    grid.save(str(vti))
    print(f"lith grid saved : {vti}")
    print(f"n_cells={grid.n_cells}, bounds={list(np.round(grid.bounds, 2))}")
    print(f"units={sorted(np.unique(grid.cell_data['lith_id']).tolist())}")
    if not args.interactive:
        print("SCREENSHOT_OK ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
