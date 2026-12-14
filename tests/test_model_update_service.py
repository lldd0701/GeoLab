"""GeoLab — Phase 4.2 模型更新服务测试。

覆盖：任务注册与依赖顺序、单任务触发、一键更新链、失败隔离、
差异报告生成、日志与状态持久化。
（不触发真实管线：任务函数在测试中被替换为轻量可执行体。）
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from web_app.model_update_service import (  # noqa: E402
    ModelUpdateService,
    TASKS,
    TASK_MAP,
    _diff_scalars,
)


def _make_service(tmp_path: Path, monkeypatch) -> ModelUpdateService:
    """构造服务并把任务函数替换为轻量可执行体。"""
    svc = ModelUpdateService(tmp_path)

    def _fake_run(meta, delay=0.0):
        def _fn(root, ctx):
            if delay:
                time.sleep(delay)
            return dict(meta, run_id=ctx.get("mu_run_id"))
        return _fn

    for i, t in enumerate(TASKS):
        meta = {"n_holes": 2 + i, "n_points": 100 + i, "phase": t.name}
        monkeypatch.setattr(t, "run", _fake_run(meta))
    return svc


def _wait_done(svc: ModelUpdateService, n: int, timeout: float = 10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        finished = [r for r in svc.runs()
                    if r.status in ("SUCCESS", "FAILED")]
        if len(finished) >= n:
            return finished
        time.sleep(0.05)
    raise TimeoutError("任务超时")


def test_task_registry_dependency_order():
    names = [t.name for t in TASKS]
    assert names == ["trajectory", "geological_model", "domains",
                     "grade_estimation", "block_model"]
    # 依赖链：trajectory 为根，其余按顺序依赖前一项
    for i, t in enumerate(TASKS[1:], start=1):
        assert t.deps == [TASKS[i - 1].name]
    for t in TASKS:
        assert callable(t.run)


def test_run_single_task(tmp_path, monkeypatch):
    svc = _make_service(tmp_path, monkeypatch)
    res = svc.run_task("domains")
    assert res["status"] == "ok"
    _wait_done(svc, 1)
    tr = svc.get(res["task_run_id"])
    assert tr.status == "SUCCESS"
    assert tr.meta["n_holes"] == 2 + 2  # domains 是第 3 个任务
    assert tr.diff_path and Path(tr.diff_path).exists()
    # 差异报告（首次成功运行）
    assert "首次成功运行" in svc.diff_markdown(tr.task_run_id)
    assert "phase" in svc.log_tail(tr.task_run_id) or \
        Path(tr.log_path).exists()


def test_run_unknown_and_duplicate(tmp_path, monkeypatch):
    svc = _make_service(tmp_path, monkeypatch)
    assert svc.run_task("nope")["status"] == "error"
    r1 = svc.run_task("trajectory")
    r2 = svc.run_task("trajectory")  # 同任务已在队列 → 拒绝
    assert r1["status"] == "ok" and r2["status"] == "error"
    _wait_done(svc, 1)


def test_run_chain_in_order(tmp_path, monkeypatch):
    svc = _make_service(tmp_path, monkeypatch)
    res = svc.run_chain()
    assert res["status"] == "ok"
    assert len(res["task_run_ids"]) == 5
    # 链运行中不允许再触发
    assert svc.run_chain()["status"] == "error"
    _wait_done(svc, 5)
    runs = {r.task: r for r in svc.runs()}
    assert all(r.status == "SUCCESS" for r in runs.values())
    # 单工作线程 FIFO → 开始时间按依赖顺序单调
    starts = [runs[t.name].started_at for t in TASKS]
    assert starts == sorted(starts)


def test_failed_task_isolation(tmp_path, monkeypatch):
    svc = ModelUpdateService(tmp_path)

    def _boom(root, ctx):
        raise RuntimeError("模拟管线失败")

    monkeypatch.setattr(TASK_MAP["grade_estimation"], "run", _boom)
    for t in TASKS:
        if t is not TASK_MAP["grade_estimation"]:
            def _ok(root, ctx, _t=t.name):
                return {"task": _t}
            monkeypatch.setattr(t, "run", _ok)
    svc.run_chain()
    _wait_done(svc, 5)
    runs = {r.task: r for r in svc.runs()}
    assert runs["grade_estimation"].status == "FAILED"
    assert "模拟管线失败" in runs["grade_estimation"].error
    assert runs["block_model"].status == "SUCCESS"  # 后续任务不受影响
    assert runs["trajectory"].status == "SUCCESS"


def test_diff_report_between_runs(tmp_path, monkeypatch):
    svc = _make_service(tmp_path, monkeypatch)
    svc.run_task("trajectory")
    _wait_done(svc, 1)
    # 修改第二次运行的输出 → 差异报告应记录变化
    def _fn2(root, ctx):
        return {"n_holes": 9, "n_points": 500, "run_id": ctx.get("mu_run_id")}
    monkeypatch.setattr(TASK_MAP["trajectory"], "run", _fn2)
    svc.run_task("trajectory")
    _wait_done(svc, 2)
    runs = [r for r in svc.runs() if r.task == "trajectory"
            and r.status == "SUCCESS"]
    assert len(runs) == 2
    md = svc.diff_markdown(runs[-1].task_run_id)
    assert "n_holes" in md and "n_points" in md
    assert "2" in md and "9" in md  # 上次 2 → 本次 9


def test_diff_scalars_only_scalars():
    rows = _diff_scalars({"a": 1, "b": "x", "list": [1]},
                         {"a": 2, "b": "x", "list": [9]})
    assert rows == [{"key": "a", "previous": 1, "current": 2}]


def test_state_persistence(tmp_path, monkeypatch):
    svc = _make_service(tmp_path, monkeypatch)
    svc.run_task("trajectory")
    _wait_done(svc, 1)
    svc2 = ModelUpdateService(tmp_path)  # 重新加载
    assert any(r.status == "SUCCESS" and r.task == "trajectory"
               for r in svc2.runs())


def test_snapshot_shape(tmp_path, monkeypatch):
    svc = _make_service(tmp_path, monkeypatch)
    snap = svc.snapshot()
    assert {t["name"] for t in snap["tasks"]} == {t.name for t in TASKS}
    assert snap["running"] == 0 and snap["runs"] == []
