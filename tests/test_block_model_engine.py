"""GeoLab — 块体模型引擎测试（Phase 3G-1）：网格、子块、导出。

全部测试数据为人工构造的合成几何，不作为实际矿床结果。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pandas as pd
import pytest

from block_model_engine import (
    BlockGridEngine,
    BlockModelConfig,
    SubBlockingEngine,
    build_rotation_matrix,
    global_to_local,
    local_to_global,
    subdivide_block,
    validate_subblocks,
    blocks_to_vtu,
    save_parquet,
    BlockModelMetadata,
)


def _cfg(**kw) -> BlockModelConfig:
    base = dict(model_name="TEST-MODEL", origin_x=0.0, origin_y=0.0,
                origin_z=0.0, extent_x=100.0, extent_y=100.0, extent_z=50.0,
                parent_block_size_x=10.0, parent_block_size_y=10.0,
                parent_block_size_z=10.0)
    base.update(kw)
    return BlockModelConfig(**base)


# ---------------------------------------------------------------- 网格索引与边界
def test_grid_counts_ceil():
    eng = BlockGridEngine(_cfg(extent_x=105.0, extent_y=105.0, extent_z=55.0))
    assert (eng.nx, eng.ny, eng.nz) == (11, 11, 6)


def test_block_id_stable():
    eng = BlockGridEngine(_cfg())
    a = eng.block_id(3, 4, 5)
    b = eng.block_id(3, 4, 5)
    assert a == b == "TEST-MODEL-P00003-00004-00005"


def test_block_id_unique_over_grid():
    eng = BlockGridEngine(_cfg(extent_x=30.0, extent_y=20.0, extent_z=10.0))
    ids = [eng.block_id(i, j, k)
           for i in range(eng.nx) for j in range(eng.ny) for k in range(eng.nz)]
    assert len(set(ids)) == len(ids)


def test_truncated_boundary_block_size():
    eng = BlockGridEngine(_cfg(extent_x=105.0))
    assert eng.block_size(10, 0, 0)[0] == pytest.approx(5.0)
    assert eng.geometry_status(10, 0, 0) == "TRUNCATED"
    assert eng.geometry_status(0, 0, 0) == "FULL"


def test_no_blocks_outside_extent():
    eng = BlockGridEngine(_cfg(extent_x=105.0, extent_y=103.0, extent_z=55.0))
    blocks = eng.generate_blocks("M1", "R1", "v1")
    for b in blocks:
        assert b.local_x + b.size_x <= 105.0 + 1e-9
        assert b.local_y + b.size_y <= 103.0 + 1e-9
        assert b.local_z + b.size_z <= 55.0 + 1e-9


def test_centroid_unique():
    eng = BlockGridEngine(_cfg())
    blocks = eng.generate_blocks("M1", "R1", "v1")
    cents = {(b.centroid_x, b.centroid_y, b.centroid_z) for b in blocks}
    assert len(cents) == len(blocks)


def test_volume_is_geometric():
    eng = BlockGridEngine(_cfg())
    blocks = eng.generate_blocks("M1", "R1", "v1")
    for b in blocks:
        assert b.block_volume == pytest.approx(b.size_x * b.size_y * b.size_z)


def test_query_bbox_and_id():
    # az=90：局部轴对齐世界轴（主轴指向东）
    eng = BlockGridEngine(_cfg(rotation_azimuth=90.0))
    blocks = eng.generate_blocks("M1", "R1", "v1")
    sel = eng.query_bbox(blocks, 0, 25, 0, 25, 0, 25)
    assert len(sel) > 0
    assert all(0 <= b.centroid_x <= 25 for b in sel)
    q = eng.query_block(blocks, "TEST-MODEL-P00001-00001-00001")
    assert q is not None and (q.i, q.j, q.k) == (1, 1, 1)


def test_max_blocks_limit():
    cfg = _cfg(max_blocks=50)
    with pytest.raises(ValueError):
        BlockGridEngine(cfg)


def test_generate_memory_estimate():
    cfg = _cfg(extent_x=1000, extent_y=1000, extent_z=500,
               parent_block_size_x=50, parent_block_size_y=50,
               parent_block_size_z=50)
    assert cfg.parent_block_count() == 20 * 20 * 10
    assert cfg.estimate_memory_bytes() > 0


# ---------------------------------------------------------------- 坐标变换
def test_rotation_identity():
    # az=90（主轴向东，+X 世界）：旋转矩阵为恒等
    R = build_rotation_matrix(90, 0, 0)
    assert np.allclose(R, np.eye(3))
    # az=0（主轴向北，+Y 世界）：局部 +X' → 世界 +Y
    R0 = build_rotation_matrix(0, 0, 0)
    q = np.array([[1.0, 0.0, 0.0]])
    p0 = local_to_global(q, np.zeros(3), R0)
    assert np.allclose(p0[0], [0, 1, 0], atol=1e-12)


def test_rotation_azimuth_maps_north():
    # az=90 → 局部 +X'（i 方向）指向世界 +X（东）
    R = build_rotation_matrix(90, 0, 0)
    q = np.array([[1.0, 0.0, 0.0]])
    p = local_to_global(q, np.zeros(3), R)
    assert np.allclose(p[0], [1, 0, 0], atol=1e-12)
    R0 = build_rotation_matrix(0, 0, 0)
    p0 = local_to_global(q, np.zeros(3), R0)
    assert np.allclose(p0[0], [0, 1, 0], atol=1e-12)


def test_rotation_matrix_orthonormal():
    for az, dip, roll in ((30, 15, 5), (115, -20, 40), (250, 60, -10)):
        R = build_rotation_matrix(az, dip, roll)
        assert np.allclose(R @ R.T, np.eye(3), atol=1e-12)
        assert abs(np.linalg.det(R) - 1) < 1e-12


def test_roundtrip_global_local_global():
    R = build_rotation_matrix(35, 20, 10)
    origin = np.array([100.0, 200.0, -300.0])
    pts = np.array([[0, 0, 0], [123.4, -56.7, 89.0], [100, 200, -300]])
    q = global_to_local(pts, origin, R)
    back = local_to_global(q, origin, R)
    assert np.allclose(back, pts, atol=1e-9)


def test_rotated_grid_centroids_world():
    cfg = _cfg(rotation_azimuth=90.0, extent_x=20, extent_y=10, extent_z=10,
               parent_block_size_x=10, parent_block_size_y=10,
               parent_block_size_z=10)
    eng = BlockGridEngine(cfg)
    b = eng.generate_blocks("M1", "R1", "v1")
    ids = {x.block_id: x for x in b}
    c00 = ids["TEST-MODEL-P00000-00000-00000"]
    c10 = ids["TEST-MODEL-P00001-00000-00000"]
    # az=90：i 方向指向 +X 世界
    assert c10.centroid_x > c00.centroid_x
    assert abs(c10.centroid_y - c00.centroid_y) < 1e-9


# ---------------------------------------------------------------- 子块
def test_subdivide_volume_conservation():
    eng = BlockGridEngine(_cfg())
    parents = eng.generate_blocks("M1", "R1", "v1")
    subs = subdivide_block(parents[0], 2, 2, 2, level=1, run_id="R1")
    assert len(subs) == 8
    assert sum(s.block_volume for s in subs) == pytest.approx(
        parents[0].block_volume)


def test_subdivide_unique_ids_and_parent_trace():
    eng = BlockGridEngine(_cfg())
    p = eng.generate_blocks("M1", "R1", "v1")[0]
    subs = subdivide_block(p, 2, 3, 2, level=1, run_id="R1")
    assert len({s.block_id for s in subs}) == len(subs)
    assert all(s.parent_block_id == p.block_id for s in subs)
    assert all(s.level == 1 for s in subs)


def test_validate_subblocks_no_overlap():
    eng = BlockGridEngine(_cfg())
    parents = eng.generate_blocks("M1", "R1", "v1")
    subs = []
    for p in parents[:3]:
        subs.extend(subdivide_block(p, 2, 2, 2, level=1, run_id="R1"))
    rep = validate_subblocks(parents, subs)
    assert rep.is_valid
    assert rep.n_parents_with_subs == 3


def test_validate_detects_overlap():
    eng = BlockGridEngine(_cfg())
    parents = eng.generate_blocks("M1", "R1", "v1")
    subs = subdivide_block(parents[0], 2, 2, 2, level=1, run_id="R1")
    # 人为制造重叠：把第二个子块平移到第一个位置
    subs[1].local_x = subs[0].local_x
    subs[1].local_y = subs[0].local_y
    subs[1].local_z = subs[0].local_z
    rep = validate_subblocks(parents, subs)
    assert rep.overlap_pairs


def test_validate_detects_outside_parent():
    eng = BlockGridEngine(_cfg())
    parents = eng.generate_blocks("M1", "R1", "v1")
    subs = subdivide_block(parents[0], 2, 2, 2, level=1, run_id="R1")
    subs[0].local_x -= 5.0
    rep = validate_subblocks(parents, subs)
    assert subs[0].block_id in rep.outside_parent


def test_validate_detects_volume_mismatch():
    eng = BlockGridEngine(_cfg())
    parents = eng.generate_blocks("M1", "R1", "v1")
    subs = subdivide_block(parents[0], 2, 2, 2, level=1, run_id="R1")
    subs[0].block_volume *= 2
    rep = validate_subblocks(parents, subs)
    assert rep.volume_mismatch


def test_validate_detects_zero_volume():
    eng = BlockGridEngine(_cfg())
    parents = eng.generate_blocks("M1", "R1", "v1")
    subs = subdivide_block(parents[0], 2, 2, 2, level=1, run_id="R1")
    subs[1].size_z = 0.0
    subs[1].block_volume = 0.0
    rep = validate_subblocks(parents, subs)
    assert subs[1].block_id in rep.zero_or_negative_volume


def test_engine_fixed_ratio_and_guard():
    cfg = _cfg(subblocking_mode="fixed_ratio",
               min_subblock_size=2.0)
    eng = BlockGridEngine(cfg)
    parents = eng.generate_blocks("M1", "R1", "v1")
    se = SubBlockingEngine(cfg)
    subs = se.fixed_ratio(parents, "R1")
    assert len(subs) == len(parents) * 8
    rep = validate_subblocks(parents, subs)
    assert rep.is_valid
    with pytest.raises(ValueError):
        se.max_level_guard(3)


# ---------------------------------------------------------------- 导出
def test_export_parquet_roundtrip(tmp_path):
    eng = BlockGridEngine(_cfg())
    blocks = eng.generate_blocks("M1", "R1", "v1")
    meta = BlockModelMetadata(block_model_id="M1", run_id="R1",
                              config=eng.config.to_dict())
    paths = save_parquet(blocks, [], meta, tmp_path)
    df = pd.read_parquet(paths["blocks"])
    assert len(df) == len(blocks)
    assert set(df.columns) >= {
        "block_id", "parent_block_id", "block_model_id", "level", "i", "j",
        "k", "local_x", "local_y", "local_z", "centroid_x", "centroid_y",
        "centroid_z", "size_x", "size_y", "size_z", "block_volume",
        "center_domain_id", "dominant_domain_id", "domain_status",
        "geometry_status", "run_id", "model_version"}
    mdf = pd.read_parquet(paths["metadata"])
    assert mdf.iloc[0]["block_model_id"] == "M1"


def test_export_vtu_and_reload(tmp_path):
    eng = BlockGridEngine(_cfg())
    blocks = eng.generate_blocks("M1", "R1", "v1")
    p = blocks_to_vtu(blocks, tmp_path / "block_model.vtu")
    assert p.exists() and p.stat().st_size > 0
    import pyvista as pv
    grid = pv.read(str(p))
    assert grid.n_cells == len(blocks)
    assert "block_id" in grid.cell_data
    assert "volume" in grid.cell_data
    vols = grid.cell_data["volume"]
    assert sum(vols) == pytest.approx(100 * 100 * 50)


def test_crs_and_unit_recorded():
    cfg = _cfg(coordinate_crs="EPSG:32650", unit="m")
    assert cfg.coordinate_crs == "EPSG:32650"
    eng = BlockGridEngine(cfg)
    assert eng.config.unit == "m"
    assert eng.grid_summary()["origin_world"] == [0.0, 0.0, 0.0]
