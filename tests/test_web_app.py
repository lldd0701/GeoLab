"""Phase 4.1 Web 工作台集成测试。

覆盖：
- Artifact Registry：成果自动登记 / run_id 提取 / 未生成状态
- Project Service：概览汇总 / 惰性读取
- Tool Registry：8 个固定工具接口、参数校验、错误隔离
- 应用状态：DEFAULT_STATE / PNG data URI
- 应用构建冒烟：build_app 全页面构建（不监听端口）、trame 3.13
  事件注册（ctrl.trigger 注册的按钮控制器）

全部测试基于 tmp_path 合成目录，不依赖 E:\\GeoLab 真实数据；
不启动监听端口、不创建 WebGL 画布。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from web_app.artifact_registry import ArtifactRegistry, PHASE_LABELS  # noqa: E402
from web_app.project_service import ProjectService  # noqa: E402
from web_app.state import DEFAULT_STATE, AppState, png_data_uri  # noqa: E402
from web_app.tool_registry import ToolRegistry  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------- 合成目录
def make_geolab_tree(root: Path) -> None:
    """构造覆盖 3C/3G-2/3H 的最小成果目录树（真实 VTK 格式）。"""
    import pyvista as pv

    p3c = root / "outputs" / "models" / "phase3c_demo"
    p3c.mkdir(parents=True)
    (p3c / "phase3c_demo.gempy").write_text("{}", encoding="utf-8")
    pv.ImageData(dimensions=(3, 3, 3)).save(p3c / "lith_block.vti")

    run_g2 = root / "data" / "processed" / "block_models" / \
        "G2-20261214-170320-5a69f8"
    run_g2.mkdir(parents=True)
    img = pv.ImageData(dimensions=(3, 3, 3))
    img["block_id"] = [f"B-{i}" for i in range(img.n_cells)]
    img.cast_to_unstructured_grid().save(run_g2 / "block_model_kriging.vtu")
    blocks = pd.DataFrame({
        "block_id": [f"B-{i}" for i in range(img.n_cells)],
        "is_leaf": [True] * img.n_cells,
        "is_active": [True] * img.n_cells,
        "level": [0] * img.n_cells,
        "block_volume": [1.0e6] * img.n_cells,
    })
    blocks.to_parquet(run_g2 / "blocks.parquet")
    est = pd.DataFrame({
        "block_id": blocks["block_id"],
        "estimation_status": ["OK"] * img.n_cells,
        "estimated_grade": [0.5] * img.n_cells,
    })
    est.to_parquet(run_g2 / "block_estimates.parquet")

    run_h = root / "data" / "processed" / "resource_evaluation" / \
        "H-20261214-174347-5a253f"
    run_h.mkdir(parents=True)
    summary = pd.DataFrame({
        "domain_id": [1, 2],
        "n_blocks": [2, 0],
        "total_volume": [2.0e6, 0.0],
        "total_tonnage": [5.4e6, 0.0],
        "grade": [0.45, None],
        "metal": [24300.0, None],
        "n_null_metal": [0, 0],
    })
    summary.to_parquet(run_h / "domain_resource_summary.parquet")
    (run_h / "classification_evidence.json").write_text(
        '{"status": "PENDING_QP_REVIEW"}', encoding="utf-8")
    rep = root / "outputs" / "reports" / "resource_evaluation" / \
        "H-20261214-174347-5a253f"
    rep.mkdir(parents=True)
    (rep / "cutoff_curves_Mo.png").write_bytes(b"png")


# ------------------------------------------------------- ArtifactRegistry
def test_registry_empty_root_reports_all_unavailable(tmp_path):
    reg = ArtifactRegistry(tmp_path).scan()
    rows = reg.summary_table()
    assert len(rows) == len(PHASE_LABELS)
    assert all(not r["available"] for r in rows)
    assert reg.of_kind("block_tables") == []


def test_registry_detects_phases_and_runs(tmp_path):
    make_geolab_tree(tmp_path)
    reg = ArtifactRegistry(tmp_path).scan()

    kinds_3c = {a.kind for a in reg.of_phase("3C")}
    assert "geological_model" in kinds_3c
    assert "geological_grid" in kinds_3c

    blocks = reg.of_kind("block_model")
    assert len(blocks) == 1
    assert blocks[0].phase == "3G-2"  # kriging vtu → 3G-2
    assert blocks[0].run_id == "G2-20261214-170320-5a69f8"

    assert reg.runs_of("resource_evaluation") == [
        "H-20261214-174347-5a253f"]
    assert reg.of_kind("cutoff_curves")[0].fmt == "png"

    row = {r["phase"]: r for r in reg.summary_table()}
    assert row["3G-2"]["available"] is True
    assert row["3E"]["available"] is False


def test_registry_missing_files_not_added(tmp_path):
    d = tmp_path / "outputs" / "models" / "phase3c_demo"
    d.mkdir(parents=True)
    (d / "phase3c_demo.gempy").write_bytes(b"x")
    reg = ArtifactRegistry(tmp_path).scan()
    kinds = {a.kind for a in reg.of_phase("3C")}
    assert kinds == {"geological_model"}  # lith_block.vti 缺失不入库


# ------------------------------------------------------- ProjectService
def test_service_overview_from_synthetic_tree(tmp_path):
    make_geolab_tree(tmp_path)
    svc = ProjectService(tmp_path)
    assert svc.block_runs() == ["G2-20261214-170320-5a69f8"]
    assert svc.resource_runs() == ["H-20261214-174347-5a253f"]

    overview = svc.project_overview()
    assert overview["n_blocks"] == 8  # 3x3x3 ImageData = 8 cells
    assert overview["n_estimated_blocks"] == 8
    assert overview["total_tonnage_t"] == pytest.approx(5.4e6)
    assert overview["has_geological_model"] is True

    est = svc.block_estimates_frame()
    assert est is not None and len(est) == 8
    assert svc.classification_evidence()["status"] == "PENDING_QP_REVIEW"
    assert svc.resource_curves_dir() is not None


def test_service_missing_data_returns_none(tmp_path):
    svc = ProjectService(tmp_path)
    assert svc.block_runs() == []
    assert svc.blocks_frame() is None
    assert svc.composites_frame() is None
    assert svc.qaqc_summary() is None
    assert svc.classification_evidence() is None
    assert svc.project_overview()["n_blocks"] == 0


# ------------------------------------------------------- ToolRegistry
def test_registry_exposes_exactly_sixteen_tools():
    """Phase 4.3：8 个基础工具 + 8 个 AI 助手工具。"""
    reg = ToolRegistry()
    assert reg.names() == [
        "compare_model_versions", "export_analysis_report", "filter_blocks",
        "generate_section", "ingest_drillhole_data", "load_project",
        "query_block", "query_drillhole", "query_run_status",
        "rebuild_drillhole_trajectory", "run_grade_statistics",
        "run_model_update", "run_qaqc", "run_resource_report",
        "show_block_model", "show_geological_model",
    ]
    specs = reg.specs()
    assert len(specs) == 16
    assert all(s["description"] for s in specs)
    assert "block_id" in reg.spec("query_block")["parameters"]
    # Phase 4.3：确认/异步标志
    for name in ("ingest_drillhole_data", "rebuild_drillhole_trajectory",
                 "run_model_update"):
        assert reg._tools[name].requires_confirmation is True
    assert reg._tools["run_model_update"].long_running is True
    assert reg._tools["query_run_status"].requires_confirmation is False


def test_registry_rejects_unknown_tool_and_bad_params(tmp_path):
    reg = ToolRegistry()
    svc = ProjectService(tmp_path)
    state = AppState(root=tmp_path, service=svc, tools=reg)
    assert reg.invoke(state, "delete_everything")["status"] == "error"
    res = reg.invoke(state, "query_block", bogus=1)
    assert res["status"] == "error"
    assert "不接受参数" in res["error"]


def test_registry_tools_fail_soft_without_data(tmp_path):
    reg = ToolRegistry()
    svc = ProjectService(tmp_path)
    state = AppState(root=tmp_path, service=svc, tools=reg)
    assert reg.invoke(state, "query_block",
                      block_id="X-1")["status"] == "not_generated"
    assert reg.invoke(state, "query_drillhole",
                      hole_id="DH-X")["status"] == "not_generated"
    assert reg.invoke(state, "run_resource_report")["status"] == \
        "not_generated"
    assert reg.invoke(state, "show_geological_model")["status"] == \
        "not_generated"


def test_registry_load_project(tmp_path):
    reg = ToolRegistry()
    svc = ProjectService(tmp_path)
    state = AppState(root=tmp_path, service=svc, tools=reg)
    res = reg.invoke(state, "load_project", project=str(tmp_path))
    assert res["status"] == "ok"
    assert res["project"] == str(tmp_path)
    assert reg.invoke(state, "load_project",
                      project=str(tmp_path / "nope"))["status"] == "error"


# ------------------------------------------------------- state
def test_default_state_keys():
    for key in ("active_view", "block_run_id", "block_color_by",
                "geo_show_lithology", "hole_id", "resource_run_id",
                "snapshot_open"):
        assert key in DEFAULT_STATE


def test_png_data_uri(tmp_path):
    assert png_data_uri(tmp_path / "missing.png") == ""
    p = tmp_path / "a.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    uri = png_data_uri(p)
    assert uri.startswith("data:image/png;base64,")


# ------------------------------------------------------- 应用构建冒烟
def test_build_app_smoke(tmp_path):
    """build_app 在无数据的空项目上完整构建（不监听端口、无画布）。"""
    import pyvista as pv  # noqa: F401  — 确保无窗口环境可导入
    from trame.app import get_server
    from web_app import main as m

    server, app_state = m.build_app(root=tmp_path)
    assert server is not None
    assert app_state.service.root == tmp_path
    assert server.state.overview["n_blocks"] == 0
    assert server.state.active_view == "dashboard"

    # trame 3.13 事件注册检查：按钮控制器经 ctrl.trigger 注册
    for name in ("query_block_attrs", "reset_block_camera", "snapshot_block",
                 "reset_geo_camera", "snapshot_geo", "reset_drill_camera",
                 "invoke_tool", "ai_send", "ai_confirm_yes", "ai_confirm_no",
                 "ai_clear", "ai_goto_hole", "ai_goto_block",
                 "ai_refresh_task_btn"):
        fn = server.controller.trigger_fn(name)
        assert callable(fn), f"控制器 {name} 未注册（click=('{name}',) 会失败）"


def test_build_app_with_data_smoke(tmp_path):
    make_geolab_tree(tmp_path)
    import pyvista as pv
    pv.OFF_SCREEN = True
    from trame.app import get_server
    from web_app import main as m

    server, app_state = m.build_app(root=tmp_path)
    assert server.state.block_run_id == "G2-20261214-170320-5a69f8"
    assert server.state.block_run_ids == ["G2-20261214-170320-5a69f8"]
    assert server.state.resource_run_ids == ["H-20261214-174347-5a253f"]
    assert "block" in app_state.scenes  # 场景构建（数据存在时）


# ------------------------------------------------------- 启动脚本
def test_start_bat_exists_and_binds_localhost():
    # Frontend 2.0 主工作台入口（React + Three.js + aiohttp API）
    bat = ROOT / "start_geolab.bat"
    assert bat.exists(), "缺少 Windows 一键启动脚本 start_geolab.bat"
    text = bat.read_text(encoding="gbk", errors="replace")
    assert "src.web_app.api_server" in text
    assert "127.0.0.1" in text
    assert "8765" in text
    # 原 Trame 兼容服务入口（保留全部旧页面功能）
    legacy = ROOT / "start_geolab_trame.bat"
    assert legacy.exists(), "缺少 Trame 兼容启动脚本 start_geolab_trame.bat"
    ltext = legacy.read_text(encoding="gbk", errors="replace")
    assert "src.web_app.main" in ltext
    assert "127.0.0.1" in ltext
    assert "8766" in ltext


# ------------------------------------------- Phase 4.2：钻孔场景版本与对比
def _make_versioned_drillhole_tree(root: Path) -> str:
    """构造带一个已入库数据版本的目录树（fixtures 为基线）。"""
    import json
    import shutil

    fix = ROOT / "tests" / "fixtures"
    (root / "tests" / "fixtures").mkdir(parents=True)
    for f in ("collar_good.csv", "survey_good.csv", "lithology_good.csv",
              "assay_multielement.csv"):
        shutil.copy(fix / f, root / "tests" / "fixtures" / f)

    version = "ING-TEST-0001"
    vdir = root / "data" / "processed" / "drillholes" / version
    vdir.mkdir(parents=True)
    shutil.copy(fix / "collar_good.csv", vdir / "collar.csv")
    shutil.copy(fix / "survey_good.csv", vdir / "survey.csv")
    # 其余表不创建（load_version_tables 对缺失文件按空表处理）

    reg_dir = root / "data" / "processed" / "ingestion"
    reg_dir.mkdir(parents=True)
    (reg_dir / "ingestion_state.json").write_text(json.dumps({
        "batches": [], "seen_sha256": {},
        "versions": [{"run_id": version,
                      "created_at": "2026-12-14T00:00:00+08:00"}],
    }), encoding="utf-8")

    # 最新轨迹产物（DrillholeScene.available() 依赖）
    traj_dir = root / "data" / "processed" / "trajectories" / "TRA-TEST-0001"
    traj_dir.mkdir(parents=True)
    pd.DataFrame({
        "hole_id": ["DH-001", "DH-001"],
        "md": [0.0, 100.0],
        "x": [5000.0, 5000.0],
        "y": [5000.0, 5000.0],
        "z": [1000.0, 900.0],
        "algorithm": ["minimum_curvature"] * 2,
    }).to_parquet(traj_dir / "trajectories.parquet", index=False)
    return version


def test_drillhole_scene_versions_include_baseline_and_compare(tmp_path):
    """数据版本列表包含基线；切换最新版本后旧版对比帧可用。"""
    import pyvista as pv
    pv.OFF_SCREEN = True
    from web_app.visualization_service import DrillholeScene

    version = _make_versioned_drillhole_tree(tmp_path)
    scene = DrillholeScene(ProjectService(tmp_path))
    info = scene.info()
    assert info["data_versions"] == ["BASELINE-FIXTURES", version]
    assert info["has_old_version"] is True

    scene.reload(version)
    assert scene._version == version
    assert scene._old_frame is not None
    old_holes = set(scene._old_frame["hole_id"].unique())
    new_holes = set(scene._traj_frame["hole_id"].unique())
    assert old_holes == {"DH-001", "DH-002"}
    assert new_holes >= old_holes

    scene.set_compare(True)
    assert scene._compare_old is True
    assert "trajectories_old" in scene.plotter.actors


def test_drillhole_scene_reload_baseline_has_no_older_frame(tmp_path):
    """切换到基线版本时无旧版对比帧（基线是最早版本）。"""
    import pyvista as pv
    pv.OFF_SCREEN = True
    from web_app.visualization_service import DrillholeScene

    _make_versioned_drillhole_tree(tmp_path)
    scene = DrillholeScene(ProjectService(tmp_path))
    scene.reload("BASELINE-FIXTURES")
    assert scene._version == "BASELINE-FIXTURES"
    assert scene._old_frame is None
    assert set(scene._traj_frame["hole_id"].unique()) == {"DH-001", "DH-002"}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))


