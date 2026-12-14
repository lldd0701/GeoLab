"""GeoLab — QA/QC 运行器与报告。

- 每次处理生成独立 run_id，报告与 JSON 结果写入独立目录，不覆盖历史结果。
- ERROR 存在时 blocked=True，数据不得进入后续流程。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

from data_engine.provenance import new_run_id
from data_engine.schemas import (
    AssayRow,
    CollarRow,
    DensityRow,
    LithologyRow,
    StructureRow,
    SurveyRow,
)
from . import rules
from .rules import Finding


@dataclass
class QAQCResult:
    run_id: str
    findings: list[Finding] = field(default_factory=list)
    algorithm_version: str = "qaqc-rules-1.0"
    parameters: dict[str, Any] = field(default_factory=dict)
    source_manifest: list[dict[str, Any]] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        c = {"ERROR": 0, "WARNING": 0, "INFO": 0}
        for f in self.findings:
            c[f.severity] = c.get(f.severity, 0) + 1
        return c

    @property
    def blocked(self) -> bool:
        return self.counts["ERROR"] > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "algorithm_version": self.algorithm_version,
            "parameters": self.parameters,
            "counts": self.counts,
            "blocked": self.blocked,
            "source_manifest": self.source_manifest,
            "findings": [f.to_dict() for f in self.findings],
        }

    def save(self, out_dir: str | Path) -> tuple[Path, Path]:
        """保存 QA/QC 报告（Markdown + JSON）到独立 run 目录。"""
        out_dir = Path(out_dir) / self.run_id
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / "qaqc_report.md"
        json_path = out_dir / "qaqc_results.json"
        md_path.write_text(self.to_markdown(), encoding="utf-8")
        json_path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        return md_path, json_path

    def to_markdown(self) -> str:
        c = self.counts
        lines = [
            "# GeoLab — QA/QC 报告",
            "",
            f"- run_id: `{self.run_id}`",
            f"- 规则版本: {self.algorithm_version}",
            f"- 生成时间: {datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}",
            f"- 严重度统计: ERROR {c['ERROR']} / WARNING {c['WARNING']} / INFO {c['INFO']}",
            f"- 结论: **{'阻断（存在 ERROR）' if self.blocked else '通过（可进入后续流程）'}**",
            "",
            "## 参数",
            "",
            "```json",
            json.dumps(self.parameters, ensure_ascii=False, indent=2, default=str),
            "```",
            "",
            "## 输入文件（SHA-256）",
            "",
        ]
        if self.source_manifest:
            lines.append("| 文件 | SHA-256 | 大小 (B) |")
            lines.append("|---|---|---|")
            for m in self.source_manifest:
                lines.append(f"| {m['path']} | `{m['sha256']}` | {m['size_bytes']} |")
        else:
            lines.append("（无）")
        lines += ["", "## 检查结果", ""]
        if not self.findings:
            lines.append("无任何发现。")
        else:
            lines.append("| 规则 | 严重度 | 表 | Hole_ID | 信息 |")
            lines.append("|---|---|---|---|---|")
            for f in sorted(self.findings, key=lambda x: (x.severity != "ERROR",
                                                          x.severity != "WARNING",
                                                          x.rule_id)):
                lines.append(
                    f"| {f.rule_id} | {f.severity} | {f.table} | {f.hole_id} | "
                    f"{f.message.replace('|', '/')} |"
                )
        return "\n".join(lines) + "\n"


def run_qaqc(
    collars: Sequence[CollarRow],
    surveys: Sequence[SurveyRow],
    lithologies: Sequence[LithologyRow],
    assays: Sequence[AssayRow],
    structures: Sequence[StructureRow],
    densities: Sequence[DensityRow],
    *,
    assay_parse_errors: Sequence[dict[str, Any]] = (),
    collar_parse_errors: Sequence[dict[str, Any]] = (),
    source_manifest: Optional[list[dict[str, Any]]] = None,
    parameters: Optional[dict[str, Any]] = None,
    run_id: Optional[str] = None,
) -> QAQCResult:
    """执行全部 QA/QC 规则，返回结果对象。"""
    collars = list(collars)
    collar_map = {c.hole_id: c for c in collars}

    findings: list[Finding] = []
    findings += rules.check_duplicate_hole_ids(collars)
    findings += rules.check_collar_coordinates(collars)
    findings += rules.check_collar_total_depth(collars, collar_parse_errors)
    findings += rules.check_crs(collars)
    findings += rules.check_survey_md_monotonic(surveys)
    findings += rules.check_survey_azimuth(surveys)
    findings += rules.check_survey_inclination(surveys)
    findings += rules.check_lithology(lithologies, collar_map)
    findings += rules.check_assay_intervals(assays, collar_map)
    findings += rules.check_sample_id_duplicates(assays)
    findings += rules.check_assay_values(assays, assay_parse_errors)
    findings += rules.check_assay_below_detection(assays)
    findings += rules.check_assay_unit_consistency(assays)
    findings += rules.check_structure_depth(structures, collar_map)
    findings += rules.check_density_unit_consistency(densities)

    return QAQCResult(
        run_id=run_id or new_run_id(prefix="QC"),
        findings=findings,
        parameters=parameters or {
            "n_collars": len(collars),
            "n_surveys": len(list(surveys)),
            "n_lithologies": len(list(lithologies)),
            "n_assays": len(list(assays)),
            "n_structures": len(list(structures)),
            "n_densities": len(list(densities)),
            "n_assay_parse_errors": len(list(assay_parse_errors)),
            "n_collar_parse_errors": len(list(collar_parse_errors)),
        },
        source_manifest=source_manifest or [],
    )
