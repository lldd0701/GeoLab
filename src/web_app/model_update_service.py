"""Model Update Service（Phase 4.2）：模型更新面板的后端。

五个计算任务（可单独触发，也可按依赖关系一键顺序执行）：
    trajectory        更新钻孔轨迹（消费当前数据版本，快速）
    geological_model  更新地质结构模型（GemPy 演示模型重建）
    domains           更新矿化域（Phase 3E 组合样/域管线）
    grade_estimation  更新品位估值（Phase 3F-2 克里金管线）
    block_model       更新块体模型（Phase 3G-2 块体克里金管线）

原则：
- 只调用既有管线 main()，不重写算法；后台单工作线程顺序执行；
- 每次运行独立 run_id / 输出目录，历史模型版本不覆盖；
- 任务完成后自动生成与上一次成功运行的差异报告；
- GemPy 输出为固定目录，运行前先快照到版本目录（保留历史）。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import queue
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from data_engine.provenance import new_run_id  # noqa: E402

TASK_STATUSES = ("QUEUED", "RUNNING", "SUCCESS", "FAILED", "SKIPPED",
                 "CANCELLED")

STATUS_COLORS = {
    "QUEUED": "#9aa0a6",
    "RUNNING": "#e8b339",
    "SUCCESS": "#5a8f4c",
    "FAILED": "#c05656",
    "SKIPPED": "#9aa0a6",
    "CANCELLED": "#9aa0a6",
}


@dataclass
class TaskSpec:
    name: str
    label: str
    description: str
    deps: list[str] = field(default_factory=list)
    run: Callable[[Any, dict], dict[str, Any]] | None = None


# --------------------------------------------------------------- 任务实现
def _task_trajectory(root: Path, ctx: dict) -> dict[str, Any]:
    from ingestion_engine.trajectories import rebuild_trajectories
    return rebuild_trajectories(root)


def _task_geological_model(root: Path, ctx: dict) -> dict[str, Any]:
    """重建 GemPy 演示模型；运行前把旧模型快照到版本目录。"""
    os.environ.setdefault("DEFAULT_BACKEND", "numpy")
    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    model_dir = root / "outputs" / "models" / "phase3c_demo"
    mu_id = ctx.get("mu_run_id", new_run_id("MU"))
    snap_dir = root / "outputs" / "models" / "geological_versions" / mu_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    hash_before, hash_after = None, None
    if model_dir.exists():
        for f in model_dir.iterdir():
            if f.is_file():
                try:
                    shutil.copy2(f, snap_dir / f.name)
                except OSError:
                    pass
    model_file = model_dir / "phase3c_demo.gempy"
    if model_file.exists():
        hash_before = _sha256(model_file)
    import runpy
    runpy.run_path(str(root / "src" / "geology_engine"
                       / "gempy_smoke_test.py"), run_name="__geo_task__")
    if model_file.exists():
        hash_after = _sha256(model_file)
    return {
        "mu_run_id": mu_id,
        "model_path": str(model_file),
        "hash_before": hash_before,
        "hash_after": hash_after,
        "model_changed": (hash_before is not None
                          and hash_before != hash_after),
        "snapshot_dir": str(snap_dir),
        "note": "合成演示模型重建；快照保留历史版本",
    }


def _task_domains(root: Path, ctx: dict) -> dict[str, Any]:
    from run_engine import phase3e_pipeline
    return phase3e_pipeline.main()


def _task_grade_estimation(root: Path, ctx: dict) -> dict[str, Any]:
    os.environ.setdefault("DEFAULT_BACKEND", "numpy")
    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    from run_engine import phase3f2_pipeline
    return phase3f2_pipeline.main()


def _task_block_model(root: Path, ctx: dict) -> dict[str, Any]:
    os.environ.setdefault("DEFAULT_BACKEND", "numpy")
    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    from run_engine import phase3g2_pipeline
    return phase3g2_pipeline.main()


TASKS: list[TaskSpec] = [
    TaskSpec("trajectory", "更新钻孔轨迹",
             "用当前数据版本（含新审核通过的钻孔）重建全部三维轨迹",
             deps=[], run=_task_trajectory),
    TaskSpec("geological_model", "更新地质结构模型",
             "重建 GemPy 合成演示模型（运行前快照旧版本）",
             deps=["trajectory"], run=_task_geological_model),
    TaskSpec("domains", "更新矿化域",
             "运行 Phase 3E 组合样与矿化域管线（新 run_id）",
             deps=["geological_model"], run=_task_domains),
    TaskSpec("grade_estimation", "更新品位估值",
             "运行 Phase 3F-2 克里金与交叉验证管线（新 run_id）",
             deps=["domains"], run=_task_grade_estimation),
    TaskSpec("block_model", "更新块体模型",
             "运行 Phase 3G-2 块体克里金管线（新 run_id）",
             deps=["grade_estimation"], run=_task_block_model),
]
TASK_MAP: dict[str, TaskSpec] = {t.name: t for t in TASKS}


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _diff_scalars(prev: dict[str, Any], curr: dict[str, Any]
                  ) -> list[dict[str, Any]]:
    """只对比标量键，生成差异行。"""
    rows = []
    keys = sorted({k for k in curr if isinstance(curr[k], (int, float, str, bool))
                   or curr[k] is None})
    for k in keys:
        pv = prev.get(k)
        cv = curr[k]
        if isinstance(cv, float):
            same = pv is not None and isinstance(pv, (int, float)) \
                and abs(float(pv) - cv) < 1e-9
        else:
            same = pv == cv
        if not same:
            rows.append({"key": k, "previous": pv, "current": cv})
    return rows


# --------------------------------------------------------------- 任务运行
@dataclass
class TaskRun:
    task_run_id: str
    task: str
    status: str = "QUEUED"
    created_at: str = ""
    started_at: str = ""
    finished_at: str = ""
    run_id: str = ""          # 底层管线 run_id（如有）
    meta: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    log_path: str = ""
    diff_path: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in
                ("task_run_id", "task", "status", "created_at", "started_at",
                 "finished_at", "run_id", "error", "log_path", "diff_path",
                 "note")}


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ModelUpdateService:
    """模型更新任务服务（单工作线程 FIFO）。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._lock = threading.RLock()
        self._runs: list[TaskRun] = []
        self._queue: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._state_path = (self.root / "outputs" / "reports"
                            / "model_updates" / "state.json")
        self._load()
        self._start_worker()

    # ------------------------------------------------------------- 持久化
    def _load(self) -> None:
        if self._state_path.exists():
            try:
                for r in json.loads(self._state_path.read_text(
                        encoding="utf-8")):
                    self._runs.append(TaskRun(**r))
            except Exception as exc:  # pragma: no cover
                print(f"[model_update] 状态读取失败: {exc}")

    def _save(self) -> None:
        with self._lock:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(
                json.dumps([r.to_dict() for r in self._runs],
                           ensure_ascii=False, indent=2), encoding="utf-8")

    # ------------------------------------------------------------- 触发
    def run_task(self, name: str) -> dict[str, Any]:
        if name not in TASK_MAP:
            return {"status": "error", "error": f"未知任务: {name}"}
        with self._lock:
            active = {r.task for r in self._runs
                      if r.status in ("QUEUED", "RUNNING")}
            if name in active:
                return {"status": "error",
                        "error": f"任务 {name} 已在队列或运行中"}
            tr = TaskRun(task_run_id=new_run_id("MU"), task=name,
                         created_at=_now())
            self._runs.append(tr)
            self._save()
        self._queue.put(tr.task_run_id)
        return {"status": "ok", "task_run_id": tr.task_run_id, "task": name}

    def run_chain(self) -> dict[str, Any]:
        """按依赖顺序一键触发全部任务。"""
        with self._lock:
            active = {r.task for r in self._runs
                      if r.status in ("QUEUED", "RUNNING")}
            if active:
                return {"status": "error",
                        "error": f"有任务仍在运行: {sorted(active)}"}
            created = []
            for t in TASKS:
                tr = TaskRun(task_run_id=new_run_id("MU"), task=t.name,
                             created_at=_now(),
                             note="一键更新链（依赖顺序执行）")
                self._runs.append(tr)
                created.append(tr.task_run_id)
            self._save()
        for tid in created:
            self._queue.put(tid)
        return {"status": "ok", "task_run_ids": created}

    def cancel(self, task_run_id: str) -> dict[str, Any]:
        """取消排队中的任务（Phase 4.3）。

        QUEUED → CANCELLED；RUNNING 的任务无法安全中断底层管线，
        如实返回不可取消，等待其完成或失败。
        """
        with self._lock:
            tr = next((r for r in self._runs
                       if r.task_run_id == task_run_id), None)
            if tr is None:
                return {"status": "error", "error": f"任务不存在: {task_run_id}"}
            if tr.status == "CANCELLED":
                return {"status": "ok", "task_run_id": task_run_id,
                        "note": "任务已取消"}
            if tr.status != "QUEUED":
                return {"status": "error",
                        "error": f"任务处于 {tr.status}，无法取消（请等待完成）"}
            tr.status = "CANCELLED"
            tr.finished_at = _now()
            tr.note = (tr.note + "；" if tr.note else "") + "用户取消（AI 助手）"
            self._save()
        return {"status": "ok", "task_run_id": task_run_id,
                "note": "已取消排队任务"}

    # ------------------------------------------------------------- 工作线程
    def _start_worker(self) -> None:
        if self._worker is not None:
            return
        self._worker = threading.Thread(target=self._loop, daemon=True,
                                        name="geolab-model-updates")
        self._worker.start()

    def _loop(self) -> None:
        while True:
            tid = self._queue.get()
            try:
                self._execute(tid)
            except Exception as exc:  # noqa: BLE001 —— 单个任务失败不影响队列
                print(f"[model_update] {tid} 执行异常: {exc}")
            finally:
                self._queue.task_done()

    def _execute(self, task_run_id: str) -> None:
        with self._lock:
            tr = next((r for r in self._runs
                       if r.task_run_id == task_run_id), None)
        if tr is None:
            return
        if tr.status == "CANCELLED":  # 排队期间被取消：跳过执行
            return
        spec = TASK_MAP[tr.task]
        out_dir = (self.root / "outputs" / "reports" / "model_updates"
                   / task_run_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        log_path = out_dir / "task.log"
        tr.status = "RUNNING"
        tr.started_at = _now()
        tr.log_path = str(log_path)
        self._save()

        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(buf):
                meta = spec.run(self.root, {"mu_run_id": task_run_id})
                if meta is None:
                    meta = {}
                if not isinstance(meta, dict):
                    meta = {"returned": str(meta)}
                meta["mu_run_id"] = task_run_id
            tr.status = "SUCCESS"
            tr.meta = meta
            tr.run_id = str(meta.get("run_id") or "")
        except Exception as exc:  # noqa: BLE001
            tr.status = "FAILED"
            tr.error = f"{type(exc).__name__}: {exc}"
        finally:
            log_path.write_text(buf.getvalue(), encoding="utf-8")
            tr.finished_at = _now()
            if tr.status == "SUCCESS":
                tr.diff_path = self._write_diff(tr, out_dir)
            self._save()

    def _write_diff(self, tr: TaskRun, out_dir: Path) -> str:
        """与上一次成功运行的标量差异报告。"""
        with self._lock:
            prev = [r for r in self._runs
                    if r.task == tr.task and r.status == "SUCCESS"
                    and r.task_run_id != tr.task_run_id]
        prev_meta = prev[-1].meta if prev else {}
        rows = _diff_scalars(prev_meta, tr.meta)
        lines = [
            "# 模型更新差异报告",
            "",
            f"- 任务: {TASK_MAP[tr.task].label}",
            f"- 本次运行: `{tr.task_run_id}`（run_id: {tr.run_id or '—'}）",
            f"- 对比基准: `{prev[-1].task_run_id if prev else '无（首次成功运行）'}`",
            "",
            "## 标量参数差异",
            "",
        ]
        if not rows:
            lines.append("无可比标量变化（或首次成功运行）。")
        else:
            lines.append("| 键 | 上次 | 本次 |")
            lines.append("|---|---|---|")
            for r in rows:
                lines.append(f"| {r['key']} | {r['previous']} | {r['current']} |")
        lines += ["", "注：管线为合成演示数据驱动；差异报告仅记录参数与统计量变化，",
                  "不构成模型质量结论。", ""]
        diff_path = out_dir / "diff_report.md"
        diff_path.write_text("\n".join(lines), encoding="utf-8")
        return str(diff_path)

    # ------------------------------------------------------------- 查询
    def runs(self) -> list[TaskRun]:
        with self._lock:
            return list(self._runs)

    def last_of(self, name: str) -> Optional[TaskRun]:
        with self._lock:
            for r in reversed(self._runs):
                if r.task == name:
                    return r
        return None

    def get(self, task_run_id: str) -> Optional[TaskRun]:
        with self._lock:
            return next((r for r in self._runs
                         if r.task_run_id == task_run_id), None)

    def log_tail(self, task_run_id: str, n: int = 4000) -> str:
        tr = self.get(task_run_id)
        if tr is None or not tr.log_path:
            return ""
        try:
            text = Path(tr.log_path).read_text(encoding="utf-8",
                                               errors="replace")
        except OSError:
            return ""
        return text[-n:]

    def diff_markdown(self, task_run_id: str) -> str:
        tr = self.get(task_run_id)
        if tr is None or not tr.diff_path:
            return ""
        try:
            return Path(tr.diff_path).read_text(encoding="utf-8")
        except OSError:
            return ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            running = sum(1 for r in self._runs
                          if r.status in ("QUEUED", "RUNNING"))
            rows = []
            for r in reversed(self._runs):
                rows.append({
                    **r.to_dict(),
                    "label": TASK_MAP[r.task].label,
                    "summary": self._summary(r),
                })
            return {
                "tasks": [{"name": t.name, "label": t.label,
                           "description": t.description,
                           "deps": t.deps,
                           "last_status": (self.last_of(t.name).status
                                           if self.last_of(t.name) else "—")}
                          for t in TASKS],
                "runs": rows,
                "running": running,
            }

    @staticmethod
    def _summary(tr: TaskRun) -> str:
        if tr.status == "FAILED":
            return tr.error[:200]
        m = tr.meta
        if not m:
            return ""
        parts = []
        for k in ("n_holes", "n_points", "n_composites", "n_cells",
                  "n_blocks", "n_samples", "run_id"):
            if k in m:
                parts.append(f"{k}={m[k]}")
        return ", ".join(parts[:6])
