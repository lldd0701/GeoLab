"""Visualization Service：把已有成果构建为可交互 PyVista 场景。

所有场景只读历史成果文件；同时支持：
- 浏览器客户端渲染（PyVistaLocalView 导出几何）；
- 服务端渲染快照（离屏 plotter.screenshot → PNG，兼容选项）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import numpy as np
import pyvista as pv

from web_app.project_service import ProjectService

ANALYTES = ["Mo", "Cu", "Re", "Au", "Ag"]

BLOCK_COLOR_FIELDS = [
    "dominant_domain_id",
    *[f"grade_{a}" for a in ANALYTES],
    "krig_var_Mo",
    "krig_std_Mo",
    "volume",
    "is_active",
]

FIELD_LABELS = {
    "dominant_domain_id": "地质域",
    "grade_Mo": "Mo 品位",
    "grade_Cu": "Cu 品位",
    "grade_Re": "Re 品位",
    "grade_Au": "Au 品位",
    "grade_Ag": "Ag 品位",
    "krig_var_Mo": "Mo 克里金方差",
    "krig_std_Mo": "Mo 克里金标准差",
    "volume": "块体积",
    "is_active": "活跃状态",
}


def _make_plotter() -> pv.Plotter:
    pl = pv.Plotter(off_screen=True, window_size=(1024, 768))
    pl.set_background("#15171c")
    return pl


def _field_values(mesh: pv.DataSet, field: str) -> np.ndarray:
    if field in mesh.cell_data:
        vals = np.asarray(mesh.cell_data[field])
    elif field in mesh.point_data:
        vals = np.asarray(mesh.point_data[field])
    else:
        vals = np.full(mesh.n_cells, np.nan)
    return vals


class BlockScene:
    """块体模型场景：颜色映射 / 域过滤 / 剖切 / 单体查询 / 快照。"""

    def __init__(self, service: ProjectService, run_id: str | None = None):
        self.service = service
        self.run_id = run_id or service.latest_run("block_tables")
        self.mesh: pv.DataSet | None = None
        self.plotter = _make_plotter()
        self.on_change: Callable[[], None] = lambda: None
        self._block_actor = "blocks"
        self._slice_actor = "slice"
        self._highlight_actor = "highlight"
        self._current_field = "grade_Mo"
        self._domains: list[str] = []
        self._slice: tuple[str, float] | None = None
        vtu = service.block_vtu_path(self.run_id)
        if vtu is not None:
            try:
                self.mesh = pv.read(str(vtu))
            except Exception:
                self.mesh = None
        if self.mesh is not None:
            self._refresh()

    # ------------------------------------------------------------ 信息
    def available(self) -> bool:
        return self.mesh is not None and self.mesh.n_cells > 0

    def info(self) -> dict[str, Any]:
        if not self.available():
            return {"available": False, "run_id": self.run_id,
                    "note": "块体模型未生成"}
        mesh = self.mesh
        doms = sorted({str(v) for v in np.unique(
            mesh.cell_data.get("dominant_domain_id", [])) if str(v) != "nan"})
        return {
            "available": True,
            "run_id": self.run_id,
            "n_cells": int(mesh.n_cells),
            "color_fields": BLOCK_COLOR_FIELDS,
            "field_labels": FIELD_LABELS,
            "domains": doms,
            "bounds": [float(x) for x in mesh.bounds],
        }

    def field_range(self, field: str) -> tuple[float, float]:
        vals = _field_values(self.mesh, field)
        vals = vals[np.isfinite(vals)]
        if vals.size == 0:
            return (0.0, 1.0)
        return (float(vals.min()), float(vals.max()))

    # ------------------------------------------------------------ 渲染
    def _domain_mask(self, mesh: pv.DataSet) -> pv.DataSet:
        if not self._domains:
            return mesh
        dom = np.asarray(mesh.cell_data.get("dominant_domain_id", []))
        mask = np.isin(dom.astype(str), self._domains)
        return mesh.extract_cells(np.flatnonzero(mask)) if mask.any() else mesh

    def _add_block_mesh(self, mesh: pv.DataSet) -> None:
        field = self._current_field
        vals = _field_values(mesh, field)
        if field == "dominant_domain_id":
            ann = {float(d): f"域 {d}" for d in
                   sorted({str(v) for v in np.unique(vals)
                           if np.isfinite(float(v))})}
            kwargs = dict(scalars=field, cmap="Set2", clim=(0.5, 3.5),
                          annotations=ann, show_scalar_bar=False)
        elif field == "is_active":
            kwargs = dict(scalars=field, cmap="coolwarm", clim=(-0.5, 1.5),
                          scalar_bar_args={"title": "active"})
        else:
            lo, hi = self.field_range(field)
            kwargs = dict(scalars=field, cmap="viridis", clim=(lo, hi),
                          scalar_bar_args={"title": field})
        self.plotter.add_mesh(mesh, name=self._block_actor, nan_color="#3a3f47",
                              show_edges=False, **kwargs)

    def _refresh(self) -> None:
        if not self.available():
            return
        self.plotter.remove_actor(self._block_actor)
        self._add_block_mesh(self._domain_mask(self.mesh))
        self._apply_slice()
        if self.plotter.render_window is not None:
            self.plotter.render()

    # ------------------------------------------------------------ 操作
    def set_color(self, field: str) -> None:
        if field not in BLOCK_COLOR_FIELDS:
            raise ValueError(f"未知着色字段: {field}")
        self._current_field = field
        self._refresh()
        self.on_change()

    def set_domains(self, domains: list[str]) -> None:
        self._domains = [str(d) for d in domains]
        self._refresh()
        self.on_change()

    def set_slice(self, axis: str, position: float, enabled: bool) -> None:
        self._slice = (axis.upper(), float(position)) if enabled else None
        self._apply_slice()
        self.on_change()

    def _apply_slice(self) -> None:
        self.plotter.remove_actor(self._slice_actor)
        if not self.available() or self._slice is None:
            return
        axis, pos = self._slice
        normal = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis]
        mesh = self._domain_mask(self.mesh)
        try:
            sl = mesh.slice(normal=normal, origin=[pos if n == 1 else 0.0
                                                   for n in normal])
        except Exception:
            return
        if sl.n_cells == 0:
            return
        field = self._current_field
        kwargs = {}
        if field == "dominant_domain_id":
            kwargs = dict(scalars=field, cmap="Set2", clim=(0.5, 3.5),
                          show_scalar_bar=False)
        elif field == "is_active":
            kwargs = dict(scalars=field, cmap="coolwarm", clim=(-0.5, 1.5))
        else:
            lo, hi = self.field_range(field)
            kwargs = dict(scalars=field, cmap="viridis", clim=(lo, hi))
        self.plotter.add_mesh(sl, name=self._slice_actor, **kwargs)

    def highlight_block(self, block_id: str) -> bool:
        """单体块查询高亮；返回是否找到。"""
        self.plotter.remove_actor(self._highlight_actor)
        if not self.available():
            return False
        ids = np.asarray(self.mesh.cell_data.get("block_id", []))
        idx = np.flatnonzero(ids == block_id)
        if idx.size == 0:
            return False
        cell = self.mesh.extract_cells(idx)
        self.plotter.add_mesh(cell.outline(), name=self._highlight_actor,
                              color="#ffcc33", line_width=4)
        self.plotter.add_mesh(cell, name=f"{self._highlight_actor}_fill",
                              color="#ffcc33", opacity=0.35)
        return True

    def clear_highlight(self) -> None:
        self.plotter.remove_actor(self._highlight_actor)
        self.plotter.remove_actor(f"{self._highlight_actor}_fill")

    def reset_camera(self) -> None:
        if self.available():
            self.plotter.view_isometric()
        self.on_change()

    def screenshot(self, path: str | Path) -> Path:
        """服务端渲染快照（离屏）。"""
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self._refresh()
        self.plotter.screenshot(out, return_img=False)
        return out


class GeoScene:
    """三维地质模型场景：地层 VTI + 钻孔轨迹 + 图层开关 + 剖切。"""

    def __init__(self, service: ProjectService):
        self.service = service
        self.plotter = _make_plotter()
        self.on_change: Callable[[], None] = lambda: None
        self.grid: pv.DataSet | None = None
        self.holes_frame = service.spatial_samples_frame()
        self._lith_actor = "lithology"
        self._hole_actor = "drillholes"
        self._slice_actor = "geo_slice"
        self._slice: tuple[str, float] | None = None
        vti = service.geological_grid_path()
        if vti is not None:
            try:
                self.grid = pv.read(str(vti))
            except Exception:
                self.grid = None
        self._rebuild()

    def available(self) -> bool:
        return self.grid is not None

    def info(self) -> dict[str, Any]:
        return {
            "available": self.available(),
            "model_path": str(self.service.geological_model_path()
                              or "未生成"),
            "grid_path": str(self.service.geological_grid_path() or "未生成"),
            "n_holes": (int(self.holes_frame["hole_id"].nunique())
                        if self.holes_frame is not None else 0),
            "bounds": [float(x) for x in self.grid.bounds] if self.grid
            else None,
            "layers": {
                "lithology": self.available(),
                "drillholes": self.holes_frame is not None,
                "domains": False,  # 无独立矿化域网格成果，如实标注未生成
            },
        }

    def _rebuild(self) -> None:
        for name in (self._lith_actor, self._hole_actor, self._slice_actor):
            self.plotter.remove_actor(name)
        if self.grid is not None:
            lith = _field_values(self.grid, "lith_id")
            ann = {float(i): f"lith {int(i)}" for i in np.unique(lith)
                   if np.isfinite(float(i))}
            self.plotter.add_mesh(self.grid, name=self._lith_actor,
                                  scalars="lith_id", cmap="viridis",
                                  show_edges=False, annotations=ann,
                                  scalar_bar_args={"title": "lith_id"})
        if self.holes_frame is not None:
            self._add_drillholes()
        self._apply_slice()

    def _add_drillholes(self) -> None:
        segs = []
        for hole, sub in self.holes_frame.groupby("hole_id"):
            pts = sub.sort_values("z")[["x", "y", "z"]].to_numpy()
            if len(pts) < 2:
                continue
            segs.append(np.stack([pts[:-1], pts[1:]], axis=1))
        if segs:
            pts2d = np.concatenate(segs, axis=0).reshape(-1, 3)
            lines = pv.lines_from_points(pts2d)
            self.plotter.add_mesh(lines, name=self._hole_actor,
                                  color="#c8a24b", line_width=3)

    def set_layer(self, layer: str, visible: bool) -> None:
        actor = None
        if layer == "lithology":
            actor = self.plotter.actors.get(self._lith_actor)
        elif layer == "drillholes":
            actor = self.plotter.actors.get(self._hole_actor)
        if actor is not None:
            actor.visibility = visible  # pyvista 0.49 Actor 属性
        self.on_change()

    def set_slice(self, axis: str, position: float, enabled: bool) -> None:
        self._slice = (axis.upper(), float(position)) if enabled else None
        self._apply_slice()
        self.on_change()

    def _apply_slice(self) -> None:
        self.plotter.remove_actor(self._slice_actor)
        if self.grid is None or self._slice is None:
            return
        axis, pos = self._slice
        normal = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis]
        try:
            sl = self.grid.slice(normal=normal,
                                 origin=[pos if n == 1 else 0.0
                                         for n in normal])
        except Exception:
            return
        if sl.n_cells == 0:
            return
        self.plotter.add_mesh(sl, name=self._slice_actor, scalars="lith_id",
                              cmap="viridis", show_edges=True)

    def reset_camera(self) -> None:
        self.plotter.view_isometric()
        self.on_change()

    def screenshot(self, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self._rebuild()
        self.plotter.screenshot(out, return_img=False)
        return out


class DrillholeScene:
    """钻孔数据场景：轨迹 + 组合样点位（按 Mo 品位着色）+ 单孔高亮。"""

    def __init__(self, service: ProjectService):
        self.service = service
        self.plotter = _make_plotter()
        self.on_change: Callable[[], None] = lambda: None
        self.frame = service.spatial_samples_frame()
        self._traj_actor = "trajectories"
        self._point_actor = "samples"
        self._hi_actor = "hole_highlight"
        self._rebuild()

    def available(self) -> bool:
        return self.frame is not None and len(self.frame) > 0

    def info(self) -> dict[str, Any]:
        if not self.available():
            return {"available": False, "note": "空间样品未生成"}
        return {
            "available": True,
            "n_holes": int(self.frame["hole_id"].nunique()),
            "n_samples": int(len(self.frame)),
            "holes": sorted(self.frame["hole_id"].unique().tolist()),
        }

    def _rebuild(self) -> None:
        for name in (self._traj_actor, self._point_actor, self._hi_actor):
            self.plotter.remove_actor(name)
        if not self.available():
            return
        segs = []
        for hole, sub in self.frame.groupby("hole_id"):
            pts = sub.sort_values("z")[["x", "y", "z"]].to_numpy()
            if len(pts) < 2:
                continue
            segs.append(np.stack([pts[:-1], pts[1:]], axis=1))
        if segs:
            pts2d = np.concatenate(segs, axis=0).reshape(-1, 3)
            lines = pv.lines_from_points(pts2d)
            self.plotter.add_mesh(lines, name=self._traj_actor,
                                  color="#8a8f98", line_width=2)
        mo = self.frame[self.frame["analyte"] == "Mo"]
        if len(mo):
            pts = mo[["x", "y", "z"]].to_numpy(dtype=float)
            g = mo["grade"].to_numpy(dtype=float)
            self.plotter.add_mesh(pts, name=self._point_actor,
                                  scalars=g, cmap="plasma",
                                  point_size=18, render_points_as_spheres=True,
                                  scalar_bar_args={"title": "Mo grade"})

    def highlight_hole(self, hole_id: str) -> bool:
        self.plotter.remove_actor(self._hi_actor)
        if not self.available() or hole_id not in set(self.frame["hole_id"]):
            return False
        sub = self.frame[self.frame["hole_id"] == hole_id].sort_values("z")
        pts = sub[["x", "y", "z"]].to_numpy(dtype=float)
        if len(pts) >= 2:
            segs = np.stack([pts[:-1], pts[1:]], axis=1).reshape(-1, 3)
            lines = pv.lines_from_points(segs)
            self.plotter.add_mesh(lines, name=self._hi_actor,
                                  color="#ffcc33", line_width=6)
        return True

    def reset_camera(self) -> None:
        self.plotter.view_isometric()
        self.on_change()

    def screenshot(self, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.plotter.screenshot(out, return_img=False)
        return out


def generate_section(service: ProjectService, run_id: str | None,
                     axis: str, position: float, out_dir: str | Path
                     ) -> Path:
    """generate_section 工具：块体模型剖切快照（服务端渲染 PNG）。"""
    axis = axis.upper()
    if axis not in ("X", "Y", "Z"):
        raise ValueError(f"axis 必须是 X/Y/Z，收到 {axis}")
    scene = BlockScene(service, run_id)
    if not scene.available():
        raise RuntimeError("块体模型未生成，无法剖切")
    scene.set_slice(axis, position, enabled=True)
    out = Path(out_dir) / f"section_{axis}{position:g}_"
    out = Path(str(out).rstrip("._") + ".png")
    out = Path(out_dir) / f"section_{axis}_{position:g}.png"
    scene.screenshot(out)
    return out
