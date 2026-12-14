"""GeoLab — 域编码与体积占比测试（Phase 3G-1）。

全部测试数据为人工构造的合成几何与合成地质实体，不作为实际矿床结果。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np
import pytest

from block_model_engine import (
    BlockGridEngine,
    BlockModelConfig,
    GeoClassificationGrid,
    GemPyAdapter,
    VolumeFractionEngine,
    boundary_refine_one_level,
    check_closed_mesh,
    classify_by_closed_meshes,
    classify_by_regular_grid,
    deterministic_sample_points,
    validate_subblocks,
    DOMAIN_CONFLICT,
    DOMAIN_MIXED,
    DOMAIN_SINGLE,
    DOMAIN_UNASSIGNED,
)


# ---------------------------------------------------------------- 合成规则分类网格
def _synth_grid(origin=(0.0, 0.0, 0.0), spacing=(10.0, 10.0, 10.0),
                nx=10, ny=10, nz=10, split_x=5.0):
    """x < split_x 为类别 1，其余为类别 2（单元 i 中心判定）。"""
    arr = np.zeros((nx, ny, nz), dtype=int)
    for i in range(nx):
        cx = origin[0] + i * spacing[0]
        arr[i, :, :] = 1 if cx < split_x else 2
    return GeoClassificationGrid(
        class_array=arr, origin=origin, spacing=spacing,
        class_encoding={"unit-A": 1, "unit-B": 2},
        source="synthetic-test", input_sha256="abc")


def _synth_closed_box(center=(50.0, 50.0, 25.0), half=(20.0, 20.0, 20.0),
                      name="box"):
    import pyvista as pv
    box = pv.Box(bounds=(center[0] - half[0], center[0] + half[0],
                         center[1] - half[1], center[1] + half[1],
                         center[2] - half[2], center[2] + half[2]))
    return box.triangulate()


def _classify_simple(points):
    """双实体封闭盒分类函数（按 x 分半）。"""
    labels = np.array(["A" if p[0] < 50 else "B" for p in points],
                      dtype=object)
    return labels, np.ones(len(points), dtype=int)


# ---------------------------------------------------------------- 规则网格编码
def test_regular_grid_classification():
    grid = _synth_grid()
    pts = np.array([[5.0, 50.0, 50.0], [95.0, 50.0, 50.0]])
    codes = classify_by_regular_grid(grid, pts)
    assert list(codes) == [1, 2]


def test_regular_grid_index_out_of_bounds_clamped():
    grid = _synth_grid()
    idx = classify_by_regular_grid(
        grid, np.array([[-100.0, 0.0, 0.0], [1000.0, 0.0, 0.0]]))
    assert idx[0] == grid.class_array[0, 0, 0]
    assert idx[1] == grid.class_array[-1, 0, 0]


def test_centroid_only_marked():
    from block_model_engine.domain_coding import classify_centroid_only
    grid = _synth_grid()
    pts = np.array([[5.0, 5.0, 5.0]])
    out = classify_centroid_only(
        [type("B", (), {"block_id": "b1", "centroid_x": 5.0,
                        "centroid_y": 5.0, "centroid_z": 5.0})()],
        lambda p: classify_by_regular_grid(grid, p))
    assert out[0]["method"] == "CENTROID_ONLY"
    assert out[0]["domain_id"] == "1"


# ---------------------------------------------------------------- 封闭网格检查
def test_closed_box_passes_check():
    box = _synth_closed_box()
    rep = check_closed_mesh(box, name="box",
                            expected_extent=(30, 70, 30, 70, 5, 45))
    assert rep.is_closed
    assert rep.is_valid
    assert rep.n_boundary_edges == 0


def test_open_mesh_fails_check():
    import pyvista as pv
    # 单个三角形面（开放）
    tri = pv.PolyData(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float),
                      np.array([3, 0, 1, 2]))
    rep = check_closed_mesh(tri, name="open")
    assert not rep.is_closed
    assert not rep.is_valid
    assert rep.n_boundary_edges == 3


def test_duplicate_face_detected():
    import pyvista as pv
    pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    faces = np.array([3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 1, 3, 3, 0, 2, 3, 3, 1, 2, 3])
    tet = pv.PolyData(pts, faces)
    rep = check_closed_mesh(tet, name="dup")
    assert rep.n_duplicate_faces == 1


def test_extent_mismatch_detected():
    rep = check_closed_mesh(_synth_closed_box(), name="box",
                            expected_extent=(5000, 5100, 5000, 5100, -500, 0),
                            extent_tol=1.0)
    assert rep.errors and not rep.is_valid


# ---------------------------------------------------------------- 封闭网格编码
def test_closed_mesh_classification():
    pts = np.array([[50.0, 50.0, 25.0],   # 盒内
                    [5.0, 5.0, 5.0]])     # 盒外
    box = _synth_closed_box()
    labels, hits = classify_by_closed_meshes({"box": box}, pts)
    assert labels[0] == "box"
    assert labels[1] is None
    assert hits[0] == 1 and hits[1] == 0


def test_overlap_marks_conflict_hits():
    b1 = _synth_closed_box(name="a")
    b2 = _synth_closed_box(name="b")
    pts = np.array([[50.0, 50.0, 25.0]])
    labels, hits = classify_by_closed_meshes({"a": b1, "b": b2}, pts)
    assert hits[0] == 2


# ---------------------------------------------------------------- 体积占比
def test_sample_points_layout():
    pts = deterministic_sample_points(np.zeros(3), np.array([10.0, 10.0, 10.0]), 2)
    assert len(pts) == 8
    assert set(pts[:, 0]) == {2.5, 7.5}
    assert set(pts[:, 1]) == {2.5, 7.5}
    assert set(pts[:, 2]) == {2.5, 7.5}


def _block(x0, y0, z0, sx, sy, sz):
    return type("B", (), {
        "block_id": f"B-{x0}-{y0}-{z0}",
        "local_x": x0, "local_y": y0, "local_z": z0,
        "size_x": sx, "size_y": sy, "size_z": sz,
        "centroid_x": x0 + sx / 2, "centroid_y": y0 + sy / 2,
        "centroid_z": z0 + sz / 2, "block_volume": sx * sy * sz})()


def test_fraction_single_domain():
    eng = VolumeFractionEngine(_classify_simple)
    b = _block(0, 0, 0, 40, 10, 10)   # 全在 x<50
    r = eng.compute_block(b, resolution=4)
    assert r.domain_status == DOMAIN_SINGLE
    assert r.fractions["A"] == pytest.approx(1.0)
    assert r.dominant_domain_id == "A"


def test_fraction_mixed_and_conservation():
    eng = VolumeFractionEngine(_classify_simple)
    b = _block(40, 0, 0, 20, 10, 10)  # x 40-60 跨 50
    r = eng.compute_block(b, resolution=8)
    assert r.domain_status == DOMAIN_MIXED
    assert r.fractions["A"] == pytest.approx(0.5)
    assert r.fractions["B"] == pytest.approx(0.5)
    assert sum(r.fractions.values()) == pytest.approx(1.0)


def test_fraction_unassigned_recorded():
    def cf(points):
        labels = np.array([None if p[0] > 80 else "A" for p in points],
                          dtype=object)
        return labels, np.ones(len(points), dtype=int)
    eng = VolumeFractionEngine(cf)
    b = _block(60, 0, 0, 40, 10, 10)
    r = eng.compute_block(b, resolution=4)
    assert DOMAIN_UNASSIGNED in r.fractions
    assert r.fractions[DOMAIN_UNASSIGNED] == pytest.approx(0.5)
    assert r.domain_status == DOMAIN_MIXED


def test_fraction_conflict_not_double_counted():
    def cf(points):
        # 全部点同时命中两个实体 → 冲突，不重复计入 A/B
        return np.full(len(points), "A", dtype=object), np.full(len(points), 2)
    eng = VolumeFractionEngine(cf)
    b = _block(0, 0, 0, 10, 10, 10)
    r = eng.compute_block(b, resolution=2)
    assert r.n_conflict_points == 8
    assert r.fractions[DOMAIN_CONFLICT] == pytest.approx(1.0)
    assert "A" not in r.fractions
    assert r.domain_status == DOMAIN_CONFLICT


def test_fraction_sum_within_tolerance():
    def cf(points):
        labels = np.array(["A" if i % 3 else None for i in range(len(points))],
                          dtype=object)
        return labels, np.ones(len(points), dtype=int)
    eng = VolumeFractionEngine(cf)
    b = _block(0, 0, 0, 10, 10, 10)
    r = eng.compute_block(b, resolution=8)
    assert sum(r.fractions.values()) <= 1.0 + 1e-9


def test_convergence_across_resolutions():
    eng = VolumeFractionEngine(_classify_simple)
    b = _block(40, 0, 0, 20, 10, 10)
    rep = eng.convergence_analysis(b)
    assert set(rep["by_resolution"]) == {2, 4, 8}
    # 界面恰在采样层中点，三档分辨率都应接近 0.5
    for r in (2, 4, 8):
        assert abs(rep["by_resolution"][r]["fractions"]["A"] - 0.5) < 0.1
    assert rep["max_fraction_delta"]["2->4"] < 0.1


def test_fraction_records_fields():
    eng = VolumeFractionEngine(_classify_simple)
    b = _block(0, 0, 0, 40, 10, 10)
    r = eng.compute_block(b, resolution=4)
    recs = r.to_fraction_records(run_id="R1")
    assert len(recs) == 1
    rec = recs[0]
    assert rec.block_id == b.block_id
    assert rec.estimated_domain_volume == pytest.approx(4000.0)
    assert rec.sampling_method == "deterministic_regular_grid"
    assert rec.sampling_resolution == 4
    assert rec.run_id == "R1"


# ---------------------------------------------------------------- 边界细分
def test_boundary_refine_by_fraction():
    parents = [type("P", (), {
        "block_id": f"P{i}", "parent_block_id": None,
        "block_model_id": "M", "level": 0, "i": i, "j": 0, "k": 0,
        "local_x": i * 10.0, "local_y": 0.0, "local_z": 0.0,
        "centroid_x": i * 10.0 + 5, "centroid_y": 5.0, "centroid_z": 5.0,
        "size_x": 10.0, "size_y": 10.0, "size_z": 10.0,
        "block_volume": 1000.0, "center_domain_id": None,
        "dominant_domain_id": None, "domain_status": "UNASSIGNED",
        "geometry_status": "FULL", "run_id": "R", "model_version": "v"})()
        for i in range(4)]
    fracs = {
        "P0": {"A": 1.0}, "P1": {"A": 0.6, "B": 0.4},
        "P2": {"A": 0.55, "B": 0.45}, "P3": {"B": 1.0},
    }
    subs, refined = boundary_refine_one_level(parents, fracs,
                                              mixed_threshold=0.02)
    assert set(refined) == {"P1", "P2"}
    assert len(subs) == 16
    rep = validate_subblocks(parents, subs)
    assert rep.is_valid


# ---------------------------------------------------------------- GemPy Adapter
def test_gempy_adapter_extract_grid():
    """用真实 GemPy API 构建最小模型验证适配（合成几何，非矿床）。"""
    gempy = pytest.importorskip("gempy")
    import gempy as gp
    geo_model = gp.create_geomodel(
        project_name="adapter-test",
        extent=[0, 100, 0, 100, 0, 100],
        resolution=[10, 10, 10], refinement=1,
        structural_frame=gp.data.StructuralFrame.initialize_default_structure())
    geo_model.update_transform(gp.data.GlobalAnisotropy.NONE)
    gp.add_surface_points(geo_model, x=[20, 50, 80], y=[50, 50, 50],
                          z=[50, 50, 50], elements_names="surface1")
    gp.add_orientations(geo_model, x=[50], y=[50], z=[50],
                        elements_names="surface1",
                        pole_vector=[[1.0, 0.0, 0.0]])
    gp.map_stack_to_surfaces(gempy_model=geo_model,
                             mapping_object={"default_formations": ("surface1",)})
    sol = gp.compute_model(
        gempy_model=geo_model,
        engine_config=gp.data.GemPyEngineConfig(
            backend=gp.data.AvailableBackends.numpy))
    adapter = GemPyAdapter()
    grid, rep = adapter.extract_classification_grid(geo_model, sol)
    assert grid.shape == (10, 10, 10)
    assert grid.origin == (0.0, 0.0, 0.0)
    assert rep.extent == [0.0, 100.0, 0.0, 100.0, 0.0, 100.0]
    assert rep.n_cells == 1000
    assert len(grid.input_sha256) == 64
    assert any("save_model" in w for w in rep.warnings)


def test_gempy_adapter_classify_consistency():
    grid = _synth_grid()
    pts = np.array([[5.0, 5.0, 5.0], [95.0, 5.0, 5.0]])
    adapter = GemPyAdapter()
    codes = adapter.classify(grid, pts)
    assert list(codes) == [1, 2]


# ---------------------------------------------------------------- 集成
def test_grid_coding_domain_status_pipeline():
    """网格编码 → 体积占比 → 状态 → 域占比记录的完整链路。"""
    grid = _synth_grid(split_x=60.0)   # 界面在 x=60，穿过 25m 块
    cfg = BlockModelConfig(model_name="INTEG", extent_x=100, extent_y=100,
                           extent_z=100, parent_block_size_x=25,
                           parent_block_size_y=25, parent_block_size_z=25,
                           rotation_azimuth=90.0)
    eng = BlockGridEngine(cfg)
    blocks = eng.generate_blocks("INTEG-M", "R", "v")
    from block_model_engine.domain_coding import classify_by_regular_grid
    fe = VolumeFractionEngine(
        lambda pts: (np.array([str(int(c)) for c in
                               classify_by_regular_grid(grid, pts)],
                              dtype=object),
                     np.zeros(len(pts), dtype=int)))
    results = fe.compute_blocks(blocks, resolution=4)
    for b in blocks:
        r = results[b.block_id]
        b.dominant_domain_id = r.dominant_domain_id
        b.domain_status = r.domain_status
    statuses = {b.domain_status for b in blocks}
    assert DOMAIN_SINGLE in statuses
    # 跨 x=50 界面的块存在 MIXED
    mixed = [b for b in blocks if b.domain_status == DOMAIN_MIXED]
    assert len(mixed) > 0
    assert all(b.dominant_domain_id in ("1", "2") for b in blocks
               if b.domain_status != DOMAIN_UNASSIGNED)
