"""GeoLab — Phase 3D：钻孔轨迹三维可视化（Synthetic Demo）。

- 轨迹按 Minimum Curvature 折线显示
- 按 Hole_ID 显示/隐藏（交互模式复选框）
- 按岩性编码着色 / 按 Mo 品位着色（--color-by）
- 交互模式支持点击查询（显示孔号、MD、坐标）
- 支持与 Phase 3C 地质模型（lith_block.vti）叠加显示

演示钻孔为代码内合成几何（Synthetic Demo），位于 Phase 3C 模型范围内，
仅用于软件功能验证，不代表真实矿床。不得修改 Phase 3C 原模型文件。
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pyvista as pv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from data_engine.schemas import AssayRow, CollarRow, SurveyRow  # noqa: E402
from drillhole_engine.trajectory import build_trajectory, trajectory_polyline  # noqa: E402

RENDER_DIR = PROJECT_ROOT / "outputs" / "renders"
LITH_MODEL_VTI = PROJECT_ROOT / "outputs" / "models" / "phase3c_demo" / "lith_block.vti"

LITH_COLORS = {"OVB": "#c9a05c", "SKN": "#7a9e6b", "POR": "#9a7bb5"}
LITH_NAMES = {"OVB": "Overburden", "SKN": "Skarn", "POR": "Porphyry"}

# 合成演示孔（模型范围 0-1000 / 0-1000 / -500-0 内）
DEMO_HOLES = [
    # (hole_id, collar_xyz, surveys [(md, azimuth, inclination)], lithology [(from,to,code)], mo [(from,to,value)])
    ("DEMO-01", (300.0, 200.0, 0.0),
     [(0, 0, 0), (100, 0, 0), (200, 0, 0), (300, 0, 0), (400, 0, 0), (450, 0, 0)],
     [(0, 80, "OVB"), (80, 200, "SKN"), (200, 450, "POR")],
     [(80, 82, 0.05), (180, 182, 0.12), (300, 302, 0.35), (420, 422, 0.8)]),
    ("DEMO-02", (600.0, 200.0, 0.0),
     [(0, 20, 0), (100, 20, 0), (200, 25, 45), (300, 25, 45), (380, 30, 90)],
     [(0, 100, "OVB"), (100, 250, "SKN"), (250, 380, "POR")],
     [(90, 92, 0.03), (190, 192, 0.18), (290, 292, 0.55)]),
    ("DEMO-03", (600.0, 700.0, 0.0),
     [(0, 0, 0), (60, 0, 0), (160, 18, 90), (260, 18, 180), (360, 18, 270)],
     [(0, 70, "OVB"), (70, 360, "SKN")],
     [(150, 152, 0.06), (250, 252, 0.28), (340, 342, 0.42)]),
]


def demo_dataset():
    collars, surveys, liths, assays = [], [], [], []
    for hid, cxyz, surv, lith, mo in DEMO_HOLES:
        collars.append(CollarRow(hole_id=hid, x=cxyz[0], y=cxyz[1], z=cxyz[2],
                                 total_depth=max(s[0] for s in surv),
                                 coordinate_crs="EPSG:4547", elevation_datum="EGM2008"))
        for md, azi, inc in surv:
            surveys.append(SurveyRow(hole_id=hid, md=float(md), azimuth=float(azi),
                                     inclination=float(inc),
                                     inclination_convention="down_from_vertical",
                                     azimuth_reference="true_north"))
        for f, t, code in lith:
            liths.append((hid, f, t, code))
        for f, t, v in mo:
            assays.append(AssayRow(hole_id=hid, sample_id=f"{hid}-{f:03.0f}",
                                   from_depth=float(f), to_depth=float(t),
                                   analyte="Mo", value=float(v), unit="%",
                                   detection_limit=0.01))
    return collars, surveys, liths, assays


def _lith_at(liths, hid, md):
    for (h, f, t, code) in liths:
        if h == hid and f <= md < t:
            return code
    return None


def _mo_at(assays, hid, md):
    for a in assays:
        if a.hole_id == hid and a.from_depth <= md < a.to_depth:
            return a.value
    return np.nan


def build_lines(color_by="lithology"):
    collars, surveys, liths, assays = demo_dataset()
    lines, infos = [], []
    for c in collars:
        sv = [s for s in surveys if s.hole_id == c.hole_id]
        traj = build_trajectory(c, sv)
        pts = trajectory_polyline(traj, step=4.0)
        mds = np.linspace(traj.md_first, traj.md_last, pts.shape[0])
        line = pv.lines_from_points(pts)
        if color_by == "mo":
            vals = np.array([_mo_at(assays, c.hole_id, m) for m in mds])
            line["Mo_grade"] = vals
        else:
            codes = [_lith_at(liths, c.hole_id, m) for m in mds]
            line["lith_code"] = [cc or "N/A" for cc in codes]
        lines.append((c.hole_id, traj, line))
    return lines


def _runs(mask):
    """布尔序列中的连续 True 段起止索引（用于按岩性分段建线）。"""
    out = []
    start = None
    for i, m in enumerate(mask):
        if m and start is None:
            start = i
        if not m and start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(mask)))
    return out


def plot_drillholes(color_by="lithology", screenshot=None, interactive=False):
    lines = build_lines(color_by)
    pl = pv.Plotter(off_screen=not interactive, window_size=[1600, 900])
    actors = {}

    if color_by == "mo":
        cmap = "plasma"
        for hid, traj, line in lines:
            actors[hid] = pl.add_mesh(
                line, scalars="Mo_grade", cmap=cmap, nan_color="lightgrey",
                line_width=6, label=hid, scalar_bar_args={"title": "Mo (%)"},
            )
    else:
        legend_added = set()
        for hid, traj, line in lines:
            pts = line.points
            codes = np.array(line["lith_code"])
            line_actor = None
            for code, color in LITH_COLORS.items():
                for a, b in _runs(codes == code):
                    seg = pv.lines_from_points(pts[a:b])
                    lbl = f"{code} = {LITH_NAMES.get(code, code)}"
                    if lbl not in legend_added:
                        legend_added.add(lbl)
                    else:
                        lbl = None
                    act = pl.add_mesh(seg, color=color, line_width=6, label=lbl)
                    if line_actor is None:
                        line_actor = act
            # 未编录岩性段（N/A）：灰色
            na_runs = _runs(codes == "N/A")
            for a, b in na_runs:
                act = pl.add_mesh(pv.lines_from_points(pts[a:b]),
                                  color="lightgrey", line_width=6)
                if line_actor is None:
                    line_actor = act
            actors[hid] = line_actor
        pl.add_legend(bcolor="w")

    # Phase 3C 模型叠加（只读加载，不修改原文件）
    if LITH_MODEL_VTI.exists():
        model = pv.read(str(LITH_MODEL_VTI))
        sub2 = model.threshold([2, 2], scalars="lith_id", preference="cell")
        pl.add_mesh(sub2, color="#4a6fa5", opacity=0.12, show_scalar_bar=False)

    pl.show_axes()
    pl.show_bounds(grid="back", xtitle="X (m)", ytitle="Y (m)", ztitle="Z (m)")
    pl.add_text(
        "GeoLab Phase 3D — Drillholes (Synthetic Demo)\n"
        f"color by: {color_by}",
        position="upper_left", font_size=10,
    )

    if interactive:
        pick_text = pl.add_text("click a drillhole to query", position="lower_left")
        def on_pick(picked):
            if picked is None or picked.point is None:
                return
            x, y, z = picked.point
            hid = None
            for h, traj, line in lines:
                pos = traj.positions
                d = np.linalg.norm(pos - np.array([x, y, z]), axis=1)
                if d.min() < 50.0:
                    hid = h
                    md = traj._mds[int(d.argmin())]
                    break
            pick_text.SetText(
                0,
                f"picked: {hid or '?'}  md={md if hid else '?'}  "
                f"xyz=({x:.1f}, {y:.1f}, {z:.1f})",
            )
            pl.render()
        pl.enable_point_picking(callback=on_pick, show_message=False)
        for i, hid in enumerate(actors):
            def _toggle(flag, a=actors[hid]):
                a.SetVisibility(flag)
                pl.render()
            pl.add_checkbox_button_widget(
                _toggle, value=True, position=(5.0, 5.0 + 30.0 * i),
                size=25, color_on="green", color_off="red",
            )
        pl.show()
    else:
        pl.camera_position = "iso"
        pl.screenshot(screenshot)
        pl.close()
    return pl


def main():
    parser = argparse.ArgumentParser(description="Phase 3D 钻孔轨迹可视化")
    parser.add_argument("--color-by", choices=("lithology", "mo"), default="lithology")
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--screenshot", default=None)
    args = parser.parse_args()
    out = args.screenshot or str(
        RENDER_DIR / f"phase3d_drillholes_{args.color_by}.png")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    plot_drillholes(color_by=args.color_by, screenshot=out,
                    interactive=args.interactive)
    if not args.interactive:
        print("SCREENSHOT_OK ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
