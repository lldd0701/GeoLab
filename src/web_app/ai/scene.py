"""AI 助手三维场景（Phase 4.3）：离屏 PyVista 渲染截图 + 视图联动辅助。

数据来源优先级：
- 块体：service.block_vtu_path(run_id) 的 VTU 单元数组（grade_*/volume/
  dominant_domain_id/block_id，与 BlockScene 同一数据源）；
- 回退：service.blocks_frame(run_id)（无 VTU 时按质心+体积造立方体网格）；
- 钻孔：drillholes_frame（如有）→ spatial_samples_frame。

所有方法在 off_screen 模式下渲染 PNG，供聊天内嵌展示；
不重复估值算法，只读历史成果。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import numpy as np
import pyvista as pv

ELEMENTS = ("Mo", "Cu", "Re", "Au", "Ag")


def _theme(p: pv.Plotter, title: str) -> None:
    p.set_background("#15181c")
    p.add_text(title, font_size=11, color="#c9ccd1", position="upper_left")
    p.show_bounds(grid=False, location="outer", ticks="both",
                  color="#5b6066", font_size=8)
    p.add_axes(line_width=1, labels_off=False)


def _mesh_from_frame(frame: Any) -> pv.PolyData:
    """块体质心表 → 六面体网格（每块 8 顶点，边长取体积立方根）。"""
    c = frame[["x", "y", "z"]].to_numpy(dtype=np.float64)
    vols = frame["volume"].to_numpy(dtype=np.float64)
    edge = np.cbrt(np.maximum(vols, 1e-9))
    half = (edge / 2.0)[:, None]
    offsets = np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1)
                        for k in (-1, 1)], dtype=np.float64)
    pts = (c[:, None, :] + half[:, None, :] *
           offsets[None, :, :]).reshape(-1, 3)
    cells = np.hstack([8 * np.ones((len(c), 1), dtype=np.int64),
                       np.arange(len(c) * 8, dtype=np.int64)
                       .reshape(-1, 8)])
    mesh = pv.PolyData(pts, cells)
    for col in frame.columns:
        if col in ("x", "y", "z"):
            continue
        mesh.cell_data[col] = frame[col].to_numpy()
    return mesh


class AssistantScene:
    """离屏渲染 + 视图联动助手。"""

    def __init__(self, project_service: Any, renders_dir: str | Path):
        self.service = project_service
        self.renders_dir = Path(renders_dir) / "phase43_ai"
        self.renders_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- 数据
    def _mesh(self, run_id: Optional[str]) -> tuple[Optional[pv.DataSet], str]:
        """VTU 优先；无 VTU 时用 blocks_frame 造网格（测试/降级）。"""
        vtu = self.service.block_vtu_path(run_id)
        if vtu is not None:
            try:
                mesh = pv.read(str(vtu))
                rid = Path(vtu).parent.name
                return mesh, rid
            except Exception:  # noqa: BLE001 —— 损坏 VTU 降级
                pass
        frame = self.service.blocks_frame(run_id)
        if frame is None or frame.empty:
            return None, str(run_id or "")
        return _mesh_from_frame(frame), str(run_id or "")

    @staticmethod
    def _cell(mesh: pv.DataSet, name: str) -> np.ndarray:
        return np.asarray(mesh.cell_data.get(name, np.array([])))

    @staticmethod
    def _centroids(mesh: pv.DataSet) -> np.ndarray:
        return mesh.cell_centers().points

    # ------------------------------------------------------------- 渲染
    def _render(self, p: pv.Plotter, name: str) -> str:
        path = self.renders_dir / f"{name}.png"
        p.screenshot(str(path), return_img=False)
        p.close()
        return str(path)

    def _add_scalars(self, p: pv.Plotter, mesh: pv.DataSet, col: str,
                     label: str, opacity: float, name: str = "mesh") -> None:
        vals = self._cell(mesh, col).astype(float)
        finite = vals[np.isfinite(vals)]
        lo, hi = (float(finite.min()), float(finite.max())) \
            if finite.size else (0.0, 1.0)
        p.add_mesh(mesh, scalars=col, clim=(lo, hi), cmap="viridis",
                   show_scalar_bar=True, scalar_bar_args={
                       "title": label, "title_font_size": 12,
                       "label_font_size": 10, "height": 0.6,
                       "position_x": 0.86}, opacity=opacity, lighting=False,
                   nan_color="#3a3f47", name=name)

    # ------------------------------------------------------------- 展示
    def show_blocks(self, run_id: Optional[str] = None,
                    element: str = "Mo", domain_id: Optional[str] = None,
                    opacity: float = 0.95) -> dict[str, Any]:
        mesh, rid = self._mesh(run_id)
        if mesh is None:
            return {"status": "error", "error": "块体模型未生成"}
        col = f"grade_{element}"
        if col not in mesh.cell_data:
            return {"status": "error", "error": f"块体模型缺少字段 {col}"}
        p = pv.Plotter(off_screen=True, window_size=[1024, 640])
        _theme(p, f"Block Model · {element} · run {rid}")
        label = f"{element} grade"
        if domain_id is not None:
            dom = self._cell(mesh, "dominant_domain_id").astype(str)
            mask = dom == str(domain_id)
            sub = mesh.extract_cells(np.flatnonzero(mask)) if mask.any() else None
            if sub is not None and sub.n_cells:
                self._add_scalars(p, sub, col, label, opacity)
                return {"status": "ok", "png": self._render(p, "show_blocks"),
                        "run_id": rid, "element": element,
                        "domain_id": str(domain_id), "blocks": int(mask.sum())}
        self._add_scalars(p, mesh, col, label, opacity)
        return {"status": "ok", "png": self._render(p, "show_blocks"),
                "run_id": rid, "element": element,
                "blocks": int(mesh.n_cells)}

    def highlight_blocks(self, block_ids: list[str],
                         run_id: Optional[str] = None,
                         element: str = "Mo",
                         domain_id: Optional[str] = None) -> dict[str, Any]:
        if not block_ids:
            return {"status": "error", "error": "block_ids 为空"}
        mesh, rid = self._mesh(run_id)
        if mesh is None:
            return {"status": "error", "error": "块体模型未生成"}
        ids = self._cell(mesh, "block_id").astype(str)
        sel = np.isin(ids, [str(b) for b in block_ids])
        if not sel.any():
            return {"status": "error", "error": "未匹配到块体"}
        p = pv.Plotter(off_screen=True, window_size=[1024, 640])
        _theme(p, f"Block highlight · {element} · {int(sel.sum())} blocks")
        base = mesh.extract_cells(np.flatnonzero(~sel))
        p.add_mesh(base, color="#3a3f45", opacity=0.25, lighting=False,
                   name="base")
        hit = mesh.extract_cells(np.flatnonzero(sel))
        p.add_mesh(hit, color="#e05050", opacity=0.95, lighting=False,
                   name="hit")
        pts = pv.PolyData(self._centroids(mesh)[sel])
        p.add_mesh(pts, color="#ffd75e", point_size=10,
                   render_points_as_spheres=True, name="pts")
        return {"status": "ok", "png": self._render(p, "highlight_blocks"),
                "run_id": rid, "element": element,
                "matched": int(sel.sum()),
                "block_ids": [str(b) for b in block_ids[:20]]}

    def show_diff(self, run_id_before: str, run_id_after: str,
                  element: str = "Mo") -> dict[str, Any]:
        old, rid_a = self._mesh(run_id_before)
        new, rid_b = self._mesh(run_id_after)
        if old is None or new is None:
            return {"status": "error", "error": "块体模型未生成（需两个 run）"}
        col = f"grade_{element}"
        if col not in old.cell_data or col not in new.cell_data:
            return {"status": "error", "error": f"缺少字段 {col}"}
        old_ids = set(self._cell(old, "block_id").astype(str))
        new_ids = set(self._cell(new, "block_id").astype(str))
        added = sorted(new_ids - old_ids)
        removed = sorted(old_ids - new_ids)
        id_arr = self._cell(new, "block_id").astype(str)
        g_old = self._cell(old, col).astype(float)
        g_new = self._cell(new, col).astype(float)
        old_lookup = {b: g for b, g in zip(
            self._cell(old, "block_id").astype(str), g_old)}
        delta = np.array([g_new[i] - old_lookup[id_arr[i]]
                          if id_arr[i] in old_lookup and
                          np.isfinite(g_new[i]) and
                          np.isfinite(old_lookup[id_arr[i]])
                          else np.nan for i in range(len(id_arr))])
        changed_mask = np.isfinite(delta) & (np.abs(delta) > 1e-9)
        p = pv.Plotter(off_screen=True, window_size=[1024, 640])
        _theme(p, f"Diff {rid_a[:12]} → {rid_b[:12]} · {element}")
        p.add_mesh(old, color="#5c626a", opacity=0.4, lighting=False,
                   name="old")
        p.add_mesh(new, color="#4f8cc9", opacity=0.5, lighting=False,
                   name="new")
        if changed_mask.any():
            ch = new.extract_cells(np.flatnonzero(changed_mask))
            p.add_mesh(ch, color="#e05050", opacity=0.9, lighting=False,
                       name="changed")
        return {"status": "ok",
                "png": self._render(p, "block_diff"),
                "run_id_before": rid_a,
                "run_id_after": rid_b, "element": element,
                "added": len(added), "removed": len(removed),
                "changed": int(changed_mask.sum()),
                "max_delta": float(np.nanmax(np.abs(delta)))
                if np.isfinite(delta).any() else 0.0,
                "added_block_ids": added[:20],
                "removed_block_ids": removed[:20]}

    def show_drillholes(self, hole_id: str) -> dict[str, Any]:
        ds = self.service
        frame = None
        if hasattr(ds, "drillholes_frame"):
            try:
                frame = ds.drillholes_frame()
            except Exception:  # noqa: BLE001
                frame = None
        if frame is None:
            frame = ds.spatial_samples_frame()
        if frame is None or frame.empty or hole_id not in set(frame["hole_id"]):
            return {"status": "error", "error": f"钻孔不存在: {hole_id}"}
        p = pv.Plotter(off_screen=True, window_size=[1024, 640])
        _theme(p, f"Drillhole · {hole_id}")
        target = frame[frame["hole_id"] == hole_id]
        for hid, sub in frame.groupby("hole_id"):
            line = pv.lines_from_points(sub[["x", "y", "z"]]
                                        .to_numpy(dtype=np.float64))
            p.add_mesh(line, color="#4a5058" if hid != hole_id else "#4f8cc9",
                       line_width=3 if hid == hole_id else 1, name=str(hid))
        collars = frame.groupby("hole_id").first()
        p.add_mesh(pv.PolyData(collars[["x", "y", "z"]]
                               .to_numpy(dtype=np.float64)),
                   color="#8a929a", point_size=8, render_points_as_spheres=True,
                   name="collars")
        p.add_point_labels(
            pv.PolyData(target[["x", "y", "z"]].iloc[[0]]
                        .to_numpy(dtype=np.float64)),
            [hole_id], font_size=12, text_color="#ffd75e",
            always_visible=True)
        return {"status": "ok", "png": self._render(p, f"dh_{hole_id}"),
                "hole_id": hole_id,
                "n_points": int(len(target)),
                "n_holes": int(frame["hole_id"].nunique())}
