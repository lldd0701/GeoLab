"""Frontend 2.0: PyVista/VTK 网格 → glTF 2.0 Binary (GLB) 导出。

设计约束：
- 仅做几何格式转换与渲染坐标平移（origin 偏移只写入 GLB 顶点和 extras，
  不修改任何原始 VTK 数据集或磁盘文件）；
- 业务属性不塞进 GLB（按需求通过 JSON API / 二进制块体接口单独下发）；
- 零新增第三方依赖（标准库 struct/json + numpy）。
"""

from __future__ import annotations

import json
import struct
from typing import Any

import numpy as np


def _vertex_normals(points: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """面积加权顶点法线（faces 形状 (m,3)）。"""
    normals = np.zeros_like(points, dtype=np.float64)
    if len(faces) == 0:
        return normals
    tri = points[faces]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    for i in range(3):
        np.add.at(normals, faces[:, i], fn)
    norm = np.linalg.norm(normals, axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    return (normals / norm).astype(np.float32)


def hex_to_rgb01(color: str) -> tuple[float, float, float]:
    c = (color or "#d4a643").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore
    except ValueError:
        return (0.83, 0.65, 0.26)


def mesh_to_glb(mesh: Any, *, origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
                color: str = "#d4a643", opacity: float = 1.0,
                name: str = "surface", metallic: float = 0.05,
                roughness: float = 0.85) -> bytes:
    """把 PyVista mesh 导出为 GLB 字节串（坐标减去 origin 仅用于渲染）。"""
    m = mesh.triangulate()
    points = np.asarray(m.points, dtype=np.float64) - np.asarray(origin, dtype=np.float64)
    if m.n_cells == 0 or m.n_points == 0:
        raise ValueError("网格为空，无法导出 GLB")

    # PyVista 面数组格式: [3, a, b, c, 3, d, e, f, ...]
    raw_faces = np.asarray(m.faces, dtype=np.int64)
    if raw_faces.size % 4 != 0 or np.any(raw_faces[0::4] != 3):
        # 非三角面兜底：fan 展开
        polys = []
        i = 0
        while i < len(raw_faces):
            k = int(raw_faces[i])
            idx = raw_faces[i + 1:i + 1 + k]
            for j in range(1, k - 1):
                polys.append((idx[0], idx[j], idx[j + 1]))
            i += k + 1
        faces = np.asarray(polys, dtype=np.uint32)
    else:
        faces = raw_faces.reshape(-1, 4)[:, 1:].astype(np.uint32)

    pos_f32 = np.ascontiguousarray(points, dtype=np.float32)
    nrm_f32 = np.ascontiguousarray(_vertex_normals(points, faces.astype(np.int64)))
    idx_u32 = np.ascontiguousarray(faces.reshape(-1), dtype=np.uint32)

    blob = b"".join([pos_f32.tobytes(), nrm_f32.tobytes(), idx_u32.tobytes()])
    pos_off = 0
    nrm_off = len(pos_f32.tobytes())
    idx_off = nrm_off + len(nrm_f32.tobytes())

    r, g, b = hex_to_rgb01(color)
    alpha = float(max(0.05, min(1.0, opacity)))
    world_bounds = [float(x) for x in m.bounds]
    gltf: dict[str, Any] = {
        "asset": {
            "version": "2.0",
            "generator": "GeoLab Frontend 2.0 (PyVista → GLB)",
            "extras": {"render_origin": list(origin), "crs_offset_applied": True},
        },
        "scene": 0,
        "scenes": [{"nodes": [0], "name": name}],
        "nodes": [{"mesh": 0, "name": name}],
        "materials": [{
            "name": f"{name}_mat",
            "pbrMetallicRoughness": {
                "baseColorFactor": [r, g, b, alpha],
                "metallicFactor": metallic,
                "roughnessFactor": roughness,
            },
            "doubleSided": True,
            **({"alphaMode": "BLEND"} if alpha < 0.999 else {}),
        }],
        "meshes": [{
            "name": name,
            "primitives": [{
                "attributes": {"POSITION": 0, "NORMAL": 1},
                "indices": 2,
                "material": 0,
                "mode": 4,
            }],
        }],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": int(len(pos_f32)),
             "type": "VEC3", "min": pos_f32.min(axis=0).tolist(),
             "max": pos_f32.max(axis=0).tolist()},
            {"bufferView": 1, "componentType": 5126, "count": int(len(nrm_f32)),
             "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": int(len(idx_u32)),
             "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_off, "byteLength": pos_f32.nbytes, "target": 34962},
            {"buffer": 0, "byteOffset": nrm_off, "byteLength": nrm_f32.nbytes, "target": 34962},
            {"buffer": 0, "byteOffset": idx_off, "byteLength": idx_u32.nbytes, "target": 34963},
        ],
        "buffers": [{"byteLength": len(blob)}],
    }
    js_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js_bytes += b" " * ((4 - len(js_bytes) % 4) % 4)
    bin_bytes = blob + b"\x00" * ((4 - len(blob) % 4) % 4)
    total = 12 + 8 + len(js_bytes) + 8 + len(bin_bytes)
    return b"".join([
        struct.pack("<4sII", b"glTF", 2, total),
        struct.pack("<I4s", len(js_bytes), b"JSON"), js_bytes,
        struct.pack("<I4s", len(bin_bytes), b"BIN\x00"), bin_bytes,
    ])
