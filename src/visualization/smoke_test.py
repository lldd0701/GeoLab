"""GeoLab — Phase 3B 三维可视化冒烟测试（Demo Geometry）。

创建演示场景：三角网格表面 + 连续色标 + 坐标轴 + 空间范围文本。
先尝试离屏渲染输出截图；失败则回退到 Windows 桌面交互渲染。
所有几何体均为软件功能验证用演示几何体，非真实地质数据。
"""

import sys
import traceback
from pathlib import Path

import numpy as np
import pyvista as pv

OUT = str(Path(__file__).resolve().parents[2] / "outputs" / "renders" / "phase3b_smoke.png")
DEMO_TAG = "Demo Geometry — 仅用于软件功能验证，非真实地质数据"


def build_demo_scene():
    """构建演示曲面：z = 2 * sin(x) * cos(y)，并附加标量属性。"""
    x = np.linspace(0, 10, 61)
    y = np.linspace(0, 10, 61)
    xx, yy = np.meshgrid(x, y)
    zz = np.sin(xx) * np.cos(yy) * 2.0
    grid = pv.StructuredGrid(xx, yy, zz)
    surf = grid.extract_surface(algorithm=None).triangulate()
    surf["demo_scalar"] = surf.points[:, 2]
    return surf


def add_actors(pl, surf):
    """网格表面、连续色标、坐标轴、空间范围文本。"""
    pl.add_mesh(
        surf,
        scalars="demo_scalar",
        cmap="viridis",
        scalar_bar_args={"title": "Demo Scalar", "vertical": True},
        show_edges=False,
        smooth_shading=True,
    )
    pl.show_axes()
    b = surf.bounds
    info = (
        f"{DEMO_TAG}\n"
        f"bounds: [{b[0]:.2f}, {b[1]:.2f}, {b[2]:.2f}, {b[3]:.2f}, {b[4]:.2f}, {b[5]:.2f}]\n"
        f"n_points={surf.n_points}  n_cells={surf.n_cells}\n"
        "mouse: rotate / zoom / pan"
    )
    pl.add_text(info, position="upper_left", font_size=10)


def main():
    surf = build_demo_scene()

    # 尝试 1：离屏渲染
    try:
        pl = pv.Plotter(off_screen=True, window_size=[1280, 800])
        add_actors(pl, surf)
        pl.camera_position = "xy"
        pl.screenshot(OUT)
        pl.close()
        print("SCREENSHOT_OK mode=offscreen ->", OUT)
        return 0
    except Exception as e1:
        print("offscreen failed:", type(e1).__name__, str(e1)[:400])
        print(traceback.format_exc())

    # 尝试 2：Windows 桌面交互渲染
    try:
        pl = pv.Plotter(off_screen=False, window_size=[1280, 800])
        add_actors(pl, surf)
        pl.camera_position = "xy"
        pl.show(interactive=False, auto_close=False)
        pl.screenshot(OUT)
        pl.close()
        print("SCREENSHOT_OK mode=interactive ->", OUT)
        return 0
    except Exception as e2:
        print("interactive failed:", type(e2).__name__, str(e2)[:400])
        print(traceback.format_exc())

    print("SCREENSHOT_FAILED ->", OUT)
    return 2


if __name__ == "__main__":
    sys.exit(main())
