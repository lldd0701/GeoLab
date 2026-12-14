"""GeoLab — data/incoming 文件夹自动监控（Phase 4.2）。

用 Watchdog 监控 data/incoming 顶层目录：
- 新 CSV 出现（创建/移动/关闭写）→ 防抖 1.5s → 回调 on_batch(文件列表)；
- 只处理顶层 *.csv，忽略子目录（processed/rejected 归档区）；
- 监控回调在独立线程执行，业务处理需自行保证线程安全。

启动：monitor.start()（调用方负责在合适生命周期内 stop()）。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Iterable, Optional

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer

    WATCHDOG_AVAILABLE = True
except Exception:  # pragma: no cover —— 依赖缺失时降级为手动扫描
    WATCHDOG_AVAILABLE = False

DEBOUNCE_SECONDS = 1.5


class _Handler(FileSystemEventHandler if WATCHDOG_AVAILABLE else object):
    """incoming 目录事件 → 防抖收集 CSV 文件。"""

    def __init__(self, incoming: Path, on_batch: Callable[[list[Path]], None]):
        self.incoming = incoming
        self.on_batch = on_batch
        self._timer: Optional[threading.Timer] = None
        self._pending: set[Path] = set()
        self._lock = threading.Lock()

    def _note(self, path: str | Path) -> None:
        p = Path(path)
        if p.suffix.lower() != ".csv":
            return
        if p.parent != self.incoming:
            return  # 只监控顶层（归档子目录不触发）
        if not p.exists():
            return
        with self._lock:
            self._pending.add(p)
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(DEBOUNCE_SECONDS, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def _fire(self) -> None:
        with self._lock:
            files = sorted(p for p in self._pending if p.exists())
            self._pending.clear()
            self._timer = None
        if files:
            try:
                self.on_batch(files)
            except Exception as exc:  # noqa: BLE001 —— 回调失败不影响监控
                print(f"[ingestion] 监控回调异常: {exc}")

    def on_created(self, event):  # noqa: D401
        if not event.is_directory:
            self._note(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self._note(event.dest_path)

    def on_modified(self, event):
        if not event.is_directory:
            self._note(event.src_path)

    def on_closed(self, event):
        if not event.is_directory:
            self._note(event.src_path)


class IncomingMonitor:
    """data/incoming 监控器（Watchdog 可选，缺失时仅支持手动扫描）。"""

    def __init__(self, incoming: str | Path,
                 on_batch: Callable[[list[Path]], None]):
        self.incoming = Path(incoming)
        self.on_batch = on_batch
        self._observer = None
        self._handler: Optional[_Handler] = None

    @property
    def available(self) -> bool:
        return WATCHDOG_AVAILABLE

    def start(self) -> None:
        """启动监控（可重复调用）。"""
        self.incoming.mkdir(parents=True, exist_ok=True)
        if not WATCHDOG_AVAILABLE:
            print("[ingestion] watchdog 未安装，仅支持手动扫描")
            return
        if self._observer is not None:
            return
        self._handler = _Handler(self.incoming, self.on_batch)
        self._observer = Observer()
        self._observer.schedule(self._handler, str(self.incoming),
                                recursive=False)
        self._observer.daemon = True
        self._observer.start()

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None
            self._handler = None

    def scan_once(self) -> list[Path]:
        """手动扫描当前顶层 CSV（启动时收编存量文件）。"""
        if not self.incoming.exists():
            return []
        return sorted(p for p in self.incoming.glob("*.csv")
                      if p.is_file())


def incoming_files(incoming: str | Path) -> list[Path]:
    return IncomingMonitor(incoming, lambda _files: None).scan_once()
