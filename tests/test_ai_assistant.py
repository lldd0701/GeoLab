"""Phase 4.3 AI Geological Modeling Assistant 测试。

覆盖：
- AI 配置加载（env > .env > config，密钥不进入安全摘要）
- Model Provider（OpenAI 兼容解析 / Mock 路由到真实工具 / 错误处理）
- Tool JSON Schema（16 工具、参数定义、required）
- Tool Registry 扩展（16 工具、确认/异步标志、未知参数拒绝）
- AssistantService 对话循环（mock 场景 A–G、确认/取消、持久化、异常隔离）
- ModelUpdateService.cancel（排队任务取消、运行中拒绝）
- AssistantScene 离屏渲染（块体/高亮/差异/钻孔 PNG）
- build_app 集成（AI 页面、服务注入、状态键）

全部基于 tmp_path 合成目录与 mock provider，不发网络请求、不启动监听端口。
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from web_app.ai.config import AIConfig, PROVIDER_PRESETS, load_ai_config  # noqa: E402
from web_app.ai.provider import (MockProvider, OpenAICompatProvider,  # noqa: E402
                                 ProviderError, make_provider)
from web_app.ai.schemas import openai_tools, param_schema  # noqa: E402
from web_app.ai.assistant import AssistantService, ToolCallRecord  # noqa: E402
from web_app.ai.scene import AssistantScene  # noqa: E402
from web_app.model_update_service import ModelUpdateService, TASK_MAP  # noqa: E402
from web_app.ingestion_service import IngestionService  # noqa: E402
from web_app.project_service import ProjectService  # noqa: E402
from web_app.state import AppState, DEFAULT_STATE  # noqa: E402
from web_app.tool_registry import ToolRegistry  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def make_geolab_tree(root: Path) -> None:
    """构造覆盖 3C/3G-2/3H 的最小成果目录树（与 test_web_app 一致）。"""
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


def wait_until(pred, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture(autouse=True)
def _clean_ai_env(monkeypatch):
    for k in list(__import__("os").environ):
        if k.startswith("GEOLAB_AI_") or k in ("GEOLAB_AI_PROVIDER",):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEFAULT_BACKEND", "numpy")
    monkeypatch.setenv("PYVISTA_OFF_SCREEN", "true")


def make_state(tmp_path: Path) -> AppState:
    make_geolab_tree(tmp_path)
    svc = ProjectService(tmp_path)
    reg = ToolRegistry()
    state = AppState(root=tmp_path, service=svc, tools=reg,
                     ingestion=IngestionService(tmp_path),
                     model_updates=ModelUpdateService(tmp_path))
    return state


def make_blocks_frame(n: int = 12, runs: dict[str, int] | None = None):
    """合成 blocks_frame（含品位/域/体积/坐标列）。"""
    rng = np.random.default_rng(7)
    runs = runs or {"R1": n}
    out = {}
    for rid, m in runs.items():
        out[rid] = pd.DataFrame({
            "block_id": [f"B-{i}" for i in range(m)],
            "x": rng.uniform(0, 100, m),
            "y": rng.uniform(0, 100, m),
            "z": rng.uniform(-200, 0, m),
            "volume": np.full(m, 1.0e5),
            "grade_Mo": rng.uniform(0.02, 0.25, m),
            "grade_Cu": rng.uniform(0.1, 0.8, m),
            "dominant_domain_id": rng.integers(1, 3, m),
        })
    return out


# =============================================================== config
def test_config_defaults_to_mock(tmp_path):
    cfg = load_ai_config(tmp_path)
    assert cfg.provider == "mock"
    assert cfg.configured is True
    s = cfg.safe_summary()
    assert "api_key" not in s and "API_KEY" not in json.dumps(s)
    assert s["provider"] == "mock"


def test_config_env_file_and_precedence(tmp_path):
    (tmp_path / ".env").write_text(
        "# 注释\nGEOLAB_AI_PROVIDER=kimi\nGEOLAB_AI_API_KEY=file-key\n"
        "GEOLAB_AI_MODEL=moonshot-v1-8k\n", encoding="utf-8")
    cfg = load_ai_config(tmp_path)
    assert cfg.provider == "kimi"
    assert cfg.api_key == "file-key"
    assert cfg.model == "moonshot-v1-8k"
    assert cfg.base_url == PROVIDER_PRESETS["kimi"]["base_url"]
    # 环境变量优先级最高
    import os
    os.environ["GEOLAB_AI_API_KEY"] = "env-key"
    try:
        cfg2 = load_ai_config(tmp_path)
        assert cfg2.api_key == "env-key"
        assert cfg2.configured is True
    finally:
        os.environ.pop("GEOLAB_AI_API_KEY", None)


def test_config_summary_never_leaks_key(tmp_path):
    (tmp_path / ".env").write_text(
        "GEOLAB_AI_PROVIDER=deepseek\nGEOLAB_AI_API_KEY=SECRET123\n",
        encoding="utf-8")
    cfg = load_ai_config(tmp_path)
    text = json.dumps(cfg.safe_summary())
    assert "SECRET123" not in text


# =============================================================== provider
def test_openai_provider_requires_key():
    with pytest.raises(ProviderError):
        OpenAICompatProvider(AIConfig(provider="kimi", base_url="http://x/v1",
                                      model="m"))
    p = OpenAICompatProvider(AIConfig(provider="kimi",
                                      base_url="http://x/v1", model="m",
                                      api_key="k"))
    assert p is not None


def test_openai_provider_parse_tool_calls():
    data = {"choices": [{"finish_reason": "tool_calls",
                         "message": {"content": "ok",
                                     "tool_calls": [
                                         {"id": "c1", "function": {
                                             "name": "query_block",
                                             "arguments": '{"block_id": "B-1"}'}},
                                         {"id": "c2", "function": {
                                             "name": "bad_json",
                                             "arguments": "not-json"}}]}}]}
    parsed = OpenAICompatProvider._parse(data)
    assert parsed["tool_calls"][0]["name"] == "query_block"
    assert parsed["tool_calls"][0]["arguments"] == {"block_id": "B-1"}
    assert parsed["tool_calls"][1]["arguments"] == {"_raw": "not-json"}
    assert parsed["finish_reason"] == "tool_calls"


@pytest.mark.parametrize("text,tool", [
    ("显示 DH-003，查看其轨迹、岩性和 Mo 化验曲线", "query_drillhole"),
    ("显示 Mo 品位大于 0.1% 的块体，按品位着色", "filter_blocks"),
    ("对比更新前后的块体模型，显示新增减少和品位变化区域",
     "compare_model_versions"),
    ("检查指定新钻孔批次，展示 QA/QC 结果", "run_qaqc"),
    ("更新钻孔轨迹", "run_model_update"),
    ("查询任务进度", "query_run_status"),
    ("改变 Mo Cut-off，重新生成吨位品位曲线", "run_resource_report"),
    ("根据当前模型生成项目技术分析报告", "export_analysis_report"),
])
def test_mock_provider_routes_scenarios(text, tool):
    p = MockProvider(AIConfig())
    msgs = [{"role": "system", "content": "s"},
            {"role": "user", "content": text}]
    resp = p.chat(msgs, openai_tools())
    assert resp["tool_calls"][0]["name"] == tool
    # 工具结果返回后 → 小结，不再调用工具
    msgs2 = msgs + [{"role": "assistant", "content": ""},
                    {"role": "tool", "tool_call_id": "t1",
                     "content": "{}"}]
    resp2 = p.chat(msgs2, openai_tools())
    assert resp2["tool_calls"] == []
    assert resp2["content"]


def test_mock_provider_fallback():
    p = MockProvider(AIConfig())
    resp = p.chat([{"role": "user", "content": "今天天气如何"}],
                  openai_tools())
    assert resp["tool_calls"] == []
    assert "演示模式" in resp["content"]


def test_make_provider_mock_no_network():
    p = make_provider(load_ai_config(Path(".")))
    assert isinstance(p, MockProvider)


# =============================================================== schemas
def test_schemas_cover_all_16_tools():
    tools = openai_tools()
    names = sorted(t["function"]["name"] for t in tools)
    assert names == ToolRegistry().names()
    assert len(tools) == 16
    for t in tools:
        fn = t["function"]
        assert fn["parameters"]["type"] == "object"
        assert fn["parameters"]["additionalProperties"] is False


def test_schema_required_and_enums():
    qb = param_schema("query_block")
    assert qb["required"] == ["block_id"]
    assert "block_id" in qb["params"]
    ru = param_schema("run_model_update")
    assert ru["required"] == ["task"]
    assert "chain" in ru["params"]["task"]["enum"]


# =============================================================== registry
def test_ai_tools_registered_with_flags(tmp_path):
    state = make_state(tmp_path)
    reg = state.tools
    assert len(reg.names()) == 16
    for name in ("ingest_drillhole_data", "rebuild_drillhole_trajectory",
                 "run_model_update"):
        assert reg._tools[name].requires_confirmation
    assert reg._tools["run_model_update"].long_running
    # 未知参数仍被拒绝
    assert reg.invoke(state, "filter_blocks", bogus=1)["status"] == "error"


def test_query_tools_fail_soft_without_data(tmp_path):
    state = make_state(tmp_path)
    reg = state.tools
    res = reg.invoke(state, "run_qaqc")
    assert res["status"] in ("ok", "not_generated")
    res = reg.invoke(state, "filter_blocks", element="Mo")
    assert res["status"] in ("ok", "not_generated")
    res = reg.invoke(state, "compare_model_versions")
    assert res["status"] in ("ok", "not_generated")


# =============================================================== assistant
def _assistant(tmp_path, state) -> AssistantService:
    svc = AssistantService(tmp_path, state.tools, state)
    return svc


def test_assistant_query_flow_persists_log(tmp_path):
    state = make_state(tmp_path)
    asst = _assistant(tmp_path, state)
    asst.submit("查询任务进度")
    assert wait_until(lambda: (not asst.busy) and len(asst._history) >= 2)
    kinds = [e["kind"] for e in asst._history]
    assert "user" in kinds and "tool" in kinds and "assistant" in kinds
    assert any(e["html"].find("query_run_status") >= 0
               for e in asst._history if e["kind"] == "tool")
    assert len(asst.tool_log) == 1
    log_path = tmp_path / "outputs" / "reports" / "ai" / "tool_calls.json"
    assert log_path.exists()
    rec = json.loads(log_path.read_text(encoding="utf-8"))[0]
    assert rec["tool"] == "query_run_status"
    # 对话持久化
    convos = list((tmp_path / "outputs" / "reports" / "ai" /
                   "conversations").glob("ai_*.json"))
    assert convos, "对话记录未落盘"
    rec = json.loads(convos[-1].read_text(encoding="utf-8"))
    assert rec["context"]["block_runs"] == \
        state.service.block_runs()


def test_assistant_summary_inherits_tool_actions(tmp_path):
    """助手小结不应吞掉工具结果的定位动作（浏览器按钮可见性依赖它）。"""
    state = make_state(tmp_path)
    asst = _assistant(tmp_path, state)
    asst._append("user", "查钻孔")
    asst._append("tool", "query_drillhole 结果",
                 [{"kind": "locate_hole", "payload": "DH-001",
                   "label": "定位钻孔"}])
    asst._append("assistant", "查询完成")
    last = asst._history[-1]
    assert last["kind"] == "assistant"
    assert any(a.get("kind") == "locate_hole"
               and a.get("payload") == "DH-001" for a in last["actions"])
    # 纯查询轮次不应误挂确认动作
    assert not any(a.get("kind") == "confirm" for a in last["actions"])
    # 显式给出的动作（如待确认提示）不受继承逻辑干扰
    asst._append("assistant", "请确认",
                 [{"kind": "confirm", "payload": "run_model_update"}])
    assert asst._history[-1]["actions"] == \
        [{"kind": "confirm", "payload": "run_model_update"}]


def test_assistant_confirmation_cancel(tmp_path):
    state = make_state(tmp_path)
    asst = _assistant(tmp_path, state)
    asst.submit("更新钻孔轨迹")  # mock 路由 → run_model_update（需确认）
    assert wait_until(lambda: asst.pending is not None)
    assert asst.pending["name"] == "run_model_update"
    assert asst.pending["arguments"] == {"task": "trajectory"}
    n_before = len(asst.tool_log)
    asst.confirm(False)  # 取消：不得执行工具
    assert wait_until(lambda: not asst.busy and asst.pending is None)
    assert len(asst.tool_log) == n_before
    assert any("已取消" in e["html"] for e in asst._history)


def test_assistant_confirm_yes_long_running_submits_task(tmp_path):
    state = make_state(tmp_path)
    asst = _assistant(tmp_path, state)
    asst.submit("更新钻孔轨迹")
    assert wait_until(lambda: asst.pending is not None)
    asst.confirm(True)
    assert wait_until(lambda: not asst.busy and asst.pending is None,
                      timeout=30)
    tools = [r for r in asst.tool_log if r.tool == "run_model_update"]
    assert tools and tools[0].status in ("ok", "error")
    assert "task_run_id" in json.dumps(tools[0].result, default=str) or \
        tools[0].status == "error"
    # 历史里应有“任务已提交”或工具结果
    assert any("run_model_update" in e["html"]
               for e in asst._history if e["kind"] == "tool")


def test_assistant_query_task_status(tmp_path):
    state = make_state(tmp_path)
    mu = state.model_updates
    res = mu.run_task("trajectory")
    assert res["status"] == "ok"
    tid = res["task_run_id"]
    assert wait_until(lambda: mu.get(tid).status in
                      ("SUCCESS", "FAILED", "CANCELLED"), timeout=40)
    asst = _assistant(tmp_path, state)
    asst.query_task_status(tid)
    assert any("query_run_status" in e["html"]
               for e in asst._history if e["kind"] == "tool")


def test_assistant_clear_history(tmp_path):
    state = make_state(tmp_path)
    asst = _assistant(tmp_path, state)
    asst.submit("查询任务进度")
    assert wait_until(lambda: not asst.busy and asst._history)
    asst.clear_history()
    assert asst._history == []
    assert asst._messages == []
    assert asst.pending is None


def test_assistant_unconfigured_provider_gives_guidance(tmp_path):
    state = make_state(tmp_path)
    (tmp_path / ".env").write_text("GEOLAB_AI_PROVIDER=openai\n",
                                   encoding="utf-8")
    asst = AssistantService(tmp_path, state.tools, state)
    assert asst._provider is None
    asst.submit("查询任务进度")
    assert wait_until(lambda: not asst.busy and asst._history)
    txt = "".join(e["html"] for e in asst._history)
    assert "未配置" in txt and ".env" in txt


def test_assistant_context_block_lists_runs(tmp_path):
    state = make_state(tmp_path)
    asst = _assistant(tmp_path, state)
    ctx = asst.context_block()
    assert "G2-20261214-170320-5a69f8" in ctx
    assert "H-20261214-174347-5a253f" in ctx


# =============================================================== cancel
def test_model_update_cancel_queued_task(tmp_path, monkeypatch):
    make_geolab_tree(tmp_path)
    mu = ModelUpdateService(tmp_path)

    def _slow(root, ctx):
        time.sleep(2.0)
        return {"note": "slow"}

    monkeypatch.setitem(TASK_MAP, "trajectory",
                        type(TASK_MAP["trajectory"])(
                            "trajectory", "更新钻孔轨迹", "desc", [],
                            run=_slow))
    # 占满工作线程（任务 A 运行中，slow 2s）
    res_a = mu.run_task("trajectory")
    assert res_a["status"] == "ok"
    assert wait_until(lambda: mu.get(res_a["task_run_id"]).status == "RUNNING")
    # 任务 B（不同任务名）排队 → 取消
    res_b = mu.run_task("geological_model")
    assert res_b["status"] == "ok"
    out = mu.cancel(res_b["task_run_id"])
    assert out["status"] == "ok"
    assert mu.get(res_b["task_run_id"]).status == "CANCELLED"
    # 运行中的任务不可取消
    out = mu.cancel(res_a["task_run_id"])
    assert out["status"] == "error"
    assert "无法取消" in out["error"]
    assert wait_until(lambda: mu.get(res_a["task_run_id"]).status == "SUCCESS",
                      timeout=30)


def test_model_update_cancel_unknown_task(tmp_path):
    mu = ModelUpdateService(tmp_path)
    assert mu.cancel("NOPE")["status"] == "error"


# =============================================================== scene
def test_scene_show_blocks_renders_png(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    frames = make_blocks_frame()
    monkeypatch.setattr(state.service, "block_vtu_path",
                        lambda run_id=None: None, raising=False)
    monkeypatch.setattr(state.service, "blocks_frame",
                        lambda run_id=None: frames["R1"])
    scene = AssistantScene(state.service, tmp_path / "outputs" / "renders")
    res = scene.show_blocks(element="Mo")
    assert res["status"] == "ok"
    assert Path(res["png"]).exists()
    assert res["blocks"] == 12
    res2 = scene.show_blocks(element="Mo", domain_id="1")
    assert res2["status"] == "ok"


def test_scene_highlight_and_diff(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    frames = make_blocks_frame(runs={"R1": 12, "R2": 14})
    monkeypatch.setattr(state.service, "block_vtu_path",
                        lambda run_id=None: None, raising=False)
    monkeypatch.setattr(state.service, "blocks_frame",
                        lambda run_id=None: frames[str(run_id or "R1")])
    scene = AssistantScene(state.service, tmp_path / "outputs" / "renders")
    res = scene.highlight_blocks(["B-0", "B-1"], element="Mo")
    assert res["status"] == "ok" and Path(res["png"]).exists()
    diff = scene.show_diff("R1", "R2", "Mo")
    assert diff["status"] == "ok"
    assert Path(diff["png"]).exists()
    assert diff["added"] + diff["removed"] > 0


def test_scene_show_drillholes(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    rng = np.random.default_rng(1)
    frame = pd.DataFrame({
        "hole_id": ["DH-001"] * 8 + ["DH-002"] * 8,
        "x": np.tile(rng.uniform(0, 20, 8), 2),
        "y": np.tile(rng.uniform(0, 20, 8), 2),
        "z": np.tile(np.linspace(0, -160, 8), 2),
    })
    monkeypatch.setattr(state.service, "drillholes_frame", lambda: frame,
                        raising=False)
    scene = AssistantScene(state.service, tmp_path / "outputs" / "renders")
    res = scene.show_drillholes("DH-001")
    assert res["status"] == "ok"
    assert Path(res["png"]).exists()
    assert res["n_holes"] == 2
    assert scene.show_drillholes("DH-X")["status"] == "error"


def test_scene_missing_grade_reports_error(tmp_path):
    state = make_state(tmp_path)
    frames = make_blocks_frame().copy()
    frames["R1"] = frames["R1"].drop(columns=["grade_Mo"])
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(state.service, "blocks_frame",
                        lambda run_id=None: frames["R1"])
    scene = AssistantScene(state.service, tmp_path / "outputs" / "renders")
    res = scene.show_blocks(element="Mo")
    assert res["status"] == "error"
    assert "grade_Mo" in res["error"]
    monkeypatch.undo()


# =============================================================== AI 工具
def test_filter_blocks_handler(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    frames = make_blocks_frame()
    monkeypatch.setattr(state.service, "block_vtu_path",
                        lambda run_id=None: None, raising=False)
    monkeypatch.setattr(state.service, "blocks_frame",
                        lambda run_id=None: frames["R1"])
    res = state.tools.invoke(state, "filter_blocks", element="Mo",
                             min_grade=0.1)
    assert res["status"] == "ok"
    assert res["n_blocks"] == int((frames["R1"]["grade_Mo"] >= 0.1).sum())
    assert res["block_ids"]
    res2 = state.tools.invoke(state, "filter_blocks", element="Mo",
                              min_grade="abc")
    assert res2["status"] == "error"


def test_compare_handler_and_export_report(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    frames = make_blocks_frame(runs={"R1": 12, "R2": 14})
    monkeypatch.setattr(state.service, "block_vtu_path",
                        lambda run_id=None: None, raising=False)
    monkeypatch.setattr(state.service, "blocks_frame",
                        lambda run_id=None: frames[str(run_id or "R1")])
    monkeypatch.setattr(state.service, "block_runs", lambda: ["R1", "R2"])
    res = state.tools.invoke(state, "compare_model_versions")
    assert res["status"] == "ok"
    cmp_ = res["comparison"]
    assert cmp_["n_added"] >= 2
    assert cmp_["element"] == "Mo"
    # 无真实数据时导出报告仍可生成（诚实标注未生成部分）
    out = state.tools.invoke(state, "export_analysis_report",
                             element="Mo", out_name="test_ai_report")
    assert out["status"] == "ok"
    assert Path(out["report_path"]).exists()
    text = Path(out["report_path"]).read_text(encoding="utf-8")
    assert "合成数据" in text


def test_ingest_handler_no_csvs(tmp_path):
    state = make_state(tmp_path)
    res = state.tools.invoke(state, "ingest_drillhole_data")
    assert res["status"] == "not_generated"


# =============================================================== 集成
def test_build_app_wires_ai(tmp_path):
    import pyvista as pv
    pv.OFF_SCREEN = True
    from web_app import main as m
    server, app_state = m.build_app(root=tmp_path, enable_live=False)
    assert app_state.assistant is not None
    assert app_state.ai_scene is not None
    assert len(app_state.tools.names()) == 16
    summary = app_state.assistant.provider_summary()
    assert summary["provider"] == "mock"
    assert summary["tool_count"] == 16
    st = server.state
    for key in ("ai_chat_html", "ai_busy", "ai_input", "ai_element",
                "ai_confirm_visible", "ai_locate_hole"):
        assert key in DEFAULT_STATE
        assert hasattr(st, key)


def test_tool_call_record_roundtrip():
    rec = ToolCallRecord(round=2, tool="query_block",
                         arguments={"block_id": "B-1"},
                         result={"status": "ok"}, status="ok", at="t",
                         task_run_id="X", note="n")
    d = rec.to_dict()
    assert d["tool"] == "query_block"
    assert d["task_run_id"] == "X"
