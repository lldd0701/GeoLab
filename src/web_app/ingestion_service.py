"""Web Ingestion Service（Phase 4.2）：接入管线与 Web 界面的桥接。

- 浏览器 CSV 上传（trame ClientFile）与 data/incoming 文件夹监控统一
  进入同一批次处理管线；
- 审核（通过/驳回）调用 ingestion_engine.pipeline；
- 快照方法生成浏览器可见的轻量 JSON；
- 线程安全：监控线程 / 服务器线程 / 后台任务线程共用注册表锁。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ingestion_engine.monitor import IncomingMonitor  # noqa: E402
from ingestion_engine.pipeline import (approve_batch, process_batch,  # noqa: E402
                                       reject_batch)
from ingestion_engine.registry import IngestionRegistry  # noqa: E402
from ingestion_engine.schemas import BatchRecord  # noqa: E402
from ingestion_engine.trajectories import (  # noqa: E402
    latest_trajectories_frame,
    rebuild_trajectories,
    trajectory_runs,
)

STATUS_COLORS = {
    "DETECTED": "#5a8f4c",
    "VALIDATING": "#5a8f4c",
    "REVIEW_REQUIRED": "#e8b339",
    "APPROVED": "#5a8f4c",
    "REJECTED": "#c05656",
    "COMPLETED": "#5a8f4c",
    "FAILED": "#c05656",
}


class IngestionService:
    """数据接入服务：上传 / 监控 / 审核 / 数据版本。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.incoming = self.root / "data" / "incoming"
        self.incoming.mkdir(parents=True, exist_ok=True)
        self.registry = IngestionRegistry(self.root)
        self._lock = threading.RLock()
        self._monitor: Optional[IncomingMonitor] = None

    # ------------------------------------------------------------- 处理
    def process_incoming(self, files: Optional[list[Path]] = None
                         ) -> Optional[BatchRecord]:
        """处理 incoming 顶层 CSV（或指定文件列表）。返回批次或 None。"""
        with self._lock:
            if files is None:
                files = [p for p in self.incoming.glob("*.csv")
                         if p.is_file()]
            if not files:
                return None
            batch = process_batch(self.root, files, self.registry)
            return batch

    def upload(self, name: str, content: bytes | list) -> Optional[BatchRecord]:
        """浏览器上传文件 → incoming → 立即处理。"""
        with self._lock:
            safe = Path(name).name
            dest = self.incoming / safe
            data = bytes(content) if isinstance(content, list) else content
            dest.write_bytes(data)
            return self.process_incoming([dest])

    def approve(self, batch_id: str, reviewer: str = "web-user",
                note: str = "") -> dict[str, Any]:
        with self._lock:
            res = approve_batch(self.root, self.registry, batch_id,
                                reviewer=reviewer, note=note)
            if res.get("status") == "ok":
                self.rebuild_trajectories()
            return res

    def reject(self, batch_id: str, reason: str = "") -> dict[str, Any]:
        with self._lock:
            return reject_batch(self.root, self.registry, batch_id,
                                reason=reason)

    # ------------------------------------------------------------- 监控
    def start_monitor(self) -> None:
        with self._lock:
            if self._monitor is None:
                self._monitor = IncomingMonitor(
                    self.incoming, lambda _files: self.process_incoming())
            self._monitor.start()
            # 收编启动前已存在的文件
            self.process_incoming()

    def stop_monitor(self) -> None:
        with self._lock:
            if self._monitor is not None:
                self._monitor.stop()
                self._monitor = None

    def monitor_available(self) -> bool:
        try:
            from ingestion_engine.monitor import WATCHDOG_AVAILABLE
            return bool(WATCHDOG_AVAILABLE)
        except Exception:  # pragma: no cover
            return False

    # ------------------------------------------------------------- 轨迹
    def rebuild_trajectories(self) -> dict[str, Any]:
        with self._lock:
            return rebuild_trajectories(self.root)

    def trajectories_info(self) -> dict[str, Any]:
        runs = trajectory_runs(self.root)
        frame = latest_trajectories_frame(self.root)
        return {
            "runs": runs,
            "latest_run": runs[-1] if runs else "",
            "n_holes": int(frame["hole_id"].nunique()) if frame is not None
            and len(frame) else 0,
            "n_points": int(len(frame)) if frame is not None else 0,
            "holes": (sorted(frame["hole_id"].unique().tolist())
                      if frame is not None and len(frame) else []),
        }

    # ------------------------------------------------------------- 快照
    def batch_detail(self, batch_id: str) -> dict[str, Any]:
        b = self.registry.get_batch(batch_id)
        if b is None:
            return {"found": False, "batch_id": batch_id}
        return {
            "found": True,
            "batch_id": b.batch_id,
            "status": b.status,
            "created_at": b.created_at,
            "updated_at": b.updated_at,
            "data_version": b.data_version,
            "reviewer": b.reviewer,
            "review_note": b.review_note,
            "files": [f.to_dict() for f in b.files],
            "qaqc": b.qaqc.get("counts", {}),
            "blocked": bool(b.qaqc.get("blocked")),
            "findings": (b.qaqc.get("findings") or [])[:50],
            "diff": b.diff,
            "report_path": b.report_path,
        }

    def report_markdown(self, batch_id: str) -> str:
        b = self.registry.get_batch(batch_id)
        if b is None or not b.report_path:
            return ""
        p = Path(b.report_path)
        try:
            return p.read_text(encoding="utf-8")
        except OSError:
            return ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            reg = self.registry.snapshot()
            incoming_count = len([p for p in self.incoming.glob("*.csv")
                                  if p.is_file()]) if self.incoming.exists() else 0
            latest = (self.registry.batches()[0]
                      if self.registry.batches() else None)
            latest_detail = (self.batch_detail(latest.batch_id)
                             if latest else {"found": False})
            if latest:
                latest_detail["report_md"] = self.report_markdown(
                    latest.batch_id)
            versions = self.registry.versions()
            return {
                "batches": reg["batches"],
                "pending": reg["pending"],
                "incoming_dir": str(self.incoming),
                "incoming_count": incoming_count,
                "monitor_available": self.monitor_available(),
                "versions": versions,
                "current_version": reg["current_version"],
                "trajectories": self.trajectories_info(),
                "latest": latest_detail,
            }
