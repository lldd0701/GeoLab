"""把 Orebit 01-Emas 验收模型导出为单文件、可脱机浏览的 HTML。

用途：不启动 Python 服务、不联网，双击 HTML 就能旋转/缩放查看
石英脉、网脉晕、角砾带、Au 品位壳、矿脉中线面与钻孔轨迹。

依赖：pyvista（读取 VTI/VTP）、scipy（品位映射）、three.js（已随包内联）。
用法：
    python scripts/export_orebit_offline.py [--run-id E01-...] [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pyvista as pv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from web_app.project_service import ProjectService  # noqa: E402

VENDOR_JS = ROOT / "outputs" / "offline" / "vendor" / "three.min.js"


# ----------------------------------------------------------------- 颜色
def turbo(t: np.ndarray) -> np.ndarray:
    """品位色带（0-1 → RGB 0-255）。

    不用 turbo 原色带：其低端接近黑蓝，在深色背景上把低品位块渲染成
    "黑块"，看起来像未着色的散块。这里改用以蓝→青→琥珀→红的分段色带，
    低端亮度足够。
    """
    t = np.clip(np.asarray(t, dtype=float), 0.0, 1.0)
    stops = np.array([0.0, 0.35, 0.7, 1.0])
    cols = np.array([[46, 104, 176], [40, 190, 220],
                     [250, 190, 60], [232, 82, 60]], dtype=float)
    out = np.stack([np.interp(t, stops, cols[:, i]) for i in range(3)], axis=-1)
    return out.astype(int)


# ------------------------------------------------------------- 几何导出
def mesh_payload(surf: pv.PolyData, center: np.ndarray,
                 scalars: np.ndarray | None = None,
                 color: str | None = None,
                 alpha: float = 1.0) -> dict:
    """三角面片 → 非索引顶点数组（含每顶点颜色）。

    `scalars` 必须与 `surf.points` 一一对应：若内部再 triangulate 一次，
    pyvista 可能压缩/重排点号，颜色数组就会错位（表现为部分体素变黑）。
    因此已全三角的面片直接使用，不重复三角化。
    """
    try:
        is_tri = bool(surf.is_all_triangles)
    except Exception:  # noqa: BLE001 —— 老版本 pyvista 无该属性
        is_tri = False
    tri = surf if is_tri else surf.triangulate()
    pts = np.asarray(tri.points, dtype=float) - center
    faces = np.asarray(tri.faces).reshape(-1, 4)[:, 1:]
    verts = pts[faces.reshape(-1)]          # (3T, 3)

    if scalars is not None:
        if len(scalars) != len(tri.points):
            raise ValueError(
                f"scalars 长度 {len(scalars)} 与顶点数 {len(tri.points)} 不一致")
        rgb = turbo(scalars)
        # 非索引顶点按面角展开：必须按 faces 索引取色，
        # 不能 np.repeat（顶点数 ≠ 面角数，错位会让部分体素变黑）
        cols = rgb[faces.reshape(-1)]
    else:
        rgb = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)])
        cols = np.tile(rgb, (len(verts), 1))

    return {
        "pos": np.round(verts, 1).astype(float).ravel().tolist(),
        "col": np.round(cols / 255.0, 3).ravel().tolist(),
        "alpha": alpha,
        "tris": int(len(faces)),
    }


def layer_from_mask(grid: pv.UnstructuredGrid, mask: np.ndarray,
                    center: np.ndarray, **kw) -> dict | None:
    idx = np.where(mask)[0]
    if len(idx) == 0:
        return None
    sub = grid.extract_cells(idx)
    return mesh_payload(sub.extract_surface(), center, **kw)


# ------------------------------------------------------------------ 主流程
def build(run_id: str | None, out_dir: Path) -> Path:
    svc = ProjectService(ROOT)
    grid_path = svc.orebit_grid_path()
    if grid_path is None:
        raise SystemExit("未找到 Orebit 网格（orebit01_grid_classes.vti）")
    if run_id:
        hit = [p for p in grid_path.parents if p.name == run_id]
        if not hit:
            alt = (ROOT / "outputs" / "models" / "orebit01" / run_id
                   / "orebit01_grid_classes.vti")
            if not alt.exists():
                raise SystemExit(f"找不到 run {run_id}")
            grid_path = alt
    run_id = next((p.name for p in grid_path.parents
                   if p.name.startswith("E01-")), grid_path.parent.name)

    grid = pv.read(str(grid_path))
    center = np.array(grid.center, dtype=float)

    # 品位映射（与工作台同一套 cKDTree 精确匹配）
    from scipy.spatial import cKDTree
    tree = cKDTree(grid.cell_centers().points)
    grades: dict[str, np.ndarray] = {}
    for an in ("Au", "Ag"):
        fr = svc.orebit_grade_frame(an)
        if fr is None or "estimated_grade" not in fr.columns:
            continue
        ok = fr[fr["estimated_grade"].notna()]
        if ok.empty:
            continue
        dist, idx = tree.query(ok[["x", "y", "z"]].to_numpy())
        keep = dist < 1.0
        arr = np.full(grid.n_cells, np.nan)
        arr[idx[keep]] = ok["estimated_grade"].to_numpy()[keep]
        grades[an] = arr
        grid.cell_data[f"{an.lower()}_est"] = arr

    lith = np.asarray(grid.cell_data["lith_class"])
    layers: list[dict] = []

    def add(name, label, payload, color, on=True):
        if payload is None:
            return
        layers.append({"id": name, "label": label, "color": color,
                       "on": on, **payload})

    add("vein", "石英脉 VN (571 单元)",
        layer_from_mask(grid, lith == 1.0, center, color="#e8b339"),
        "#e8b339")
    add("stock", "网脉晕 STK (753 单元)",
        layer_from_mask(grid, lith == 2.0, center, color="#7fb3d5", alpha=0.35),
        "#7fb3d5", on=False)
    add("breccia", "角砾带 BX (36 单元)",
        layer_from_mask(grid, lith == 4.0, center, color="#b388eb"),
        "#b388eb", on=False)

    au = grades.get("Au")
    au_range = None
    if au is not None and np.isfinite(au).any():
        lo, hi = float(np.nanmin(au)), float(np.nanmax(au))
        au_range = [round(lo, 2), round(hi, 2)]
        cut = 1.0
        mask = np.isfinite(au) & (au >= cut)
        sub = grid.extract_cells(np.where(mask)[0])
        sub = sub.cell_data_to_point_data()
        surf = sub.extract_surface().triangulate()
        vals = np.asarray(surf.point_data["au_est"], dtype=float)
        ok = np.isfinite(vals)
        vals = np.where(ok, (vals - cut) / max(hi - cut, 1e-9), 0.0)
        # 默认开启：607 个估值点与矿脉实体单元逐点重合（<1e-6 m）
        add("au", f"Au 品位估值 ≥ {cut:g} g/t（{int(mask.sum())} 单元）",
            mesh_payload(surf, center, scalars=vals), "#ff5c39")

    ag = grades.get("Ag")
    if ag is not None and np.isfinite(ag).any():
        lo, hi = float(np.nanmin(ag)), float(np.nanmax(ag))
        cut = 5.0
        mask = np.isfinite(ag) & (ag >= cut)
        if mask.any():
            sub = grid.extract_cells(np.where(mask)[0])
            sub = sub.cell_data_to_point_data()
            surf = sub.extract_surface().triangulate()
            vals = np.asarray(surf.point_data["ag_est"], dtype=float)
            ok = np.isfinite(vals)
            vals = np.where(ok, (vals - cut) / max(hi - cut, 1e-9), 0.0)
            add("ag", f"Ag 品位估值 ≥ {cut:g} g/t（{int(mask.sum())} 单元）",
                mesh_payload(surf, center, scalars=vals), "#58a6ff", on=False)

    surf_path = svc.orebit_vein_surface_path()
    if surf_path is not None:
        vs = pv.read(str(surf_path))
        # 中线面是局部 (u,v,0) 参考平面，拟合范围大于网格；裁剪到网格包围盒
        vs = vs.clip_box(grid.bounds, invert=False)
        add("surface", "矿脉中线面 VTP（裁剪至模型范围）",
            mesh_payload(vs, center, color="#8fbc8f", alpha=0.22), "#8fbc8f")

    # 钻孔轨迹
    holes: list[dict] = []
    try:
        from ingestion_engine.trajectories import latest_trajectories_frame
        traj = latest_trajectories_frame(ROOT)
    except Exception:  # noqa: BLE001
        traj = None
    if traj is not None and len(traj):
        seg: list[float] = []
        for hid, g in traj.groupby("hole_id"):
            g = g.sort_values("md")
            p = np.column_stack([g["x"], g["y"], g["z"]]).astype(float) - center
            if len(p) < 2:
                continue
            seg.extend((p[:-1] * 1.0).ravel().tolist())
            seg.extend((p[1:] * 1.0).ravel().tolist())
            holes.append({"id": str(hid),
                          "x": round(float(p[-1][0]), 1),
                          "y": round(float(p[-1][1]), 1),
                          "z": round(float(p[-1][2]), 1)})
        if seg:
            layers.append({"id": "holes", "label": f"钻孔轨迹（{len(holes)} 孔）",
                           "color": "#dfe6e9", "on": True, "line": True,
                           "pos": np.round(np.array(seg), 1).tolist(),
                           "alpha": 0.85, "tris": 0})

    bounds = np.array(grid.bounds, dtype=float)
    meta = {
        "run_id": run_id,
        "grid": str(grid_path.name),
        "n_cells": int(grid.n_cells),
        "spacing": " × ".join(f"{v:.0f}" for v in grid.spacing),
        "dims": [int(d) for d in grid.dimensions],
        "center": [round(float(v), 1) for v in center],
        "bounds": [round(float(v), 1) for v in bounds],
        "extent": [round(float(bounds[1] - bounds[0]), 1),
                   round(float(bounds[3] - bounds[2]), 1),
                   round(float(bounds[5] - bounds[4]), 1)],
        "au_range": au_range,
        "au_cut": 1.0,
        "ag_range": ([round(float(np.nanmin(grades["Ag"])), 2),
                      round(float(np.nanmax(grades["Ag"])), 2)]
                     if "Ag" in grades else None),
        "n_holes": len(holes),
        "units": "m (EPSG:32748 / UTM 48S)",
    }

    html = render_html(meta, layers)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"orebit01_{run_id}_offline.html"
    out.write_text(html, encoding="utf-8")
    return out


# ------------------------------------------------------------------ 渲染
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>GeoLab · Orebit 01-Emas 脱机三维浏览</title>
<style>
  html,body{margin:0;height:100%;overflow:hidden;background:#0d1117;
    color:#e6edf3;font:13px/1.5 "Segoe UI","Microsoft YaHei",sans-serif}
  #cv{display:block;width:100vw;height:100vh}
  #panel{position:fixed;top:12px;left:12px;width:290px;max-height:calc(100vh - 24px);
    overflow:auto;background:rgba(22,27,34,.93);border:1px solid #30363d;
    border-radius:8px;padding:12px 14px;backdrop-filter:blur(6px)}
  h1{font-size:14px;margin:0 0 2px}
  .sub{color:#8b949e;font-size:11px;margin-bottom:10px;word-break:break-all}
  .lay{display:flex;align-items:center;gap:7px;padding:3px 0;cursor:pointer}
  .lay input{accent-color:#2f81f7}
  .chip{width:11px;height:11px;border-radius:3px;flex:0 0 auto}
  .sec{margin:12px 0 4px;color:#8b949e;font-size:11px;
    letter-spacing:.06em;text-transform:uppercase}
  table{width:100%;border-collapse:collapse;font-size:12px}
  td{padding:1px 0;color:#c9d1d9}
  td:first-child{color:#8b949e;width:42%}
  #bar{height:11px;border-radius:3px;margin:5px 0 3px;
    background:linear-gradient(90deg,#2e68b0,#28bede,#fabe3c,#e8523c)}
  .rl{display:flex;justify-content:space-between;font-size:11px;color:#8b949e}
  button{width:100%;margin-top:10px;padding:5px;border-radius:5px;cursor:pointer;
    background:#21262d;color:#e6edf3;border:1px solid #30363d}
  button:hover{background:#30363d}
  #hint{position:fixed;left:12px;bottom:10px;color:#6e7681;font-size:11px}
  #err{position:fixed;inset:0;display:none;place-items:center;text-align:center;
    padding:40px;color:#ff7b72}
</style>
</head>
<body>
<canvas id="cv"></canvas>
<div id="panel">
  <h1>Orebit 01-Emas · 浅成低硫化金银脉</h1>
  <div class="sub">run __RUN_ID__<br/>合成数据 · 脱机单文件 · 无需服务</div>
  <div class="sec">图层</div>
  <div id="layers"></div>
  <div class="sec">Au 品位色标 (g/t)</div>
  <div id="auwrap">
    <div id="bar"></div>
    <div class="rl"><span id="aulo"></span><span id="auhi"></span></div>
  </div>
  <div class="sec">模型信息</div>
  <table id="meta"></table>
  <button id="reset">重置视角 (R)</button>
</div>
<div id="hint">左键旋转 · 滚轮缩放 · 右键/Shift+左键平移</div>
<div id="err"></div>
<script>__THREE__</script>
<script>
const DATA = __DATA__;
const cv = document.getElementById('cv');
if (!window.THREE) {
  document.getElementById('err').style.display = 'grid';
  document.getElementById('err').textContent = 'three.js 未加载，文件可能不完整。';
}
const renderer = new THREE.WebGLRenderer({canvas: cv, antialias: true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0d1117);
const camera = new THREE.PerspectiveCamera(45, 1, 0.5, 5e6);
camera.up.set(0, 0, 1);

const M = DATA.meta;
const mid = new THREE.Vector3(0, 0, 0);
const size = Math.max(...M.extent);
const target = new THREE.Vector3(0, 0, 0);
let radius = size * 1.45, theta = -0.72, phi = 1.14;

scene.add(new THREE.AmbientLight(0xffffff, 0.92));
const d1 = new THREE.DirectionalLight(0xffffff, 0.62); d1.position.set(1, -1.4, 1.6);
const d2 = new THREE.DirectionalLight(0xffffff, 0.28); d2.position.set(-1.2, 0.9, -0.6);
scene.add(d1, d2, new THREE.HemisphereLight(0xbfd4ff, 0x2b2118, 0.22));

function makeLayer(L) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(L.pos, 3));
  if (L.line) {
    const m = new THREE.LineBasicMaterial({
      color: new THREE.Color(L.color), transparent: true, opacity: L.alpha ?? 1});
    return new THREE.LineSegments(g, m);
  }
  g.setAttribute('color', new THREE.Float32BufferAttribute(L.col, 3));
  // 体素面片来自 VTK extract_surface + triangulate，绕向不保证一致；
  // 用 Phong + 自动法线会把一半立方体渲染成黑块。这里改为非光照材质，
  // 颜色即数据，另加几何描边保留三维轮廓。
  const a = L.alpha ?? 1;
  const m = new THREE.MeshBasicMaterial({
    vertexColors: true, transparent: a < 1, opacity: a,
    side: THREE.DoubleSide, depthWrite: a > 0.6});
  const mesh = new THREE.Mesh(g, m);
  try {
    const eg = new THREE.EdgesGeometry(g, 24);
    mesh.add(new THREE.LineSegments(eg, new THREE.LineBasicMaterial({
      color: 0x0b0d10, transparent: true, opacity: 0.5})));
  } catch (e) { /* 描边失败不影响主体 */ }
  return mesh;
}

const layersEl = document.getElementById('layers');
const objs = {};
DATA.layers.forEach(L => {
  const o = makeLayer(L); o.visible = L.on; scene.add(o); objs[L.id] = o;
  const row = document.createElement('label');
  row.className = 'lay';
  row.innerHTML = '<input type="checkbox" ' + (L.on ? 'checked' : '') +
    '/><span class="chip" style="background:' + L.color + '"></span><span>' +
    L.label + '</span>';
  row.querySelector('input').onchange = e => { o.visible = e.target.checked; };
  layersEl.appendChild(row);
});

// 包围盒线框，给一点空间参照
const box = new THREE.Box3(
  new THREE.Vector3(-M.extent[0] / 2, -M.extent[1] / 2, -M.extent[2] / 2),
  new THREE.Vector3(M.extent[0] / 2, M.extent[1] / 2, M.extent[2] / 2));
scene.add(new THREE.Box3Helper(box, 0x2a3441));

const metaEl = document.getElementById('meta');
[
  ['网格单元', M.n_cells.toLocaleString()],
  ['单元尺寸 (m)', M.spacing || '—'],
  ['网格尺寸', M.dims.join(' × ')],
  ['范围 (m)', M.extent.join(' × ')],
  ['Au 估值', M.au_range ? M.au_range[0] + ' – ' + M.au_range[1] + ' g/t' : '—'],
  ['Ag 估值', M.ag_range ? M.ag_range[0] + ' – ' + M.ag_range[1] + ' g/t' : '—'],
  ['钻孔', M.n_holes + ' 孔'],
  ['坐标系', M.units],
].forEach(([k, v]) => {
  const tr = document.createElement('tr');
  tr.innerHTML = '<td>' + k + '</td><td>' + v + '</td>';
  metaEl.appendChild(tr);
});
if (M.au_range) {
  document.getElementById('aulo').textContent = '≥ ' + (M.au_cut ?? M.au_range[0]);
  document.getElementById('auhi').textContent = M.au_range[1];
} else {
  document.getElementById('auwrap').style.display = 'none';
}

function place() {
  const sp = Math.sin(phi), cp = Math.cos(phi);
  camera.position.set(
    target.x + radius * sp * Math.cos(theta),
    target.y + radius * sp * Math.sin(theta),
    target.z + radius * cp);
  camera.lookAt(target);
}
function resize() {
  const w = innerWidth, h = innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize); resize(); place();

let drag = null;
cv.addEventListener('contextmenu', e => e.preventDefault());
cv.addEventListener('mousedown', e => {
  drag = {x: e.clientX, y: e.clientY,
          pan: e.button === 2 || e.shiftKey};
});
addEventListener('mouseup', () => drag = null);
addEventListener('mousemove', e => {
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  drag.x = e.clientX; drag.y = e.clientY;
  if (drag.pan) {
    const s = radius * 0.0016;
    const right = new THREE.Vector3().subVectors(camera.position, target)
      .cross(camera.up).normalize();
    const up = new THREE.Vector3().crossVectors(right, 
      new THREE.Vector3().subVectors(camera.position, target)).normalize();
    target.addScaledVector(right, -dx * s).addScaledVector(up, dy * s);
  } else {
    theta -= dx * 0.006;
    phi = Math.min(Math.PI - 0.05, Math.max(0.05, phi - dy * 0.006));
  }
  place();
});
cv.addEventListener('wheel', e => {
  e.preventDefault();
  radius = Math.min(1e6, Math.max(size * 0.05, radius * Math.exp(e.deltaY * 0.0012)));
  place();
}, {passive: false});
function reset() { radius = size * 1.45; theta = -0.72; phi = 1.14;
  target.set(0, 0, 0); place(); }
document.getElementById('reset').onclick = reset;
addEventListener('keydown', e => { if (e.key === 'r' || e.key === 'R') reset(); });

(function loop() {
  requestAnimationFrame(loop);
  renderer.render(scene, camera);
})();
</script>
</body>
</html>
"""


def render_html(meta: dict, layers: list[dict]) -> str:
    if not VENDOR_JS.exists():
        raise SystemExit(
            f"缺少 three.js：{VENDOR_JS}\n"
            "脱机查看需要本地副本（只下一次，之后可断网）：\n"
            "  New-Item -ItemType Directory -Force outputs\\offline\\vendor\n"
            "  Invoke-WebRequest https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js "
            "-OutFile outputs\\offline\\vendor\\three.min.js")
    three = VENDOR_JS.read_text(encoding="utf-8", errors="ignore")
    if "</script" in three.lower():
        three = three.replace("</script", "<\\/script")
    payload = json.dumps({"meta": meta, "layers": layers},
                         ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")
    return (HTML_TEMPLATE
            .replace("__THREE__", three)
            .replace("__DATA__", payload)
            .replace("__RUN_ID__", meta["run_id"]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--out", default=str(ROOT / "outputs" / "offline" / "orebit01"))
    a = ap.parse_args()
    out = build(a.run_id, Path(a.out))
    print(f"[ok] {out}")
    print(f"[size] {out.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
