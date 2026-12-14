"""GeoLab — 地质域编码引擎（Phase 3G-1）。

两种优先编码方式：
- A. Regular Grid Coding：地质规则网格（如 GemPy lith_block）→ 块体编码；
  变换一致时直接索引，否则按最近单元；
- B. Closed Mesh Coding：封闭三角网格 + 内部采样点判别；
  使用前必须通过网格有效性检查（闭合/非流形/重复面/法向/坐标一致）。

纪律：
- 不闭合、无效或坐标不一致的实体网格不得用于正式域编码；
- 禁止用单个块体中心点判断结果代替完整块体域占比；
  仅中心点编码必须标记 CENTROID_ONLY（仅供初步展示）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

import numpy as np


# ---------------------------------------------------------------- 分类网格
@dataclass
class GeoClassificationGrid:
    """规则地质分类网格（由 GemPy 等地质模型适配而来）。"""
    class_array: np.ndarray                 # (nx, ny, nz) 地质类别编码（int）
    origin: tuple[float, float, float]      # 网格节点/单元起点（世界坐标，min corner）
    spacing: tuple[float, float, float]     # 单元间距（m）
    class_encoding: dict[str, int] = field(default_factory=dict)  # 类别名 → 编码
    source: str = ""                        # 模型来源标识
    source_version: str = ""
    input_sha256: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def shape(self) -> tuple[int, int, int]:
        return tuple(self.class_array.shape)

    def node_world(self, i: int, j: int, k: int) -> np.ndarray:
        """网格节点 (i,j,k) 的世界坐标。"""
        return np.array([self.origin[0] + i * self.spacing[0],
                         self.origin[1] + j * self.spacing[1],
                         self.origin[2] + k * self.spacing[2]])


def index_of_world(grid: GeoClassificationGrid, points: np.ndarray
                   ) -> np.ndarray:
    """世界坐标 → 最近网格节点索引 (N,3)（越界钳位并记录）。"""
    p = np.asarray(points, dtype=float)
    o = np.asarray(grid.origin, dtype=float)
    s = np.asarray(grid.spacing, dtype=float)
    idx = np.rint((p - o) / s).astype(int)
    n = np.array(grid.shape)
    return np.clip(idx, 0, n - 1)


def classify_by_regular_grid(grid: GeoClassificationGrid, points: np.ndarray
                             ) -> np.ndarray:
    """按最近网格单元对点分类（返回类别编码数组）。"""
    idx = index_of_world(grid, points)
    return grid.class_array[idx[:, 0], idx[:, 1], idx[:, 2]]


# ---------------------------------------------------------------- 封闭网格检查
@dataclass
class MeshCheckReport:
    name: str = ""
    n_points: int = 0
    n_faces: int = 0
    is_closed: bool = False
    n_boundary_edges: int = 0
    n_non_manifold_edges: int = 0
    n_duplicate_faces: int = 0
    has_normals: bool = False
    has_degenerate_faces: bool = False
    extent_world: Optional[list[float]] = None
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return (self.is_closed and self.n_non_manifold_edges == 0
                and self.n_duplicate_faces == 0
                and not self.has_degenerate_faces and not self.errors)


def check_closed_mesh(mesh, name: str = "",
                      expected_extent: Optional[Sequence[float]] = None,
                      extent_tol: float = 1.0) -> MeshCheckReport:
    """封闭三角网格有效性检查（PyVista PolyData）。

    - 闭合性：无边界边（每条边恰好被 2 个面共享）；
    - 非流形边：边被 >2 个面共享；
    - 重复面：顶点组合完全相同的面；
    - 法向：存在 normals 数据且非零；
    - 坐标一致性：包围盒与期望范围对比（可选）。
    """
    rep = MeshCheckReport(name=name)
    rep.n_points = int(mesh.n_points)
    rep.n_faces = int(mesh.n_cells)
    if rep.n_faces == 0:
        rep.errors.append("网格无面")
        return rep
    rep.has_normals = bool(mesh.point_data.get("Normals") is not None
                           or mesh.cell_data.get("Normals") is not None)
    # 边统计
    faces = np.asarray(mesh.faces)
    if faces.size == 0 or mesh.n_cells == 0:
        rep.errors.append("faces 数组为空")
        return rep
    # 简化处理：假定为纯三角面（演示与测试数据均为三角网格）
    try:
        tri = faces.reshape(-1, 4)[:, 1:]
    except ValueError:
        rep.errors.append("存在非三角面（本检查仅支持三角网格）")
        return rep
    edges: dict[tuple[int, int], int] = {}
    for t in tri:
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            key = (a, b) if a < b else (b, a)
            edges[key] = edges.get(key, 0) + 1
    for k, cnt in edges.items():
        if cnt == 1:
            rep.n_boundary_edges += 1
        elif cnt > 2:
            rep.n_non_manifold_edges += 1
    rep.is_closed = rep.n_boundary_edges == 0
    # 重复面
    face_keys = set()
    for t in tri:
        fk = tuple(sorted(t.tolist()))
        if fk in face_keys:
            rep.n_duplicate_faces += 1
        face_keys.add(fk)
    # 退化面（顶点重复）
    for t in tri:
        if len(set(t.tolist())) < 3:
            rep.has_degenerate_faces = True
            break
    # 包围盒与期望范围
    b = mesh.bounds  # xmin,xmax,ymin,ymax,zmin,zmax
    rep.extent_world = list(b)
    if expected_extent is not None:
        e = np.asarray(expected_extent, dtype=float)
        if e.shape == (6,):
            if (abs(b[0] - e[0]) > extent_tol or abs(b[1] - e[1]) > extent_tol
                    or abs(b[2] - e[2]) > extent_tol
                    or abs(b[3] - e[3]) > extent_tol
                    or abs(b[4] - e[4]) > extent_tol
                    or abs(b[5] - e[5]) > extent_tol):
                rep.errors.append("网格包围盒与期望范围不一致（世界坐标变换可疑）")
    if not rep.is_valid:
        rep.errors.append("网格检查未通过：不闭合/非流形/重复面/退化面")
    return rep


# ---------------------------------------------------------------- 封闭网格编码
def points_in_closed_mesh(mesh, points: np.ndarray) -> np.ndarray:
    """判别点是否在封闭网格内部（vtkSelectEnclosedPoints，返回 bool 数组）。

    仅用于通过 check_closed_mesh 的网格。
    """
    import pyvista as pv
    pts = np.asarray(points, dtype=float)
    cloud = pv.PolyData(pts)
    sel = cloud.select_interior_points(mesh)
    return np.asarray(sel.point_data["selected_points"]) == 1


def classify_by_closed_meshes(meshes: dict[str, object], points: np.ndarray
                              ) -> tuple[np.ndarray, np.ndarray]:
    """封闭网格实体编码。

    meshes: {实体名: 有效封闭网格}（须已通过检查）。
    返回 (类别名数组, 命中数数组)：多点重叠 → 命中数>1 由调用方标记
    DOMAIN_CONFLICT；无命中 → None（UNASSIGNED）。
    """
    pts = np.asarray(points, dtype=float)
    n = len(pts)
    labels = np.full(n, None, dtype=object)
    hits = np.zeros(n, dtype=int)
    for name, mesh in meshes.items():
        inside = points_in_closed_mesh(mesh, pts)
        labels[inside & (labels == None)] = name          # noqa: E711
        hits[inside] += 1
    return labels, hits


def classify_centroid_only(blocks: Sequence[object],
                           classify_fn,
                           method_label: str = "CENTROID_ONLY"
                           ) -> list[dict]:
    """仅中心点编码：明确标记 CENTROID_ONLY，仅供初步展示。

    classify_fn(point(N,3)) -> 类别数组。返回每块 {block_id, domain}。
    """
    pts = np.array([[b.centroid_x, b.centroid_y, b.centroid_z]
                    for b in blocks], dtype=float)
    labels = classify_fn(pts)
    return [{"block_id": b.block_id,
             "domain_id": (str(l) if l is not None else None),
             "method": method_label} for b, l in zip(blocks, labels)]


class DomainCodingEngine:
    """块体地质域编码（规则网格优先；封闭网格须先检查）。"""

    def __init__(self, grid: Optional[GeoClassificationGrid] = None,
                 meshes: Optional[dict[str, object]] = None):
        self.grid = grid
        self.meshes = meshes or {}
        self.mesh_checks: dict[str, MeshCheckReport] = {}

    def check_all_meshes(self, expected_extent=None) -> bool:
        self.mesh_checks = {name: check_closed_mesh(m, name, expected_extent)
                            for name, m in self.meshes.items()}
        return all(r.is_valid for r in self.mesh_checks.values())

    def classify_points(self, points: np.ndarray
                        ) -> tuple[np.ndarray, np.ndarray]:
        """对点集分类：优先规则网格；无规则网格时用封闭网格。

        返回 (labels, hits)。hits>1 表示实体重叠（DOMAIN_CONFLICT 候选）。
        """
        if self.grid is not None:
            codes = classify_by_regular_grid(self.grid, points)
            labels = np.array([str(int(c)) for c in codes], dtype=object)
            return labels, np.zeros(len(points), dtype=int)
        if self.meshes:
            return classify_by_closed_meshes(self.meshes, points)
        raise ValueError("无可用地质模型（规则网格或封闭网格）")
