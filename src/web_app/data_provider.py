"""Frontend 2.0 只读数据访问层（供 React/Three.js 前端调用）。

原则：
- 不修改历史模型、历史资源评价结果或任何原始 VTK/Parquet 文件；
- 三维渲染坐标平移仅发生在渲染载荷中（render_origin 偏移），业务查询返回原始世界坐标；
- 所有 NaN/Inf 在 JSON 序列化前转为 None；块体大批量数据走 Float32Array 二进制。
"""

from __future__ import annotations

import json
import math
import struct
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyvista as pv

from web_app.mesh_export import mesh_to_glb

ANALYTES = ["Mo", "Cu", "Re", "Au", "Ag"]
UNITS = {"Mo": "%", "Cu": "%", "Re": "g/t", "Au": "g/t", "Ag": "g/t",
         "density": "t/m³", "var_Mo": "%²", "var_Cu": "%²",
         "var_Re": "(g/t)²", "var_Au": "(g/t)²", "var_Ag": "(g/t)²"}
GRADE_UNIT_FACTOR = {"Mo": 1e-2, "Cu": 1e-2, "Re": 1e-6, "Au": 1e-6, "Ag": 1e-6}

LITH_COLORS: dict[str, str] = {
    "VN": "#f2c14e",   # 石英脉
    "STK": "#3fb8af",  # 网脉带
    "AND": "#7e8fa3",  # 安山岩
    "TUF": "#8cb369",  # 凝灰岩
    "BX": "#d97b59",   # 角砾岩
    "OVB": "#b39a75",  # 覆盖层
    "SKN": "#a678de",  # 矽卡岩
    "POR": "#d16ba5",  # 斑岩
}
LITH_NAMES: dict[str, str] = {
    "VN": "石英脉", "STK": "网脉带", "AND": "安山岩", "TUF": "凝灰岩",
    "BX": "角砾岩", "OVB": "覆盖层", "SKN": "矽卡岩", "POR": "斑岩",
}

# 二进制块体记录布局（float32 步长 24）
BLOCK_STRIDE = 24
BLOCK_FIELDS = [
    "rx", "ry", "rz",           # 0..2 渲染坐标（世界坐标减 render_origin）
    "sx", "sy", "sz",           # 3..5 块体尺寸
    "index", "level", "domain", # 6..8
    "is_leaf", "is_active", "volume",  # 9..11
    "grade_Mo", "grade_Cu", "grade_Re", "grade_Au", "grade_Ag",  # 12..16
    "var_Mo", "var_Cu", "var_Re", "var_Au", "var_Ag",            # 17..21
    "density", "tonnage",       # 22..23
]


def clean_json(obj: Any) -> Any:
    """递归把 numpy / NaN / Inf 转为 JSON 安全类型。"""
    if isinstance(obj, dict):
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_json(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return clean_json(obj.tolist())
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _oriented_vein_slab(surface: Any, z_mid: float, z_lo: float, z_hi: float,
                        width: float, origin: tuple[float, float, float],
                        strike_deg: float = 340.0, dip_deg: float = 75.0,
                        length_m: float = 880.0) -> Any:
    """构造严格闭合的解析陡倾脉板（走向 strike_deg、倾角 dip_deg、厚度 width m）。"""
    import math
    pts_s = np.asarray(surface.points, dtype=np.float64)
    near = pts_s[np.abs(pts_s[:, 2] - z_mid) < 120.0]
    src = near if len(near) >= 10 else pts_s
    cx, cy = float(np.median(src[:, 0])), float(np.median(src[:, 1]))

    sr = math.radians(strike_deg)
    strike_v = np.array([math.sin(sr), math.cos(sr), 0.0])      # 走向单位向量（北偏西 340°）
    dd_az = math.radians((strike_deg + 90.0) % 360.0)            # 倾向 070°
    dip_r = math.radians(dip_deg)
    dip_v = np.array([math.sin(dd_az) * math.cos(dip_r), math.cos(dd_az) * math.cos(dip_r), -math.sin(dip_r)])
    nrm = np.cross(strike_v, dip_v)
    nrm = nrm / np.linalg.norm(nrm)

    # 板体中心位于 z_mid，按上下界高程换算沿倾向半长度
    half_dip = (z_hi - z_lo) / (2.0 * math.sin(dip_r))
    half_len = length_m / 2.0
    hw = width / 2.0
    center = np.array([cx, cy, z_mid])
    corners = []
    for sgn_s, sgn_d, sgn_n in [
        (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
        (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
    ]:
        p = center + sgn_s * half_len * strike_v + sgn_d * half_dip * dip_v + sgn_n * hw * nrm
        corners.append(p - np.asarray(origin))
    quads = np.array([
        [0, 1, 2, 3], [4, 7, 6, 5],
        [0, 4, 5, 1], [1, 5, 6, 2],
        [2, 6, 7, 3], [3, 7, 4, 0],
    ], dtype=np.int64)
    import pyvista as pv
    faces = np.hstack([[4, *q] for q in quads]).astype(np.int64)
    m = pv.PolyData(np.asarray(corners), faces).triangulate()
    return m.clean().extract_surface(algorithm='dataset_surface')


def _thick_slab(surface: Any, half_thickness: float,
                origin: tuple[float, float, float]) -> Any:
    """沿法向偏移 ±half_thickness 构造闭合薄壳体（保留世界坐标再减 origin 由调用方做）。"""
    s = surface.triangulate()
    pts = np.asarray(s.points, dtype=np.float64)
    # 用 PyVista 计算法向（保证朝向一致）
    sn = s.compute_normals(cell_normals=False, split_vertices=False)
    nrm = np.asarray(sn.point_normals, dtype=np.float64)
    top = pts + nrm * half_thickness
    bot = pts - nrm * half_thickness
    faces = np.asarray(s.faces, dtype=np.int64).reshape(-1, 4)[:, 1:]

    n = len(pts)
    # 找边界边（只出现一次的边）
    edges = {}
    for a, b, c in faces:
        for u, v in ((a, b), (b, c), (c, a)):
            key = (int(min(u, v)), int(max(u, v)))
            if key in edges:
                edges[key] = None
            else:
                edges[key] = (int(u), int(v))
    boundary = [e for e in edges.values() if e is not None]

    all_pts = np.vstack([top, bot])
    tri_list = []
    for a, b, c in faces:
        tri_list.extend([(a, b, c), (n + a, n + c, n + b)])
    for u, v in boundary:
        tri_list.append((u, v, n + v))
        tri_list.append((u, n + v, n + u))
    flat_faces = np.hstack([[3, *t] for t in tri_list]).astype(np.int64)

    import pyvista as pv
    slab = pv.PolyData(all_pts, flat_faces)
    slab = slab.translate(-np.asarray(origin), inplace=False)
    return slab


def _domain_shell(blocks_df: pd.DataFrame, domain_id: int,
                  origin: tuple[float, float, float]) -> Any:
    """从块体表提取指定主域的外表面网格（仅渲染用）。"""
    import pyvista as pv
    sub = blocks_df[blocks_df["dominant_domain_id"].astype(str) == str(domain_id)]
    if sub.empty:
        return pv.PolyData()
    # 只取 level==0 父块避免重复面；若全为子块则用全部
    if (sub["level"] == 0).any():
        sub = sub[sub["level"] == 0]
    boxes = []
    for _, r in sub.iterrows():
        b = pv.Cube(center=(float(r["centroid_x"]), float(r["centroid_y"]),
                           float(r["centroid_z"])),
                    x_length=float(r["size_x"]), y_length=float(r["size_y"]),
                    z_length=float(r["size_z"])).triangulate()
        boxes.append(b)
    merged = pv.MultiBlock(boxes).combine()
    merged = merged.clean().extract_surface(algorithm="dataset_surface")
    return merged.translate(-np.asarray(origin), inplace=False)


class FrontendDataProvider:
    """缓存友好的前端数据提供器。"""

    def __init__(self, root: str | Path, service: Any):
        self.root = Path(root)
        self.service = service
        self._lock = threading.RLock()
        self._mesh_cache: dict[str, tuple[bytes, dict[str, Any]]] = {}
        self._block_cache: dict[tuple[str, str], dict[str, Any]] = {}

    # ------------------------------------------------------------ 基础
    def contexts(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "emas01",
                "name": "01-Emas 浅成金银脉（印尼爪哇）",
                "crs": "EPSG:32748 (WGS84 / UTM 48S)",
                "unit": "m",
                "axis": "X=东(E), Y=北(N), Z=高程向上 (右手系, Z-up)",
                "render_origin": [682000.0, 9242000.0, 500.0],
                "world_bounds": [682250.0, 682850.0, 9242480.0, 9243540.0,
                                 480.0, 1060.0],
                "note": "公开合成数据集 01-emas-epitermal (CC BY 4.0)；103 孔 / Au-Ag。",
            },
            {
                "id": "local-mo",
                "name": "本地斑岩 Mo-Cu 块体模型区",
                "crs": "MODEL-LOCAL (模型局部坐标, m)",
                "unit": "m",
                "axis": "X, Y 平面坐标, Z 高程向上 (Z-up)",
                "render_origin": [0.0, 0.0, -250.0],
                "world_bounds": [-50.0, 1050.0, -50.0, 1050.0, -540.0, 40.0],
                "note": "Phase 3C GemPy 地层 + Phase 3G 子块块体模型 + 资源评价域密度。",
            },
            {
                "id": "dh-epsg4547",
                "name": "DH 钻孔数据区（EPSG:4547）",
                "crs": "EPSG:4547",
                "unit": "m",
                "axis": "X=东, Y=北, Z 高程向上 (Z-up)",
                "render_origin": [5000.0, 5000.0, 200.0],
                "world_bounds": [4950.0, 5650.0, 4950.0, 5400.0, 180.0, 530.0],
                "note": "DH-001..DH-004 四孔实测编录（OVB/SKN/POR）与五元素化验；"
                        "与块体模型坐标原点不同，独立坐标场景显示。",
            },
        ]

    def _render_origin(self, context: str) -> tuple[float, float, float]:
        for c in self.contexts():
            if c["id"] == context:
                return tuple(c["render_origin"])  # type: ignore
        return (0.0, 0.0, 0.0)

    # ------------------------------------------------------------ 树结构
    def tree(self) -> dict[str, Any]:
        overview = self.service.project_overview()
        bm_runs = []
        for rid in self.service.block_runs():
            fr = self.service.blocks_frame(rid)
            bm_runs.append({
                "run_id": rid,
                "n_blocks": int(len(fr)) if fr is not None else 0,
                "has_vtu": self.service.block_vtu_path(rid) is not None,
            })
        latest_bm = self.service.latest_block_run() or ""
        orebit_run = None
        p = self.service.orebit_grid_path()
        if p is not None:
            orebit_run = next((x for x in p.parts if x.startswith("E01-")), None)

        groups = [
            {"id": "drillholes", "label": "Drillhole Data", "label_zh": "钻孔数据"},
            {"id": "geological", "label": "Geological Model", "label_zh": "地质模型"},
            {"id": "lithology", "label": "Lithology", "label_zh": "岩性", "parent": "geological"},
            {"id": "faults", "label": "Faults", "label_zh": "断层", "parent": "geological"},
            {"id": "intrusions", "label": "Intrusions", "label_zh": "侵入体", "parent": "geological"},
            {"id": "alteration", "label": "Alteration", "label_zh": "蚀变", "parent": "geological"},
            {"id": "domains", "label": "Mineralization Domains", "label_zh": "矿化域"},
            {"id": "block_model", "label": "Block Model", "label_zh": "块体模型"},
            {"id": "resource", "label": "Resource Evaluation", "label_zh": "资源评价"},
            {"id": "versions", "label": "Model Versions", "label_zh": "模型版本"},
        ]
        objects = [
            {"id": "dh-emas", "label": "CKR 钻孔组 (01-Emas)", "group": "drillholes",
             "kind": "drillholes", "context": "emas01", "color": "#f2c14e",
             "visible": True, "count": 103, "meta": {"prefix": "CKR"}},
            {"id": "dh-local", "label": "DH 钻孔组 (DH-001..004)", "group": "drillholes",
             "kind": "drillholes", "context": "dh-epsg4547", "color": "#f2c14e",
             "visible": False, "count": 4, "meta": {"prefix": "DH"}},
            {"id": "emas-topo", "label": "地形表面 (103 孔口高程)", "group": "lithology",
             "kind": "mesh", "context": "emas01", "color": "#6d7d74",
             "visible": False, "opacity": 0.55, "mesh": "topo",
             "meta": {"source": "collar.csv Delaunay 三角网"}},
            {"id": "emas-vein", "label": "石英脉体 VN (3.52 m)", "group": "lithology",
             "kind": "orebody", "context": "emas01", "color": "#f2c14e",
             "visible": True, "opacity": 0.85, "mesh": "vein_slab",
             "meta": {"lith_code": "VN", "volume_m3": 1553920.0,
                      "version": orebit_run or "E01"}},
            {"id": "emas-stk", "label": "网脉带壳体 STK (±4.6 m)", "group": "lithology",
             "kind": "mesh", "context": "emas01", "color": "#3fb8af",
             "visible": False, "opacity": 0.30, "mesh": "stk_slab",
             "meta": {"lith_code": "STK"}},
            {"id": "emas-bx", "label": "角砾岩单元壳体 BX (36 格)", "group": "lithology",
             "kind": "mesh", "context": "emas01", "color": "#d97b59",
             "visible": False, "opacity": 0.75, "mesh": "bx_cells",
             "meta": {"lith_code": "BX"}},
            {"id": "emas-lith-vti", "label": "岩性分类实体网格 (VTI 子集)", "group": "lithology",
             "kind": "mesh", "context": "emas01", "color": "#8cb369",
             "visible": False, "opacity": 0.55, "mesh": "lith_vti_cells",
             "meta": {"source": "orebit01_grid_classes.vti"}},
            {"id": "faults-empty", "label": "断层模型（未生成独立实体）", "group": "faults",
             "kind": "placeholder", "context": "emas01", "color": "#d94f4f",
             "visible": False, "disabled": True,
             "meta": {"note": "当前项目未建三维断层实体；钻孔结构面测量见 structure.csv (2 条)。"}},
            {"id": "intr-por", "label": "斑岩 POR（钻孔编录高亮）", "group": "intrusions",
             "kind": "intrusion_highlight", "context": "dh-epsg4547", "color": "#d16ba5",
             "visible": False,
             "meta": {"lith_code": "POR", "note": "在 DH 钻孔轨迹上以高亮色显示 POR 编录段，未建独立三维侵入体。"}},
            {"id": "alt-adl", "label": "高级泥化/硅化外带界 (9.02 m)", "group": "alteration",
             "kind": "mesh", "context": "emas01", "color": "#e9a23b",
             "visible": False, "opacity": 0.28, "mesh": "alt_9",
             "meta": {"threshold_m": 9.02}},
            {"id": "alt-arg", "label": "泥化带外缘 (24.08 m, ARG/PROP)", "group": "alteration",
             "kind": "mesh", "context": "emas01", "color": "#b57edc",
             "visible": False, "opacity": 0.20, "mesh": "alt_24",
             "meta": {"threshold_m": 24.08}},
            {"id": "mo-lith-iface", "label": "地层界面 (GemPy lith_id=1.5)", "group": "lithology",
             "kind": "mesh", "context": "local-mo", "color": "#5b9bd5",
             "visible": False, "opacity": 0.35, "mesh": "mo_lith_iface",
             "meta": {"source": "lith_block.vti"}},
            {"id": "dom-1", "label": "矿化域 1 (Domain 1 壳体)", "group": "domains",
             "kind": "mesh", "context": "local-mo", "color": "#3b82f6",
             "visible": False, "opacity": 0.25, "mesh": "domain_1",
             "meta": {"domain_id": "1"}},
            {"id": "dom-2", "label": "矿化域 2 (Domain 2 壳体)", "group": "domains",
             "kind": "mesh", "context": "local-mo", "color": "#f59e0b",
             "visible": False, "opacity": 0.25, "mesh": "domain_2",
             "meta": {"domain_id": "2"}},
            {"id": "bm-local", "label": "Mo-Cu 块体模型 (6,660 块)", "group": "block_model",
             "kind": "blocks", "context": "local-mo", "color": "#d4a643",
             "visible": False, "count": 6660, "opacity": 1.0, "meta": {"run_id": latest_bm,
             "elements": ANALYTES, "levels": [0, 1]}},
            {"id": "bm-emas", "label": "矿脉品位估值块体 (607 块)", "group": "block_model",
             "kind": "blocks", "context": "emas01", "color": "#f2c14e",
             "visible": False, "count": 607, "opacity": 1.0, "meta": {"dataset": "orebit_vein",
             "elements": ["Au", "Ag"]}},
            {"id": "res-resource", "label": "Mo-Cu 资源评价 (H-20261214…)", "group": "resource",
             "kind": "resource", "context": "local-mo", "color": "#34d399",
             "visible": False, "meta": {"resource_run": self.service.latest_run("resource_evaluation")}},
        ]
        # 版本节点
        for r in bm_runs:
            objects.append({
                "id": f"ver-{r['run_id']}", "label": r["run_id"], "group": "versions",
                "kind": "version", "version_kind": "block_model",
                "context": "local-mo", "color": "#94a3b8", "visible": False,
                "version": r["run_id"], "count": r["n_blocks"],
                "meta": {**r, "active": r["run_id"] == latest_bm},
            })
        for mu in sorted((self.root / "outputs" / "models" / "geological_versions").glob("*/lith_block.vti")):
            objects.append({
                "id": f"geo-{mu.parent.name}", "label": mu.parent.name, "group": "versions",
                "kind": "mesh", "version_kind": "geological_model",
                "context": "local-mo", "color": "#60a5fa", "visible": False,
                "opacity": 0.3, "version": mu.parent.name, "mesh": "mo_lith_iface",
                "meta": {"vti_path": str(mu.parent / "lith_block.vti")},
            })
        return {
            "project": "GeoLab — Orebit & Porphyry Demo",
            "groups": groups,
            "objects": objects,
            "block_runs": bm_runs,
            "latest_block_run": latest_bm,
            "resource_runs": self.service.resource_runs(),
            "orebit_run": orebit_run,
        }

    # ------------------------------------------------------------ 网格 GLB
    def mesh_glb(self, obj: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
        mesh_key = str(obj.get("mesh", ""))
        ctx = str(obj.get("context", "emas01"))
        cache_key = f"{obj['id']}:{mesh_key}:{obj.get('color')}"
        with self._lock:
            if cache_key not in self._mesh_cache:
                origin = self._render_origin(ctx)
                m = self._build_mesh(obj, origin)
                if m.n_points == 0:
                    raise ValueError("对象网格为空（未生成）")
                color = str(obj.get("color", "#d4a643"))
                opacity = float(obj.get("opacity", 1.0))
                glb = mesh_to_glb(m, origin=(0.0, 0.0, 0.0), color=color,
                                  opacity=opacity, name=str(obj.get("label", obj["id"])))
                info = {
                    "object_id": obj["id"], "context": ctx, "crs": self._context_crs(ctx),
                    "render_origin": list(origin),
                    "vertex_count": int(m.n_points), "face_count": int(m.n_cells),
                    "local_bounds": [float(x) for x in m.bounds],
                    "world_bounds": self._shift_bounds(m.bounds, origin),
                    "volume_m3": float(m.volume) if m.is_all_triangles else None,
                }
                self._mesh_cache[cache_key] = (glb, clean_json(info))
            return self._mesh_cache[cache_key]

    @staticmethod
    def _shift_bounds(bounds: Any, origin: tuple[float, float, float]) -> list[float]:
        b = [float(x) for x in bounds]
        return [b[0] + origin[0], b[1] + origin[0],
                b[2] + origin[1], b[3] + origin[1],
                b[4] + origin[2], b[5] + origin[2]]

    def _context_crs(self, ctx: str) -> str:
        return next(c["crs"] for c in self.contexts() if c["id"] == ctx)

    def _build_mesh(self, obj: dict[str, Any], origin: tuple[float, float, float]) -> Any:
        import pyvista as pv
        from scipy.spatial import Delaunay
        mesh_kind = str(obj.get("mesh"))
        if mesh_kind == "topo":
            col = pd.read_csv(self._latest_version_dir() / "collar.csv")
            col = col[col["hole_id"].str.startswith("CKR-")]
            xy = col[["x", "y"]].to_numpy(float)
            tri = Delaunay(xy)
            pts = col[["x", "y", "z"]].to_numpy(float)
            faces = np.hstack([[3, *f] for f in tri.simplices]).astype(np.int64)
            m = pv.PolyData(pts, faces).smooth(n_iter=2)
            return m.translate(-np.asarray(origin), inplace=False)
        if mesh_kind in ("vein_slab", "stk_slab", "alt_9", "alt_24"):
            grid_p = self.service.orebit_grid_path()
            surf_p = self.service.orebit_vein_surface_path()
            if surf_p is None or grid_p is None:
                raise ValueError("01-Emas 模型成果未生成")
            surf = pv.read(str(surf_p))
            g0 = pv.read(str(grid_p))
            grid = g0.cell_data_to_point_data()
            # PolyData.clip_box 不会切割跨越盒边界的超长三角形，会残留超出网格边界的碎片；
            # 改用实测模型走向/倾角 + 中心面交点拟合解析陡倾板状体，严格闭合、无越界三角面。
            center_plane = surf.slice(normal=(0.0, 0.0, 1.0), origin=(0.0, 0.0, float((g0.bounds[4] + g0.bounds[5]) / 2.0)))
            meta = self._orebit_meta()
            vc = meta.get("vein_centerline", {})
            th = float(vc.get("calibrated_thickness_m", 3.52))
            cal = meta.get("step4_zone_calibration", {})
            if mesh_kind in ("vein_slab", "stk_slab"):
                z_lo, z_hi = float(g0.bounds[4]) - 25.0, float(g0.bounds[5]) + 35.0
                full_w = th if mesh_kind == "vein_slab" else float(cal.get("t_stk_m", 4.6)) * 2.0
                slab = _oriented_vein_slab(
                    center_plane if center_plane.n_points else surf,
                    (float((g0.bounds[4] + g0.bounds[5]) / 2.0)),
                    z_lo, z_hi, full_w, origin,
                    strike_deg=340.0, dip_deg=75.0,
                    length_m=880.0 if mesh_kind == "vein_slab" else 920.0,
                )
                return slab
            dist = float(cal.get("t_adl_m" if mesh_kind == "alt_9" else "t_arg_m",
                                 9.02 if mesh_kind == "alt_9" else 24.08))
            return grid.contour(isosurfaces=[dist], scalars="dist_vein_m").translate(-np.asarray(origin), inplace=False)
        if mesh_kind == "bx_cells":
            g = pv.read(str(self.service.orebit_grid_path()))
            m = g.extract_cells(np.where(np.asarray(g.cell_data["lith_class"]) == 4)[0]).extract_surface()
            return m.translate(-np.asarray(origin), inplace=False)
        if mesh_kind == "lith_vti_cells":
            g = pv.read(str(self.service.orebit_grid_path()))
            m = g.extract_cells(np.where(np.asarray(g.cell_data["lith_class"]) > 0)[0]).extract_surface()
            return m.translate(-np.asarray(origin), inplace=False)
        if mesh_kind in ("mo_lith_iface", "domain_1", "domain_2"):
            vti_path = obj.get("meta", {}).get("vti_path")
            if mesh_kind == "mo_lith_iface":
                p = Path(vti_path) if vti_path else self.service.geological_grid_path()
                if p is None or not Path(p).exists():
                    p = self.root / "outputs" / "models" / "phase3c_demo" / "lith_block.vti"
                g = pv.read(str(p)).cell_data_to_point_data()
                m = g.contour(isosurfaces=[1.5], scalars="lith_id")
                return m.translate(-np.asarray(origin), inplace=False)
            dom = 1 if mesh_kind == "domain_1" else 2
            df = self.service.blocks_frame(self.service.latest_block_run())
            return _domain_shell(df, dom, origin)
        raise ValueError(f"未知网格类型: {mesh_kind}")

    def _orebit_meta(self) -> dict[str, Any]:
        p = self.service.orebit_grid_path()
        if p is None:
            return {}
        run = next((x for x in p.parts if x.startswith("E01-")), "")
        f = self.root / "outputs" / "reports" / "orebit01" / run / "run_meta.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        return {}

    # ------------------------------------------------------------ 钻孔
    def _latest_version_dir(self) -> Path:
        base = self.root / "data" / "processed" / "drillholes"
        dirs = sorted(d for d in base.glob("*") if d.is_dir() and (d / "collar.csv").exists())
        if not dirs:
            raise ValueError("无钻孔数据版本")
        return dirs[-1]

    def _trajectory_frame(self, version_run_id: str = "") -> pd.DataFrame | None:
        base = self.root / "data" / "processed" / "trajectories"
        if version_run_id and (base / version_run_id / "trajectories.parquet").exists():
            return pd.read_parquet(base / version_run_id / "trajectories.parquet")
        dirs = sorted(base.glob("*/trajectories.parquet"))
        if not dirs:
            return None
        return pd.read_parquet(dirs[-1])

    def drillhole_trajectories(self, context: str, color_by: str = "lith",
                               data_version: str = "") -> dict[str, Any]:
        with self._lock:
            t = self._trajectory_frame(data_version)
            vdir = self._latest_version_dir()
            collar = pd.read_csv(vdir / "collar.csv")
            lith = pd.read_csv(vdir / "lithology.csv")
            assay = pd.read_csv(vdir / "assay.csv")
            prefix = "CKR" if context == "emas01" else "DH"
            collar = collar[collar["hole_id"].str.startswith(prefix + "-")]
            hole_ids = sorted(collar["hole_id"].tolist())
            origin = self._render_origin(context)
            holes = []
            legend_codes = set()
            for hid in hole_ids:
                row_c = collar[collar["hole_id"] == hid].iloc[0]
                sub_t = (t[t["hole_id"] == hid].sort_values("md")
                         if t is not None else pd.DataFrame())
                if sub_t.empty:
                    continue
                pts = sub_t[["x", "y", "z"]].to_numpy(float)
                mds = sub_t["md"].to_numpy(float)
                # 轨迹折线顶点（世界坐标 + 渲染局部坐标）
                rel_pts = pts - np.asarray(origin)
                # 轨迹中点采样高程用于段级属性映射
                seg_mid_md = 0.5 * (mds[:-1] + mds[1:])
                sub_l = lith[lith["hole_id"] == hid]
                seg_lith = []
                for m in seg_mid_md:
                    hit = sub_l[(sub_l["from_depth"] <= m) & (sub_l["to_depth"] > m)]
                    code = str(hit["lithology_code"].iloc[0]) if len(hit) else "NA"
                    seg_lith.append(code)
                    legend_codes.add(code)
                seg_val: list[float | None] = []
                if color_by in ANALYTES:
                    sub_a = assay[(assay["hole_id"] == hid)
                                  & (assay["analyte"] == color_by)]
                    af = sub_a["from_depth"].to_numpy(float)
                    at = sub_a["to_depth"].to_numpy(float)
                    av = sub_a["value"].to_numpy(float)
                    for m in seg_mid_md:
                        idx = np.where((af <= m) & (at > m))[0]
                        seg_val.append(float(av[idx[0]]) if len(idx) else None)
                # 间隔采样的显示坐标串（世界坐标保留给查询，渲染坐标给 Three.js）
                holes.append({
                    "hole_id": hid,
                    "collar": [float(row_c["x"]), float(row_c["y"]), float(row_c["z"])],
                    "total_depth": float(row_c["total_depth"]),
                    "crs": str(row_c.get("coordinate_crs", "")),
                    "points_rel": np.round(rel_pts.reshape(-1), 3).tolist(),
                    "md": np.round(mds, 3).tolist(),
                    "seg_lith": seg_lith,
                    "seg_values": np.round(np.nan_to_num(np.array(seg_val, dtype=float),
                                                        nan=np.nan), 4).tolist()
                    if color_by in ANALYTES else [],
                })
            # JSON 安全清洗 seg_values 的 nan
            for h in holes:
                h["seg_values"] = [None if (v is None or math.isnan(v)) else v
                                   for v in h["seg_values"]]
            lith_colors = {c: LITH_COLORS.get(c, "#94a3b8") for c in sorted(legend_codes)}
            lith_names = {c: LITH_NAMES.get(c, c) for c in sorted(legend_codes)}
            return clean_json({
                "context": context, "color_by": color_by, "render_origin": list(origin),
                "crs": self._context_crs(context), "unit": "m",
                "n_holes": len(holes), "holes": holes,
                "lith_colors": lith_colors, "lith_names": lith_names,
                "data_versions": self._trajectory_versions(),
            })

    def _trajectory_versions(self) -> list[str]:
        base = self.root / "data" / "processed" / "trajectories"
        return sorted(p.parent.name for p in base.glob("*/trajectories.parquet"))

    def drillhole_detail(self, hole_id: str) -> dict[str, Any]:
        vdir = self._latest_version_dir()
        collar = pd.read_csv(vdir / "collar.csv")
        sub_c = collar[collar["hole_id"] == hole_id]
        if sub_c.empty:
            return {"found": False, "error": f"未找到钻孔 {hole_id}"}
        row_c = sub_c.iloc[0]
        lith = pd.read_csv(vdir / "lithology.csv")
        assay = pd.read_csv(vdir / "assay.csv")
        survey = pd.read_csv(vdir / "survey.csv")
        t = self._trajectory_frame()
        tr = t[t["hole_id"] == hole_id].sort_values("md") if t is not None else pd.DataFrame()
        l_sub = lith[lith["hole_id"] == hole_id].sort_values("from_depth")
        a_sub = assay[assay["hole_id"] == hole_id]
        s_sub = survey[survey["hole_id"] == hole_id].sort_values("md")
        by_analyte: dict[str, Any] = {}
        for an, grp in a_sub.groupby("analyte"):
            grp = grp.sort_values("from_depth")
            by_analyte[str(an)] = [
                {"from": float(r["from_depth"]), "to": float(r["to_depth"]),
                 "value": float(r["value"]), "unit": str(r["unit"]),
                 "below_detection": bool(r.get("below_detection", False))}
                for _, r in grp.iterrows()]
        intervals = [
            {"from": float(r["from_depth"]), "to": float(r["to_depth"]),
             "code": str(r["lithology_code"]),
             "desc": str(r.get("lithology_description", "")),
             "color": LITH_COLORS.get(str(r["lithology_code"]), "#94a3b8")}
            for _, r in l_sub.iterrows()]
        density_p = self.root / "data" / "processed" / "density"
        dens_recs = []
        dfiles = sorted(density_p.glob("*/density_samples.parquet"))
        if dfiles:
            ddf = pd.read_parquet(dfiles[-1])
            dsub = ddf[ddf["hole_id"] == hole_id]
            dens_recs = dsub[["from_depth", "to_depth", "density"]].to_dict("records")
        qc = self.service.qaqc_summary() or {}
        qc_findings = qc.get("findings", []) if isinstance(qc, dict) else []
        qc_mine = [f for f in qc_findings
                   if isinstance(f, dict) and str(f.get("hole_id", "")) == hole_id][:20]
        prefix = "CKR" if hole_id.startswith("CKR-") else "DH"
        return clean_json({
            "found": True, "hole_id": hole_id,
            "context": "emas01" if prefix == "CKR" else "dh-epsg4547",
            "collar": {"x": float(row_c["x"]), "y": float(row_c["y"]),
                       "z": float(row_c["z"]),
                       "crs": str(row_c.get("coordinate_crs", "")),
                       "total_depth": float(row_c["total_depth"])},
            "n_lith_intervals": len(intervals),
            "n_assay_intervals": len(a_sub),
            "n_survey_stations": len(s_sub),
            "lithology": intervals,
            "lith_colors": LITH_COLORS, "lith_names": LITH_NAMES,
            "assay": by_analyte,
            "assay_units": UNITS,
            "survey": s_sub.head(40).to_dict("records"),
            "trajectory": ([{"md": float(r["md"]), "x": float(r["x"]),
                             "y": float(r["y"]), "z": float(r["z"])}
                            for _, r in tr.iterrows()] if not tr.empty else []),
            "density_intervals": dens_recs,
            "qaqc": {"summary": qc.get("summary", "") if isinstance(qc, dict) else "",
                     "n_findings_total": len(qc_findings), "hole_findings": qc_mine},
        })

    # ------------------------------------------------------------ 块体二进制
    def block_table(self, dataset: str, run_id: str = "") -> dict[str, Any]:
        """构造块体标准表（numpy 列），缓存于内存。dataset: local | orebit_vein。"""
        key = (dataset, run_id)
        with self._lock:
            if key in self._block_cache:
                return self._block_cache[key]
            if dataset == "orebit_vein":
                grid_p = self.service.orebit_grid_path()
                g = pv.read(str(grid_p))
                au = self.service.orebit_grade_frame("Au")
                ag = self.service.orebit_grade_frame("Ag")
                from scipy.spatial import cKDTree
                if au is None:
                    raise ValueError("Orebit Au 估值表未生成")
                n = len(au)
                pos = au[["x", "y", "z"]].to_numpy(float)
                au_e = pd.to_numeric(au["estimated_grade"], errors="coerce").to_numpy(float)
                au_v = pd.to_numeric(au["kriging_variance"], errors="coerce").to_numpy(float) \
                    if "kriging_variance" in au.columns else np.full(n, np.nan)
                ag_e = np.full(n, np.nan)
                ag_v = np.full(n, np.nan)
                if ag is not None and len(ag):
                    d_ag, idx_ag = cKDTree(ag[["x", "y", "z"]].to_numpy(float)).query(pos)
                    matched = d_ag < 0.5
                    ag_e[matched] = pd.to_numeric(ag.iloc[idx_ag[matched]]["estimated_grade"],
                                                  errors="coerce").to_numpy(float)
                    if "kriging_variance" in ag.columns:
                        ag_v[matched] = pd.to_numeric(ag.iloc[idx_ag[matched]]["kriging_variance"],
                                                      errors="coerce").to_numpy(float)
                sx, sy, sz = float(g.spacing[0]) * 0.65, float(g.spacing[1]) * 0.65, float(g.spacing[2]) * 0.85
                data = {
                    "ids": [f"E01-V{str(i).zfill(4)}" for i in range(n)],
                    "x": pos[:, 0], "y": pos[:, 1], "z": pos[:, 2],
                    "sx": np.full(n, sx), "sy": np.full(n, sy), "sz": np.full(n, sz),
                    "level": np.zeros(n, dtype=np.int32),
                    "domain": np.ones(n, dtype=np.int32),
                    "is_leaf": np.ones(n, dtype=np.int32),
                    "is_active": np.ones(n, dtype=np.int32),
                    "volume": np.full(n, sx * sy * sz),
                    "density": np.full(n, np.nan), "tonnage": np.full(n, np.nan),
                    "grades": {"Au": au_e, "Ag": ag_e},
                    "vars": {"Au": au_v, "Ag": ag_v},
                    "render_origin": self._render_origin("emas01"),
                    "context": "emas01", "run_id": run_id or "orebit01-vein",
                    "elements": ["Au", "Ag"],
                }
            else:
                rid = run_id or self.service.latest_block_run()
                b = self.service.blocks_frame(rid)
                if b is None:
                    raise ValueError(f"块体表不存在: {rid}")
                est = self.service.block_estimates_frame(rid)
                n = len(b)
                gmap: dict[str, np.ndarray] = {a: np.full(n, np.nan) for a in ANALYTES}
                vmap: dict[str, np.ndarray] = {a: np.full(n, np.nan) for a in ANALYTES}
                b_idx = {str(bid): i for i, bid in enumerate(b["block_id"])}
                if est is not None and {"block_id", "analyte", "estimated_grade"} <= set(est.columns):
                    for an in ANALYTES:
                        sub = est[est["analyte"] == an]
                        for s, (_, r) in zip(sub["block_id"].astype(str), sub.iterrows()):
                            if s in b_idx:
                                gmap[an][b_idx[s]] = (float(r["estimated_grade"])
                                                      if pd.notna(r["estimated_grade"]) else np.nan)
                                vmap[an][b_idx[s]] = (float(r["kriging_variance"])
                                                      if pd.notna(r.get("kriging_variance")) else np.nan)
                # 密度与吨位来自既有资源评价（不修改原文件）
                density = np.full(n, np.nan)
                tonnage = np.full(n, np.nan)
                res_runs = self.service.resource_runs()
                if res_runs:
                    rdf = self.service.resource_frame("block_domain_resource", res_runs[-1])
                    if rdf is not None and len(rdf):
                        grp = rdf.groupby("block_id").agg(
                            ton=("tonnage", "sum"), effv=("effective_volume", "sum"))
                        den_map = grp["ton"].to_dict()
                        vol_map = grp["effv"].to_dict()
                        for i, bid in enumerate(b["block_id"].astype(str)):
                            if bid in den_map:
                                tonnage[i] = float(den_map[bid])
                                if vol_map.get(bid):
                                    density[i] = tonnage[i] / float(vol_map[bid])
                # 父块/子块尺寸：blocks.parquet 已有精确 size_x/y/z
                data = {
                    "ids": b["block_id"].astype(str).tolist(),
                    "x": b["centroid_x"].to_numpy(float),
                    "y": b["centroid_y"].to_numpy(float),
                    "z": b["centroid_z"].to_numpy(float),
                    "sx": b["size_x"].to_numpy(float),
                    "sy": b["size_y"].to_numpy(float),
                    "sz": b["size_z"].to_numpy(float),
                    "level": b["level"].to_numpy(int),
                    "domain": pd.to_numeric(b["dominant_domain_id"], errors="coerce").fillna(0).to_numpy(int),
                    "is_leaf": b["is_leaf"].to_numpy(bool).astype(int),
                    "is_active": b["is_active"].to_numpy(bool).astype(int),
                    "volume": b["block_volume"].to_numpy(float)
                        if "block_volume" in b.columns else (b["size_x"] * b["size_y"] * b["size_z"]).to_numpy(float),
                    "density": density, "tonnage": tonnage,
                    "grades": gmap, "vars": vmap,
                    "render_origin": self._render_origin("local-mo"),
                    "context": "local-mo", "run_id": rid, "elements": ANALYTES,
                }
            self._block_cache[key] = data
            return data

    def block_runs_info(self) -> list[dict[str, Any]]:
        out = []
        for rid in self.service.block_runs():
            b = self.service.blocks_frame(rid)
            vtu = self.service.block_vtu_path(rid)
            grades = False
            if vtu is not None:
                try:
                    import pyvista as _pv
                    m = _pv.read(str(vtu))
                    grades = "grade_Mo" in m.cell_data
                except Exception:
                    grades = False
            out.append({"run_id": rid, "n_blocks": int(len(b)) if b is not None else 0,
                        "has_vtu": vtu is not None, "has_grades": grades})
        return out

    def block_manifest(self, dataset: str, run_id: str = "") -> dict[str, Any]:
        t = self.block_table(dataset, run_id)
        n = len(t["ids"])
        origin = t["render_origin"]
        rx = t["x"] - origin[0]
        ry = t["y"] - origin[1]
        rz = t["z"] - origin[2]
        bounds_local = [float(np.min(rx - t["sx"] / 2)), float(np.max(rx + t["sx"] / 2)),
                        float(np.min(ry - t["sy"] / 2)), float(np.max(ry + t["sy"] / 2)),
                        float(np.min(rz - t["sz"] / 2)), float(np.max(rz + t["sz"] / 2))] if n else [0]*6
        el_stats = {}
        for an in t["elements"]:
            g = t["grades"][an]
            ok = g[np.isfinite(g)]
            el_stats[an] = {"n_estimated": int(len(ok)),
                            "min": float(ok.min()) if len(ok) else None,
                            "max": float(ok.max()) if len(ok) else None,
                            "mean": float(ok.mean()) if len(ok) else None}
        return clean_json({
            "dataset": dataset, "run_id": t["run_id"], "context": t["context"],
            "n_blocks": n, "render_origin": list(origin),
            "crs": self._context_crs(t["context"]), "unit": "m",
            "stride": BLOCK_STRIDE, "fields": BLOCK_FIELDS,
            "bounds_local": bounds_local, "elements": t["elements"], "units": UNITS,
            "element_stats": el_stats,
            "levels": sorted(set(int(x) for x in t["level"])),
            "domains": sorted(set(int(x) for x in t["domain"] if int(x) > 0)),
        })

    def block_binary(self, dataset: str, run_id: str = "", offset: int = 0,
                     limit: int | None = None, scale: int = 1) -> tuple[bytes, dict[str, Any]]:
        t = self.block_table(dataset, run_id)
        n_total = len(t["ids"])
        if scale > 1:
            return self._benchmark_blocks(min(max(scale, 1), 200000))
        start = max(0, int(offset))
        end = n_total if limit is None else min(n_total, start + int(limit))
        sub_n = end - start
        arr = np.zeros((sub_n, BLOCK_STRIDE), dtype=np.float32)
        sl = slice(start, end)
        ox, oy, oz = t["render_origin"]
        arr[:, 0] = t["x"][sl] - ox
        arr[:, 1] = t["y"][sl] - oy
        arr[:, 2] = t["z"][sl] - oz
        arr[:, 3] = t["sx"][sl]
        arr[:, 4] = t["sy"][sl]
        arr[:, 5] = t["sz"][sl]
        arr[:, 6] = np.arange(start, end)
        arr[:, 7] = t["level"][sl]
        arr[:, 8] = t["domain"][sl]
        arr[:, 9] = t["is_leaf"][sl]
        arr[:, 10] = t["is_active"][sl]
        arr[:, 11] = t["volume"][sl]
        for i, an in enumerate(ANALYTES):
            arr[:, 12 + i] = t["grades"].get(an, np.full(n_total, np.nan))[sl]
            arr[:, 17 + i] = t["vars"].get(an, np.full(n_total, np.nan))[sl]
        arr[:, 22] = t["density"][sl]
        arr[:, 23] = t["tonnage"][sl]
        meta = {"count": int(sub_n), "offset": int(start), "total": int(n_total),
                "stride": BLOCK_STRIDE, "run_id": t["run_id"], "dataset": dataset}
        return arr.tobytes(), meta

    def _benchmark_blocks(self, count: int) -> tuple[bytes, dict[str, Any]]:
        """性能压测专用：把真实块体模板在 X/Y 方向平铺复制 count 个实例。

        不写入任何模型文件，dataset='benchmark' 显式标识压测数据。
        """
        t = self.block_table("local", "")
        n_base = len(t["ids"])
        arr = np.zeros((count, BLOCK_STRIDE), dtype=np.float32)
        reps_x = int(math.ceil(math.sqrt(count / n_base))) + 1
        for i in range(count):
            b = i % n_base
            rep = i // n_base
            gx, gy = rep % reps_x, rep // reps_x
            arr[i, 0] = (t["x"][b] - 0.0) + gx * 1100.0
            arr[i, 1] = (t["y"][b] - 0.0) + gy * 1100.0
            arr[i, 2] = t["z"][b] + 250.0
            arr[i, 3:6] = [t["sx"][b], t["sy"][b], t["sz"][b]]
            arr[i, 6] = i
            arr[i, 7] = t["level"][b]
            arr[i, 8] = t["domain"][b]
            arr[i, 9:11] = [t["is_leaf"][b], t["is_active"][b]]
            arr[i, 11] = t["volume"][b]
            for k, an in enumerate(ANALYTES):
                arr[i, 12 + k] = t["grades"][an][b]
                arr[i, 17 + k] = t["vars"][an][b]
            arr[i, 22:24] = [t["density"][b], t["tonnage"][b]]
        return arr.tobytes(), {"count": int(count), "stride": BLOCK_STRIDE,
                               "run_id": "BENCHMARK", "dataset": "benchmark"}

    def block_detail(self, dataset: str, block_id: str, run_id: str = "") -> dict[str, Any]:
        t = self.block_table(dataset, run_id)
        try:
            idx = t["ids"].index(str(block_id))
        except ValueError:
            # 支持索引字符串（压测模式）
            if dataset == "benchmark" and str(block_id).isdigit():
                i = int(block_id)
                if i < 0 or i >= 1000000:
                    return {"found": False}
                return {"found": True, "block_id": f"BENCH-{i}", "index": i,
                        "benchmark": True}
            return {"found": False, "error": f"未找到 block_id={block_id}"}
        grades = {an: (float(t["grades"][an][idx])
                       if an in t["grades"] and np.isfinite(t["grades"][an][idx]) else None)
                  for an in ANALYTES}
        grade_vars = {an: (float(t["vars"][an][idx])
                           if an in t["vars"] and np.isfinite(t["vars"][an][idx]) else None)
                      for an in ANALYTES}
        vol = float(t["volume"][idx])
        den = float(t["density"][idx]) if np.isfinite(t["density"][idx]) else None
        ton = float(t["tonnage"][idx]) if np.isfinite(t["tonnage"][idx]) else None
        metals_t = {an: (ton * grades[an] * GRADE_UNIT_FACTOR[an]
                         if (ton is not None and grades[an] is not None) else None)
                    for an in ANALYTES}
        ox, oy, oz = t["render_origin"]
        return clean_json({
            "found": True, "dataset": dataset, "run_id": t["run_id"],
            "block_id": t["ids"][idx], "index": idx,
            "size": [float(t["sx"][idx]), float(t["sy"][idx]), float(t["sz"][idx])],
            "world_center": [float(t["x"][idx]), float(t["y"][idx]), float(t["z"][idx])],
            "render_center": [float(t["x"][idx] - ox), float(t["y"][idx] - oy),
                              float(t["z"][idx] - oz)],
            "volume": vol, "level": int(t["level"][idx]),
            "block_scale": "父块 (level 0)" if int(t["level"][idx]) == 0 else f"子块 (level {int(t['level'][idx])})",
            "domain": int(t["domain"][idx]), "is_leaf": bool(t["is_leaf"][idx]),
            "is_active": bool(t["is_active"][idx]),
            "density": den, "tonnage": ton,
            "grades": grades, "units": UNITS, "kriging_variance": grade_vars,
            "metal_tonnes": metals_t,
            "crs": self._context_crs(t["context"]), "context": t["context"],
        })

    def query_blocks(self, dataset: str, run_id: str = "", element: str = "Mo",
                     min_grade: float | None = None, max_grade: float | None = None,
                     domain_ids: list[str] | None = None, limit: int = 200) -> dict[str, Any]:
        t = self.block_table(dataset, run_id)
        n = len(t["ids"])
        mask = np.ones(n, dtype=bool)
        if element in t["grades"]:
            g = t["grades"][element]
            if min_grade is not None:
                mask &= np.isfinite(g) & (g >= float(min_grade))
            if max_grade is not None:
                mask &= np.isfinite(g) & (g <= float(max_grade))
        if domain_ids:
            mask &= np.isin(t["domain"], [int(d) for d in domain_ids])
        idxs = np.where(mask)[0]
        sub_ids = [t["ids"][i] for i in idxs[:limit]]
        return clean_json({
            "n_matched": int(len(idxs)), "total": n,
            "block_ids": sub_ids, "indices": idxs[:limit].tolist(),
            "element": element,
            "grade_mean": float(np.nanmean(t["grades"][element][idxs]))
            if element in t["grades"] and len(idxs) and np.isfinite(np.nanmean(t["grades"][element][idxs])) else None,
        })

    # ------------------------------------------------------------ 统计 / 地质统计 / 资源
    def grade_statistics(self, dataset: str = "local", run_id: str = "",
                         element: str = "Mo") -> dict[str, Any]:
        t = self.block_table(dataset, run_id)
        g = t["grades"].get(element, np.array([]))
        ok = g[np.isfinite(g)]
        hist, edges = (np.histogram(ok, bins=24) if len(ok) else (np.array([]), np.array([])))
        comps = self.service.composites_frame()
        comp_stats = {}
        if comps is not None and "analyte" in comps.columns:
            for an, grp in comps.groupby("analyte"):
                cg = pd.to_numeric(grp["grade"], errors="coerce").to_numpy(float)
                cg = cg[np.isfinite(cg)]
                if len(cg):
                    comp_stats[str(an)] = {"n": int(len(cg)), "mean": float(cg.mean()),
                                          "std": float(cg.std(ddof=1)) if len(cg) > 1 else 0.0,
                                          "min": float(cg.min()), "max": float(cg.max())}
        return clean_json({
            "dataset": dataset, "run_id": t["run_id"], "element": element,
            "unit": UNITS.get(element, ""), "n": int(len(ok)), "n_total": len(g),
            "mean": float(ok.mean()) if len(ok) else None,
            "std": float(ok.std(ddof=1)) if len(ok) > 1 else 0.0,
            "min": float(ok.min()) if len(ok) else None,
            "p10": float(np.percentile(ok, 10)) if len(ok) else None,
            "median": float(np.median(ok)) if len(ok) else None,
            "p90": float(np.percentile(ok, 90)) if len(ok) else None,
            "max": float(ok.max()) if len(ok) else None,
            "histogram": {"counts": hist.tolist(), "edges": np.round(edges, 5).tolist()},
            "composite_stats": comp_stats,
        })

    def grade_tonnage(self, dataset: str = "local", run_id: str = "",
                      element: str = "Mo", cutoffs: list[float] | None = None) -> dict[str, Any]:
        t = self.block_table(dataset, run_id)
        g = t["grades"].get(element, np.array([]))
        ton = t["tonnage"] if np.isfinite(t["tonnage"]).any() else t["volume"] * 2.75
        if cutoffs is None:
            cutoffs = sorted(cutoff_results_cutoffs(self.service, element))
            ok_g = g[np.isfinite(g)]
            if len(ok_g):
                gmin, gp98 = float(np.min(ok_g)), float(np.percentile(ok_g, 98))
                # 历史 Cut-off 配置若全部低于当前块体品位下限（无区分度），改用块体品位分位 Cut-off
                if gmin > 0 and max(cutoffs) < gmin and gp98 > gmin:
                    cutoffs = [round(float(x), 3) for x in np.linspace(gmin, gp98, 8)]
        rows = []
        for c in cutoffs:
            mask = np.isfinite(g) & (g >= c)
            ot = float(ton[mask].sum())
            mg = float(np.sum(g[mask] * ton[mask]) / ot) if ot > 0 else None
            metal = ot * mg * GRADE_UNIT_FACTOR.get(element, 1e-2) if mg is not None else None
            rows.append({"cutoff": c, "ore_tonnage": ot, "average_grade": mg,
                         "metal_tonnes": metal, "n_blocks": int(mask.sum())})
        # 同时给 40 点平滑曲线
        ok = g[np.isfinite(g)]
        curve = []
        if len(ok):
            grid = np.linspace(float(np.min(ok)), float(np.percentile(ok, 98)), 40)
            for c in grid:
                m = np.isfinite(g) & (g >= c)
                ot = float(ton[m].sum())
                mg = float(np.sum(g[m] * ton[m]) / ot) if ot > 0 else 0.0
                curve.append({"cutoff": float(c), "ore_tonnage": ot, "average_grade": mg,
                              "metal_tonnes": ot * mg * GRADE_UNIT_FACTOR.get(element, 1e-2)})
        return clean_json({"element": element, "unit": UNITS.get(element, ""), "rows": rows, "curve": curve})

    def variogram_data(self) -> dict[str, Any]:
        base = self.root / "outputs" / "models" / "variograms"
        ep = sorted(base.glob("experimental/*/experimental_variogram.parquet"))
        fp = sorted(base.glob("fitted/*/fitted_meta_synth_iso.json"))
        out: dict[str, Any] = {"experimental": [], "models": []}
        if ep:
            df = pd.read_parquet(ep[-1])
            out["run_id"] = ep[-1].parent.name
            out["experimental"] = df.to_dict("records")
        if fp:
            meta = json.loads(fp[-1].read_text(encoding="utf-8"))
            out["models"] = meta.get("models", [])
        # Orebit Au 变异函数拟合参数
        om = self._orebit_meta()
        au_fit = om.get("step5_grade", {}).get("Au", {}).get("fit", {})
        out["orebit_au"] = au_fit
        return clean_json(out)

    def cross_validation_data(self) -> dict[str, Any]:
        cv_dirs = sorted((self.root / "outputs" / "reports" / "cross_validation").glob("*/cv_summary.json"))
        summary = json.loads(cv_dirs[-1].read_text(encoding="utf-8")) if cv_dirs else {}
        loocv_pts = []
        rmse_mae = {}
        if cv_dirs:
            files = sorted(cv_dirs[-1].parent.glob("cv_loocv_*.parquet"))
            all_rows = []
            for f in files:
                df = pd.read_parquet(f)
                all_rows.extend(df.head(60).to_dict("records"))
            # 统一列名查找 actual / estimated
            for r in all_rows:
                act = None; est = None
                for k in ("actual", "observed", "true_grade", "actual_grade", "y_true"):
                    if k in r and pd.notna(r[k]):
                        act = float(r[k]); break
                for k in ("estimated", "predicted", "pred_grade", "estimate", "y_pred"):
                    if k in r and pd.notna(r[k]):
                        est = float(r[k]); break
                if act is not None and est is not None:
                    loocv_pts.append({"actual": act, "estimated": est, "domain": str(r.get("domain_id", r.get("estimation_domain_id", "")))})
        # Orebit Au LOOCV 记录（真实字段）
        om_dir = sorted((self.root / "outputs" / "models" / "orebit01").glob("*/cv_loocv_au_records.parquet"))
        orebit_cv = {}
        if om_dir:
            odf = pd.read_parquet(om_dir[-1])
            cols = list(odf.columns)
            act_col = next((c for c in ("actual", "grade", "composite_grade", "y_true", "observed") if c in cols), None)
            est_col = next((c for c in ("estimated", "estimate", "predicted", "prediction", "y_pred") if c in cols), None)
            orebit_cv = {"columns": cols, "n": int(len(odf))}
            if act_col and est_col:
                a = odf[act_col].to_numpy(float)
                e = odf[est_col].to_numpy(float)
                ok = np.isfinite(a) & np.isfinite(e)
                mae = float(np.mean(np.abs(a[ok] - e[ok])))
                rmse = float(np.sqrt(np.mean((a[ok] - e[ok]) ** 2)))
                orebit_cv.update({"act_col": act_col, "est_col": est_col,
                                  "mae": mae, "rmse": rmse,
                                  "points": [{"actual": float(a[i]), "estimated": float(e[i])}
                                             for i in np.where(ok)[0][:400]]})
        return clean_json({"run_id": cv_dirs[-1].parent.name if cv_dirs else None,
                           "summary": summary, "points": loocv_pts[:400],
                           "orebit_au": orebit_cv})

    def resource_data(self, run_id: str = "") -> dict[str, Any]:
        from web_app.tool_registry import _run_resource_report
        class _S: pass
        s = _S()
        s.service = self.service
        res = _run_resource_report(s, run_id or None)
        run_id = run_id or self.service.latest_run("resource_evaluation") or ""
        tot_row = self.service.resource_frame("domain_resource_summary", run_id)
        tot = {"tonnage": 0.0, "volume": 0.0, "metal": {a: 0.0 for a in ANALYTES},
               "grade_weighted": {a: 0.0 for a in ANALYTES}}
        if tot_row is not None:
            for _, r in tot_row.iterrows():
                t = float(r["total_tonnage"])
                tot["tonnage"] += t
                tot["volume"] += float(r["total_volume"])
                for a in ANALYTES:
                    m = (r.get("metal") or {}).get(a)
                    g = (r.get("grade") or {}).get(a)
                    if m is not None:
                        tot["metal"][a] += float(m)
                    if g is not None:
                        tot["grade_weighted"][a] += float(g) * t
        for a in ANALYTES:
            tot["grade_weighted"][a] = (tot["grade_weighted"][a] / tot["tonnage"]
                                        if tot["tonnage"] else None)
        return clean_json({"report": res.get("report", {}), "totals": tot,
                           "run_ids": self.service.resource_runs()})


def cutoff_results_cutoffs(service: Any, element: str) -> list[float]:
    rid = service.latest_run("resource_evaluation")
    df = service.resource_frame("cutoff_results", rid)
    if df is None or "analyte" not in df.columns:
        return [0.03, 0.05, 0.08, 0.1, 0.15, 0.2]
    sub = df[df["analyte"] == element]
    vals = sorted(set(float(v) for v in sub["cutoff"]))
    return vals or [0.05, 0.1, 0.2]
