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


def _segments_polydata(segs: list) -> pv.PolyData:
    """[(2,3)] 线段数组 → 显式 line cells 的 PolyData。

    不能用 pv.lines_from_points：它把所有点串成一条折线，钻孔之间会被
    首尾相连，画面上就是一片锯齿乱线（看起来像"毛刺"）。
    """
    arr = np.concatenate(segs, axis=0)          # (N, 2, 3) 每条线段一对端点
    n = int(arr.shape[0])
    pts = arr.reshape(-1, 3).astype(float)
    cells = np.empty((n, 3), dtype=np.int64)
    cells[:, 0] = 2
    cells[:, 1] = np.arange(0, 2 * n, 2)
    cells[:, 2] = np.arange(1, 2 * n, 2)
    poly = pv.PolyData()
    poly.points = pts
    poly.lines = cells.ravel()
    return poly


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


# Orebit 01-Emas 验收网格的着色模式：类别（岩性/蚀变）与连续品位
OREBIT_LITH_LABELS = {0.0: "围岩", 1.0: "石英脉 VN", 2.0: "网脉晕 STK",
                      4.0: "角砾 BX"}
OREBIT_ALT_LABELS = {0.0: "硅化 SIL", 2.0: "绢云母 ARG", 3.0: "青盘岩 PROP",
                     4.0: "新鲜 FRESH"}
OREBIT_MODES = {
    "lith": {"field": "lith_class", "labels": OREBIT_LITH_LABELS,
             "cmap": ["#8f4fd0", "#2f9fae", "#e8a83a"], "title": "岩性类别"},
    "alt": {"field": "alt_class", "labels": OREBIT_ALT_LABELS,
            "cmap": ["#c0c66b", "#4f9a5c", "#2f6f9f"], "title": "蚀变类别"},
    "au": {"field": "au_est", "labels": None, "cmap": "turbo",
           "title": "Au 品位 (g/t)"},
    "ag": {"field": "ag_est", "labels": None, "cmap": "turbo",
           "title": "Ag 品位 (g/t)"},
}


class BlockScene:
    """块体模型场景：颜色映射 / 域过滤 / 剖切 / 单体查询 / 快照。"""

    def __init__(self, service: ProjectService, run_id: str | None = None):
        self.service = service
        self.run_id = run_id or (
            service.latest_block_run()
            if hasattr(service, "latest_block_run")
            else service.latest_run("block_tables"))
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
    """三维地质模型场景：地层 VTI + 钻孔轨迹 + 图层开关 + 剖切。

    Phase 5 扩展：同时加载 Orebit 01-Emas 验收成果（岩性/蚀变网格 VTI、
    矿脉中线面 VTP、Au/Ag 品位估值），提供独立图层与着色模式切换。
    """

    def __init__(self, service: ProjectService):
        self.service = service
        self.plotter = _make_plotter()
        self.on_change: Callable[[], None] = lambda: None
        self.grid: pv.DataSet | None = None
        self.holes_frame = service.spatial_samples_frame()
        self._traj_frame = self._latest_trajectories()
        self._lith_actor = "lithology"
        self._hole_actor = "drillholes"
        self._slice_actor = "geo_slice"
        self._slice: tuple[str, float] | None = None
        # ---- Orebit 验收模型 ----
        self.orebit_grid: pv.DataSet | None = None
        self.orebit_run_id: str | None = None
        self.vein_surf: pv.DataSet | None = None
        self._orebit_actor = "orebit_grid"
        self._vein_actor = "vein_surface"
        self._orebit_slice_actor = "orebit_slice"
        self._orebit_box_actor = "orebit_box"
        self._orebit_vis: pv.DataSet | None = None
        self._orebit_mode: str = "lith"
        vti = service.geological_grid_path()
        if vti is not None:
            try:
                self.grid = pv.read(str(vti))
            except Exception:
                self.grid = None
        self._load_orebit()
        self._rebuild()
        # 初始相机必须对准验收网格（UTM 坐标，与本地 demo 网格不同坐标系）
        self.reset_camera()

    def _load_orebit(self) -> None:
        """加载 Orebit 验收网格 / 中线面 / 品位估值（缺失时保持 None）。"""
        try:
            from scipy.spatial import cKDTree
        except Exception:  # noqa: BLE001 —— 无 scipy 时仅跳过品位映射
            cKDTree = None
        grid_path = self.service.orebit_grid_path()
        if grid_path is not None:
            try:
                g = pv.read(str(grid_path))
                if g.n_cells > 0:
                    self.orebit_grid = g
                    parts = grid_path.parts
                    for p in parts:
                        if p.startswith("E01-"):
                            self.orebit_run_id = p
                            break
            except Exception:
                self.orebit_grid = None
        surf_path = self.service.orebit_vein_surface_path()
        if surf_path is not None:
            try:
                surf = pv.read(str(surf_path))
                # 中线面是局部 (u,v,0) 参考平面，拟合范围大于模型网格；
                # 裁剪到网格包围盒，避免显示成穿出模型的"巨墙"。
                if self.orebit_grid is not None:
                    surf = surf.clip_box(self.orebit_grid.bounds, invert=False)
                self.vein_surf = surf
            except Exception:
                self.vein_surf = None
        if self.orebit_grid is not None and cKDTree is not None:
            cc = self.orebit_grid.cell_centers().points
            tree = cKDTree(cc)
            for an in ("Au", "Ag"):
                fr = self.service.orebit_grade_frame(an)
                if fr is None or "estimated_grade" not in fr.columns:
                    continue
                ok = fr[fr["estimated_grade"].notna()]
                if ok.empty:
                    continue
                dist, idx = tree.query(ok[["x", "y", "z"]].to_numpy())
                keep = dist < 1.0  # 目标网格与 VTI 同源，仅接受精确匹配
                est = np.full(self.orebit_grid.n_cells, np.nan)
                var = np.full(self.orebit_grid.n_cells, np.nan)
                est[idx[keep]] = ok["estimated_grade"].to_numpy()[keep]
                if "kriging_variance" in ok.columns:
                    var[idx[keep]] = ok["kriging_variance"].to_numpy()[keep]
                key = "au" if an == "Au" else "ag"
                self.orebit_grid.cell_data[f"{key}_est"] = est
                self.orebit_grid.cell_data[f"{key}_var"] = var

    def _latest_trajectories(self):
        try:
            from ingestion_engine.trajectories import \
                latest_trajectories_frame
            return latest_trajectories_frame(self.service.root)
        except Exception:  # noqa: BLE001
            return None

    def reload(self) -> None:
        """新数据接入后刷新钻孔轨迹图层。"""
        self._traj_frame = self._latest_trajectories()
        self._rebuild()
        self.on_change()

    def available(self) -> bool:
        return self.grid is not None

    def info(self) -> dict[str, Any]:
        traj_holes = set()
        if self._traj_frame is not None and len(self._traj_frame):
            traj_holes = set(self._traj_frame["hole_id"].astype(str))
        n_vein_cells = 0
        if self.orebit_grid is not None and \
                "lith_class" in self.orebit_grid.cell_data:
            n_vein_cells = int(
                (_field_values(self.orebit_grid, "lith_class") == 1).sum())
        orebit = {
            "available": self.orebit_grid is not None,
            "run_id": self.orebit_run_id or "未生成",
            "grid_path": str(self.service.orebit_grid_path() or "未生成"),
            "surface": self.vein_surf is not None,
            "n_vein_cells": n_vein_cells,
            "modes": [{"title": m["title"], "value": k}
                      for k, m in OREBIT_MODES.items()],
        }
        return {
            "available": self.available(),
            "model_path": str(self.service.geological_model_path()
                              or "未生成"),
            "grid_path": str(self.service.geological_grid_path() or "未生成"),
            "n_holes": int(len(traj_holes)
                           if traj_holes
                           else (self.holes_frame["hole_id"].nunique()
                                 if self.holes_frame is not None else 0)),
            "bounds": [float(x) for x in self.grid.bounds] if self.grid
            else None,
            "orebit": orebit,
            "layers": {
                "lithology": self.available(),
                "drillholes": bool(traj_holes) or self.holes_frame is not None,
                "domains": False,  # 无独立矿化域网格成果，如实标注未生成
            },
        }

    def _rebuild(self) -> None:
        for name in (self._lith_actor, self._hole_actor, self._slice_actor,
                     self._orebit_actor, self._vein_actor,
                     self._orebit_slice_actor, self._orebit_box_actor):
            self.plotter.remove_actor(name)
        if self.grid is not None:
            lith = _field_values(self.grid, "lith_id")
            ann = {float(i): f"lith {int(i)}" for i in np.unique(lith)
                   if np.isfinite(float(i))}
            self.plotter.add_mesh(self.grid, name=self._lith_actor,
                                  scalars="lith_id", cmap="viridis",
                                  show_edges=False, annotations=ann,
                                  show_scalar_bar=False)
        self._rebuild_orebit()
        if self._traj_frame is not None and len(self._traj_frame):
            self._add_drillholes(self._traj_frame)
        elif self.holes_frame is not None:
            self._add_drillholes(self.holes_frame)
        self._apply_slice()

    # ------------------------------------------------ Orebit 验收图层
    def _orebit_mode_spec(self) -> dict[str, Any]:
        return OREBIT_MODES.get(self._orebit_mode, OREBIT_MODES["lith"])

    def _orebit_cells(self) -> pv.DataSet | None:
        """只取矿脉实体单元（VN/STK/BX），不画整块 71,921 单元的包围盒。

        整块 ImageData 直接 add_mesh 会渲染成一个不透明的大盒子，把内部
        矿脉单元全部遮住——网页上最初看不到矿脉就是这个原因之一。
        """
        if self.orebit_grid is None:
            return None
        if self._orebit_vis is None:
            lith = _field_values(self.orebit_grid, "lith_class")
            mask = np.isin(lith, (1.0, 2.0, 4.0))
            self._orebit_vis = (
                self.orebit_grid.extract_cells(np.where(mask)[0])
                if mask.any() else self.orebit_grid)
        return self._orebit_vis

    def _rebuild_orebit(self) -> None:
        self.plotter.remove_actor(self._orebit_actor)
        self.plotter.remove_actor(self._vein_actor)
        self.plotter.remove_actor(self._orebit_slice_actor)
        self.plotter.remove_actor(self._orebit_box_actor)
        sub = self._orebit_cells()
        if sub is not None:
            spec = self._orebit_mode_spec()
            field = spec["field"]
            data = sub
            clim = None
            if field in sub.cell_data and spec["labels"] is None:
                # 品位模式：只画有估值的单元，并按实际值域设色标
                vals = _field_values(sub, field)
                ok = np.isfinite(vals)
                if ok.any():
                    data = sub.extract_cells(np.where(ok)[0])
                    clim = (float(np.nanmin(vals)), float(np.nanmax(vals)))
            if field in sub.cell_data:
                kwargs: dict[str, Any] = {
                    "name": self._orebit_actor, "scalars": field,
                    "cmap": spec["cmap"], "show_edges": True,
                    "edge_color": "#2b2f38",
                    "scalar_bar_args": {"title": spec["title"]},
                }
                if clim is not None:
                    kwargs["clim"] = clim
                if spec["labels"] is not None:
                    vals = _field_values(data, field)
                    ann = {float(i): spec["labels"].get(float(i), f"{int(i)}")
                           for i in np.unique(vals) if np.isfinite(float(i))}
                    kwargs["annotations"] = ann
                try:
                    self.plotter.add_mesh(data, **kwargs)
                except Exception:  # noqa: BLE001 —— 参数兼容回退
                    kwargs.pop("clim", None)
                    self.plotter.add_mesh(data, **kwargs)
            self.plotter.add_mesh(self.orebit_grid.outline(),
                                  name=self._orebit_box_actor,
                                  color="#3b414d", line_width=2, style="wireframe")
        if self.vein_surf is not None:
            # 参考面只做"脉走向"提示；品位视图下进一步压淡，避免遮挡体素
            op = 0.18 if self._orebit_mode_spec()["labels"] is None else 0.32
            self.plotter.add_mesh(self.vein_surf, name=self._vein_actor,
                                  color="#8fbc8f", opacity=op,
                                  show_edges=False)

    def set_orebit_mode(self, mode: str) -> None:
        if mode not in OREBIT_MODES:
            return
        self._orebit_mode = mode
        self._rebuild_orebit()
        self._apply_orebit_slice()
        self.on_change()

    def _apply_orebit_slice(self) -> None:
        self.plotter.remove_actor(self._orebit_slice_actor)
        if self.orebit_grid is None or self._slice is None:
            return
        axis, pos = self._slice
        normal = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis]
        try:
            sl = self.orebit_grid.slice(normal=normal,
                                        origin=[pos if n == 1 else 0.0
                                                for n in normal])
        except Exception:
            return
        if sl.n_cells == 0:
            return
        spec = self._orebit_mode_spec()
        field = spec["field"]
        if field not in self.orebit_grid.cell_data:
            return
        try:
            self.plotter.add_mesh(sl, name=self._orebit_slice_actor,
                                  scalars=field, cmap=spec["cmap"],
                                  show_edges=True, nan_opacity=0.0)
        except Exception:  # noqa: BLE001
            self.plotter.add_mesh(sl, name=self._orebit_slice_actor,
                                  scalars=field, cmap=spec["cmap"],
                                  show_edges=True)

    def _add_drillholes(self, frame) -> None:
        segs = []
        for hole, sub in frame.groupby("hole_id"):
            pts = sub.sort_values("md")[["x", "y", "z"]].to_numpy() \
                if "md" in frame.columns \
                else sub.sort_values("z")[["x", "y", "z"]].to_numpy()
            if len(pts) < 2:
                continue
            segs.append(np.stack([pts[:-1], pts[1:]], axis=1))
        if segs:
            self.plotter.add_mesh(_segments_polydata(segs),
                                  name=self._hole_actor,
                                  color="#c8a24b", line_width=3)

    def set_layer(self, layer: str, visible: bool) -> None:
        actor = None
        if layer == "lithology":
            actor = self.plotter.actors.get(self._lith_actor)
        elif layer == "drillholes":
            actor = self.plotter.actors.get(self._hole_actor)
        elif layer == "orebit_grid":
            actor = self.plotter.actors.get(self._orebit_actor)
        elif layer == "vein_surface":
            actor = self.plotter.actors.get(self._vein_actor)
        if actor is not None:
            actor.visibility = visible  # pyvista 0.49 Actor 属性
        self.on_change()

    def set_slice(self, axis: str, position: float, enabled: bool) -> None:
        self._slice = (axis.upper(), float(position)) if enabled else None
        self._apply_slice()
        self._apply_orebit_slice()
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
        if self.orebit_grid is not None:
            b = self.orebit_grid.bounds
            cx, cy, cz = ((b[0] + b[1]) / 2, (b[2] + b[3]) / 2,
                          (b[4] + b[5]) / 2)
            self.plotter.camera.focal_point = (cx, cy, cz)
            self.plotter.camera.position = (
                cx + 1.75 * (b[1] - b[0]),
                cy + 1.75 * (b[3] - b[2]),
                cz + 1.55 * (b[5] - b[4]))
            self.plotter.camera.up = (0, 0, 1)
            # 显式设置裁剪范围：场景含两套坐标系（本地 demo 与 UTM），
            # 自动裁剪会把近裁面算成 ~14 km，直接裁掉聚焦对象。
            self.plotter.camera.clipping_range = (1.0, 2.0e7)
        else:
            self.plotter.view_isometric()
        self.on_change()

    def screenshot(self, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self._rebuild()
        self.plotter.screenshot(out, return_img=False)
        return out


class DrillholeScene:
    """钻孔数据场景：轨迹（数据版本驱动，实时刷新）+ 组合样点位 + 单孔高亮。

    Phase 4.2：
    - 轨迹折线来自 data/processed/trajectories/（轨迹重建任务产物），
      新审核通过的钻孔轨迹自动出现在三维视图；
    - 支持数据版本切换（内存重建对应版本轨迹）与新旧空间位置对比
      （旧版本轨迹灰色显示）。
    """

    def __init__(self, service: ProjectService):
        self.service = service
        self.plotter = _make_plotter()
        self.on_change: Callable[[], None] = lambda: None
        self.frame = service.spatial_samples_frame()
        self._traj_actor = "trajectories"
        self._point_actor = "samples"
        self._hi_actor = "hole_highlight"
        self._old_actor = "trajectories_old"
        self._compare_old = False
        self._version: str = ""
        self._old_frame = None
        self._traj_cache: dict[str, Any] = {}
        self._traj_frame = self._latest_trajectories()
        self._rebuild()

    # ------------------------------------------------------------ 数据
    def _latest_trajectories(self):
        try:
            from ingestion_engine.trajectories import \
                latest_trajectories_frame
            return latest_trajectories_frame(self.service.root)
        except Exception:  # noqa: BLE001 —— 轨迹产物缺失时降级
            return None

    def available(self) -> bool:
        return (self.frame is not None and len(self.frame) > 0) or \
            (self._traj_frame is not None and len(self._traj_frame) > 0)

    def _versions(self) -> list[str]:
        """数据版本列表：真实版本 + 基线（fixtures），时间升序。"""
        try:
            from ingestion_engine.registry import IngestionRegistry
            reg = IngestionRegistry(self.service.root)
            versions = [v["run_id"] for v in reg.versions()]
        except Exception:  # noqa: BLE001
            versions = []
        if versions and "BASELINE-FIXTURES" not in versions:
            versions.insert(0, "BASELINE-FIXTURES")
        return versions

    def info(self) -> dict[str, Any]:
        if not self.available():
            return {"available": False, "note": "钻孔轨迹与空间样品均未生成"}
        holes = set()
        if self.frame is not None:
            holes |= set(self.frame["hole_id"].unique())
        if self._traj_frame is not None:
            holes |= set(self._traj_frame["hole_id"].unique())
        versions = self._versions()
        current = versions[-1] if versions else ""
        return {
            "available": True,
            "n_holes": int(len(holes)),
            "n_samples": int(len(self.frame)) if self.frame is not None else 0,
            "holes": sorted(holes),
            "data_versions": versions,
            "current_version": current,
            "has_old_version": len(versions) > 1,
        }

    def reload(self, version: str = "") -> None:
        """数据版本切换 / 新数据刷新（保留点位，轨迹按版本重建）。

        同时加载选定版本的上一版本轨迹作为“旧版对比”帧。
        """
        self._traj_frame = self._latest_trajectories()
        versions = self._versions()
        self._version = version or (versions[-1] if versions else "")
        for ver in versions:
            if ver not in self._traj_cache:
                try:
                    from ingestion_engine.trajectories import \
                        load_version_trajectories_frame
                    self._traj_cache[ver] = load_version_trajectories_frame(
                        self.service.root, ver)
                except Exception:  # noqa: BLE001
                    self._traj_cache[ver] = None
        if self._version and self._traj_cache.get(self._version) is not None:
            self._traj_frame = self._traj_cache[self._version]
        # 旧版对比帧：版本列表中的上一版本
        self._old_frame = None
        if self._version in versions:
            idx = versions.index(self._version)
            if idx > 0:
                self._old_frame = self._traj_cache.get(versions[idx - 1])
        self._rebuild()
        self.on_change()

    def set_compare(self, enabled: bool) -> None:
        """新旧钻孔空间位置对比：旧版本轨迹灰色叠加。"""
        self._compare_old = bool(enabled)
        if self._compare_old and self._old_frame is None:
            self.reload(self._version or "")
            return
        self._rebuild()
        self.on_change()

    # ------------------------------------------------------------ 渲染
    def _rebuild(self) -> None:
        for name in (self._traj_actor, self._point_actor, self._hi_actor,
                     self._old_actor):
            self.plotter.remove_actor(name)
        if self._traj_frame is not None and len(self._traj_frame):
            self._add_polylines(self._traj_frame, self._traj_actor,
                                color="#8a8f98", width=2)
        if self.frame is not None:
            mo = self.frame[self.frame["analyte"] == "Mo"]
            if len(mo):
                pts = mo[["x", "y", "z"]].to_numpy(dtype=float)
                g = mo["grade"].to_numpy(dtype=float)
                self.plotter.add_mesh(pts, name=self._point_actor,
                                      scalars=g, cmap="plasma",
                                      point_size=18,
                                      render_points_as_spheres=True,
                                      scalar_bar_args={"title": "Mo grade"})
        if self._compare_old and self._old_frame is not None \
                and len(self._old_frame):
            self._add_polylines(self._old_frame, self._old_actor,
                                color="#55595f", width=3)

    def _add_polylines(self, frame, actor_name: str, color: str,
                       width: int) -> None:
        segs = []
        for _hole, sub in frame.groupby("hole_id"):
            pts = sub.sort_values("md")[["x", "y", "z"]].to_numpy()
            if len(pts) < 2:
                continue
            segs.append(np.stack([pts[:-1], pts[1:]], axis=1))
        if segs:
            self.plotter.add_mesh(_segments_polydata(segs), name=actor_name,
                                  color=color, line_width=width)

    def highlight_hole(self, hole_id: str) -> bool:
        self.plotter.remove_actor(self._hi_actor)
        if not self.available() or hole_id not in {
                str(h) for h in self.info()["holes"]}:
            return False
        frame = self._traj_frame
        if frame is None or len(frame) == 0:
            return False
        sub = frame[frame["hole_id"].astype(str) == str(hole_id)]
        sub = sub.sort_values("md")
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
