"""GeoLab — 数据接入注册表（Phase 4.2）。

持久化导入批次、SHA-256 指纹与数据版本登记表：
    data/processed/ingestion/ingestion_state.json

线程安全：多线程（Web 服务器线程 / Watchdog 线程 / 后台任务线程）
通过模块内锁串行化读写。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Optional

from .schemas import BatchRecord, FileRecord, now_iso

_LOCK = threading.RLock()


class IngestionRegistry:
    """导入状态与数据版本的持久化登记表。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.state_dir = self.root / "data" / "processed" / "ingestion"
        self.state_path = self.state_dir / "ingestion_state.json"
        self._batches: dict[str, BatchRecord] = {}
        self._sha_index: dict[str, dict[str, str]] = {}  # sha256 -> {batch_id, file_name}
        self._versions: list[dict[str, Any]] = []
        self.load()

    # ------------------------------------------------------------- 持久化
    def load(self) -> None:
        with _LOCK:
            self._batches = {}
            self._sha_index = {}
            self._versions = []
            if self.state_path.exists():
                try:
                    data = json.loads(self.state_path.read_text(
                        encoding="utf-8"))
                    for b in data.get("batches", []):
                        rec = BatchRecord(
                            batch_id=b["batch_id"], status=b["status"],
                            created_at=b.get("created_at", ""),
                            updated_at=b.get("updated_at", ""),
                            qaqc=b.get("qaqc", {}), diff=b.get("diff", {}),
                            report_path=b.get("report_path", ""),
                            parsed_dir=b.get("parsed_dir", ""),
                            data_version=b.get("data_version", ""),
                            reviewer=b.get("reviewer", ""),
                            review_note=b.get("review_note", ""),
                            approved_at=b.get("approved_at", ""),
                            files=[FileRecord(**f) for f in b.get("files", [])],
                        )
                        self._batches[rec.batch_id] = rec
                    self._sha_index = data.get("seen_sha256", {})
                    self._versions = data.get("versions", [])
                except Exception as exc:  # 损坏的注册表不阻断启动
                    print(f"[ingestion] 注册表读取失败，重置为空: {exc}")
                    self._batches, self._sha_index, self._versions = {}, {}, []

    def save(self) -> None:
        with _LOCK:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "batches": [b.to_dict() for b in
                            sorted(self._batches.values(),
                                   key=lambda b: b.created_at, reverse=True)],
                "seen_sha256": self._sha_index,
                "versions": self._versions,
            }
            tmp = self.state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                                      default=str), encoding="utf-8")
            tmp.replace(self.state_path)

    # ------------------------------------------------------------- 批次
    def add_batch(self, batch: BatchRecord) -> None:
        with _LOCK:
            self._batches[batch.batch_id] = batch
            self.save()

    def update_batch(self, batch: BatchRecord) -> None:
        with _LOCK:
            self._batches[batch.batch_id] = batch
            self.save()

    def get_batch(self, batch_id: str) -> Optional[BatchRecord]:
        with _LOCK:
            return self._batches.get(batch_id)

    def batches(self) -> list[BatchRecord]:
        with _LOCK:
            return sorted(self._batches.values(),
                          key=lambda b: b.created_at, reverse=True)

    def pending_batches(self) -> list[BatchRecord]:
        return [b for b in self.batches() if b.status == "REVIEW_REQUIRED"]

    # ------------------------------------------------------------- 去重
    def seen_sha(self, sha256: str) -> Optional[dict[str, str]]:
        with _LOCK:
            return self._sha_index.get(sha256)

    def mark_sha(self, sha256: str, batch_id: str, file_name: str) -> None:
        with _LOCK:
            if sha256:
                self._sha_index[sha256] = {"batch_id": batch_id,
                                           "file_name": file_name}
            self.save()

    # ------------------------------------------------------------- 数据版本
    def register_version(self, meta: dict[str, Any]) -> None:
        with _LOCK:
            self._versions.append(meta)
            self.save()

    def versions(self) -> list[dict[str, Any]]:
        with _LOCK:
            return list(self._versions)

    def current_version(self) -> Optional[dict[str, Any]]:
        with _LOCK:
            return self._versions[-1] if self._versions else None

    def snapshot(self) -> dict[str, Any]:
        """浏览器可见的轻量摘要。"""
        with _LOCK:
            batches = sorted(self._batches.values(),
                             key=lambda b: b.created_at, reverse=True)
            rows = []
            for b in batches:
                holes = sorted({h for f in b.files for h in f.holes})
                rows.append({
                    "batch_id": b.batch_id,
                    "status": b.status,
                    "created_at": b.created_at,
                    "n_files": len(b.files),
                    "holes": ", ".join(holes) if holes else "",
                    "n_holes": len(holes),
                    "data_version": b.data_version,
                    "qaqc_error": b.qaqc.get("counts", {}).get("ERROR", 0)
                    if b.qaqc else 0,
                })
            return {
                "batches": rows,
                "pending": len([b for b in batches
                               if b.status == "REVIEW_REQUIRED"]),
                "versions": list(self._versions),
                "current_version": (self._versions[-1]["run_id"]
                                    if self._versions else ""),
            }


def _demo() -> None:  # pragma: no cover
    from .schemas import now_iso as _n
    reg = IngestionRegistry(Path.cwd())
    b = BatchRecord(batch_id="ING-demo", created_at=_n())
    b.files.append(FileRecord(batch_id=b.batch_id, file_name="collar.csv",
                              path="data/incoming/collar.csv",
                              file_type="collar", status="DETECTED"))
    reg.add_batch(b)
    print(reg.snapshot())


if __name__ == "__main__":  # pragma: no cover
    _demo()
