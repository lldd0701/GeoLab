"""GeoLab — 数据溯源：run_id、SHA-256、文件清单。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def sha256_file(path: str | Path) -> str:
    """计算文件 SHA-256（十六进制）。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


_RUN_ID_COUNTER = 0  # 进程内单调递增，防止同一微秒内多次调用产生重复 id


def new_run_id(prefix: str = "DH") -> str:
    """生成一次处理流程的唯一 run_id。

    时间戳 + 时间 isoformat 哈希尾缀 + 进程内计数器：同一微秒内连续
    调用（例如批量创建任务）也能保证唯一。
    """
    global _RUN_ID_COUNTER
    now = datetime.now(timezone.utc).astimezone()
    stamp = now.strftime("%Y%m%d-%H%M%S")
    _RUN_ID_COUNTER += 1
    seed = f"{now.isoformat()}#{_RUN_ID_COUNTER}"
    tail = hashlib.sha256(seed.encode()).hexdigest()[:6]
    return f"{prefix}-{stamp}-{tail}"


def file_manifest(paths: Iterable[str | Path]) -> list[dict[str, Any]]:
    """为输入文件生成来源清单（路径、SHA-256、大小、记录时间）。"""
    rows = []
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    for p in paths:
        p = Path(p)
        st = p.stat()
        rows.append(
            {
                "path": str(p),
                "sha256": sha256_file(p),
                "size_bytes": st.st_size,
                "captured_at": now,
            }
        )
    return rows


def write_run_meta(run_id: str, meta: dict[str, Any], out_path: str | Path) -> None:
    """保存一次处理流程的元信息（run_id、来源清单、算法版本与参数）。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"run_id": run_id, **meta}
    out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
