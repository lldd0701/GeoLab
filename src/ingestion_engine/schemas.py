"""GeoLab — 数据接入（Phase 4.2）状态模型。

导入批次状态机：
    DETECTED → VALIDATING → REVIEW_REQUIRED → (APPROVED) → COMPLETED
                        ↘ FAILED              ↘ REJECTED
审核通过（APPROVED）后合并进项目数据版本（COMPLETED），保留历史版本。

全部记录 JSON 可序列化，持久化在 data/processed/ingestion/ 下。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

FILE_TYPES = ("collar", "survey", "lithology", "assay", "structure", "density")

STATUSES = (
    "DETECTED",       # 文件被识别（含 SHA-256 去重命中）
    "VALIDATING",     # 正在解析 / 字段标准化 / QA/QC
    "REVIEW_REQUIRED",  # QA/QC 通过，等待人工审核
    "APPROVED",       # 人工审核通过（即将入库）
    "REJECTED",       # 人工审核驳回
    "COMPLETED",      # 已合并进项目数据版本
    "FAILED",         # 解析失败或 QA/QC 阻断
)

TERMINAL = {"REJECTED", "COMPLETED", "FAILED"}


@dataclass
class FileRecord:
    """一个导入文件的记录。"""

    batch_id: str
    file_name: str
    path: str
    file_type: str = ""            # collar/survey/...；空 = 未识别
    sha256: str = ""
    size_bytes: int = 0
    status: str = "DETECTED"
    holes: list[str] = field(default_factory=list)
    row_counts: dict[str, int] = field(default_factory=dict)
    parse_errors: int = 0
    duplicate_of: Optional[str] = None   # SHA-256 去重命中的历史文件名
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BatchRecord:
    """一次导入批次（多文件 / 多钻孔）。"""

    batch_id: str
    status: str = "DETECTED"
    created_at: str = ""
    updated_at: str = ""
    files: list[FileRecord] = field(default_factory=list)
    qaqc: dict[str, Any] = field(default_factory=dict)
    diff: dict[str, Any] = field(default_factory=dict)
    report_path: str = ""
    parsed_dir: str = ""
    data_version: str = ""         # COMPLETED 后写入的数据版本 run_id
    reviewer: str = ""
    review_note: str = ""
    approved_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "files": [f.to_dict() for f in self.files],
        }

    def file_by_name(self, name: str) -> Optional[FileRecord]:
        for f in self.files:
            if f.file_name == name:
                return f
        return None


def now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
