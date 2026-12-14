"""GeoLab — 块体模型数据导出（Phase 3G-1）。

- Parquet：blocks.parquet、block_domain_fractions.parquet、
  block_model_metadata.parquet；
- VTK：block_model.vtu（PyVista UnstructuredGrid，含单元数据字段）；
- 全部输出按 run_id 独立目录，禁止覆盖历史成果。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Optional, Sequence

import numpy as np
import pandas as pd

from .schemas import (BlockDomainEstimate, BlockDomainFraction,
                      BlockEstimate, BlockModelMetadata, BlockRecord)


def blocks_to_frame(blocks: Sequence[BlockRecord]) -> pd.DataFrame:
    return pd.DataFrame([b.to_dict() for b in blocks])


def fractions_to_frame(fracs: Sequence[BlockDomainFraction]) -> pd.DataFrame:
    return pd.DataFrame([f.to_dict() for f in fracs])


def metadata_to_frame(meta: BlockModelMetadata) -> pd.DataFrame:
    """元数据单行 DataFrame（Parquet 存储）。"""
    d = {
        "block_model_id": meta.block_model_id,
        "run_id": meta.run_id,
        "phase": meta.phase,
        "domain_version": meta.domain_version,
        "gempy_version": meta.gempy_version,
        "n_parent_blocks": meta.n_parent_blocks,
        "n_sub_blocks": meta.n_sub_blocks,
        "n_blocks_total": meta.n_blocks_total,
        "volume_algorithm": meta.volume_algorithm,
        "fraction_sampling_resolution": meta.fraction_sampling_resolution,
        "elapsed_sec": meta.elapsed_sec,
        "config_json": json.dumps(meta.config, ensure_ascii=False),
        "input_sha256_json": json.dumps(meta.input_sha256, ensure_ascii=False),
        "software_versions_json": json.dumps(meta.software_versions,
                                             ensure_ascii=False),
        "output_files_json": json.dumps(meta.output_files, ensure_ascii=False),
        "notes_json": json.dumps(meta.notes, ensure_ascii=False),
        "extra_json": json.dumps(meta.extra, ensure_ascii=False, default=str),
    }
    return pd.DataFrame([d])


def save_parquet(blocks: Sequence[BlockRecord],
                 fracs: Sequence[BlockDomainFraction],
                 meta: BlockModelMetadata,
                 out_dir: str | Path) -> dict[str, Path]:
    """输出 blocks / block_domain_fractions / block_model_metadata Parquet。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    p1 = out / "blocks.parquet"
    p2 = out / "block_domain_fractions.parquet"
    p3 = out / "block_model_metadata.parquet"
    blocks_to_frame(blocks).to_parquet(p1, index=False)
    fractions_to_frame(fracs).to_parquet(p2, index=False)
    metadata_to_frame(meta).to_parquet(p3, index=False)
    return {"blocks": p1, "fractions": p2, "metadata": p3}


def blocks_to_vtu(blocks: Sequence[BlockRecord], path: str | Path,
                  extra_cell_arrays: Optional[dict[str, np.ndarray]] = None
                  ) -> Path:
    """块体 → PyVista UnstructuredGrid VTU（六面体单元 + 单元数据）。

    单元数据字段：block_id、level、i、j、k、volume、is_leaf、is_active、
    center_domain_id、dominant_domain_id、domain_status、geometry_status、
    centroid；extra_cell_arrays 可附加估值字段（与块顺序对齐的数组）。
    禁止在渲染中修改原始块体坐标。
    """
    import pyvista as pv
    n = len(blocks)
    if extra_cell_arrays:
        for k, v in extra_cell_arrays.items():
            if len(v) != n:
                raise ValueError(f"单元数组 {k} 长度 {len(v)} ≠ 块数 {n}")
    pts = np.empty((n * 8, 3))
    cells = []
    ids, levels, ii, jj, kk = [], [], [], [], []
    vols, centers, doms, geos = [], [], [], []
    leaves, actives = [], []
    for bi, b in enumerate(blocks):
        x0, y0, z0 = b.centroid_x - b.size_x / 2, b.centroid_y - b.size_y / 2, \
            b.centroid_z - b.size_z / 2
        x1, y1, z1 = x0 + b.size_x, y0 + b.size_y, z0 + b.size_z
        corners = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                   (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        pts[bi * 8:(bi + 1) * 8] = corners
        cells.append([8] + list(range(bi * 8, bi * 8 + 8)))
        ids.append(b.block_id)
        levels.append(b.level)
        ii.append(b.i); jj.append(b.j); kk.append(b.k)
        vols.append(b.block_volume)
        centers.append((b.centroid_x, b.centroid_y, b.centroid_z))
        doms.append(b.dominant_domain_id)
        geos.append(b.geometry_status)
        leaves.append(b.is_leaf)
        actives.append(b.is_active)
    grid = pv.UnstructuredGrid(np.array(cells, dtype=np.int64).ravel(),
                               np.full(n, pv.CellType.HEXAHEDRON, dtype=np.uint8),
                               pts)
    grid.cell_data["block_id"] = np.array(ids)
    grid.cell_data["level"] = np.array(levels)
    grid.cell_data["i"] = np.array(ii)
    grid.cell_data["j"] = np.array(jj)
    grid.cell_data["k"] = np.array(kk)
    grid.cell_data["volume"] = np.array(vols, dtype=float)
    grid.cell_data["is_leaf"] = np.array(leaves, dtype=bool)
    grid.cell_data["is_active"] = np.array(actives, dtype=bool)
    grid.cell_data["dominant_domain_id"] = np.array(doms)
    grid.cell_data["geometry_status"] = np.array(geos)
    grid.cell_data["centroid"] = np.array(centers, dtype=float)
    for key, arr in (extra_cell_arrays or {}).items():
        grid.cell_data[key] = np.asarray(arr)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    grid.save(str(path))
    return path


def estimates_to_frame(estimates: Sequence[BlockEstimate]) -> pd.DataFrame:
    return pd.DataFrame([e.to_dict() for e in estimates])


def domain_estimates_to_frame(
        recs: Sequence[BlockDomainEstimate]) -> pd.DataFrame:
    return pd.DataFrame([r.to_dict() for r in recs])


def save_block_kriging(estimates: Sequence[BlockEstimate],
                       domain_estimates: Sequence[BlockDomainEstimate],
                       out_dir: str | Path,
                       ) -> dict[str, Path]:
    """输出 block_estimates.parquet 与 block_domain_estimates.parquet。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    p1 = out / "block_estimates.parquet"
    p2 = out / "block_domain_estimates.parquet"
    estimates_to_frame(estimates).to_parquet(p1, index=False)
    domain_estimates_to_frame(domain_estimates).to_parquet(p2, index=False)
    return {"block_estimates": p1, "block_domain_estimates": p2}
