"""GeoLab — 资源分类证据模块（Phase 3H）。

职责：**只记录证据与人工确认，不自动确定资源类别。**

证据清单（全部必填）：
- 钻孔空间分布（孔位、名义间距统计）；
- 样品密度（每域样品数与单位体积样品数）；
- 地质域连续性（域体积占比、混合域块比例）；
- 变异函数与估值参数（模型、块金、基台、变程、邻域、离散分辨率）；
- 克里金方差（分域统计）；
- 搜索邻域样品数量（均值/中位/分位）；
- 留孔交叉验证表现（fixed-variogram，分域）；
- 地质解释可信度（文字说明）；
- 密度数据质量（样品数、异常率、覆盖域）。

纪律：
- 不得仅凭钻孔间距或克里金方差自动确定资源类别；
- 分类须符合项目选用的适用报告规范，并由合资格专业人士（QP）审核；
- 本阶段不计算储量、不自动生成经济可采结论；
- 人工确认记录类别必须显式给出（禁止从证据自动推导）。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

import pandas as pd

from .schemas import (CLASS_STATUS_PENDING, ClassificationEvidence,
                      ClassificationRecord)


def evidence_to_dict(ev: ClassificationEvidence) -> dict:
    return asdict(ev)


def save_evidence(ev: ClassificationEvidence, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(ev), ensure_ascii=False, indent=2,
                            default=str), encoding="utf-8")
    return p


def confirm_classification(evidence: ClassificationEvidence, category: str,
                           basis: str, reviewer: str,
                           reviewer_role: str = "QP",
                           notes: Optional[Sequence[str]] = None,
                           now: Optional[datetime] = None
                           ) -> ClassificationRecord:
    """人工确认资源分类（类别必须显式提供，禁止自动推导）。"""
    if not isinstance(category, str) or not category.strip():
        raise ValueError(
            "资源类别必须由用户显式提供；禁止从证据自动推导分类")
    if not evidence.complete():
        raise ValueError("分类证据不齐全，禁止确认分类"
                         f"（缺失项检查见 {evidence.__class__.__name__}）")
    if not reviewer.strip():
        raise ValueError("审核人必须记录")
    ts = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    return ClassificationRecord(
        evidence_run_id=evidence.run_id, category=category.strip(),
        basis=basis.strip(), reviewer=reviewer.strip(),
        reviewer_role=reviewer_role, status=CLASS_STATUS_PENDING
        if reviewer_role != "QP" else "CONFIRMED_BY_QP",
        reviewed_at=ts, notes=list(notes or []))


def records_to_frame(records: Sequence[ClassificationRecord]) -> pd.DataFrame:
    return pd.DataFrame([asdict(r) for r in records])
