"""GeoLab — 边界品位分析模块（Phase 3H）。

- 可配置多个 Cut-off（测试参数，不代表经济边界）；
- 输出每个 Cut-off：矿石吨位、吨位加权平均品位、金属量、块数、域分布；
- 支持按元素独立分析与按地质域单独统计；
- 生成吨位-品位曲线与金属量曲线；
- **不自动假定经济边界品位，不自动把技术边界品位称为经济可采边界品位**。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Optional, Sequence

import numpy as np
import pandas as pd

from .schemas import CutoffResult

SCOPE_BLOCK = "BLOCK"      # 以块合成品位选矿（整块吨位计入）
SCOPE_DOMAIN = "DOMAIN"    # 以域品位选矿（仅该域吨位计入）


def cutoff_analysis(block_records: pd.DataFrame,
                    domain_records: pd.DataFrame,
                    domain_metals: pd.DataFrame,
                    analyte: str, grade_unit: str,
                    cutoffs: Sequence[float],
                    scope: str = SCOPE_BLOCK,
                    domain_filter: Optional[str] = None,
                    run_id: str = "") -> list[CutoffResult]:
    """边界品位分析。

    block_records：块级记录（block_id、tonnage 总量、合成品位）。
    domain_records：块×域（block_id、domain_id、tonnage）。
    domain_metals：块×域×元素（block_id、domain_id、analyte、
                    metal_tonnes、grade）。

    scope=BLOCK：以块合成品位 ≥ cutoff 选矿，整块吨位计入；
    scope=DOMAIN：以域品位 ≥ cutoff 选域，仅该域吨位计入。
    domain_filter：非 None 时只统计该域（scope=DOMAIN 时常用）。
    """
    results: list[CutoffResult] = []
    if domain_filter is not None and scope != SCOPE_DOMAIN:
        raise ValueError("domain_filter 仅用于 scope=DOMAIN")
    for c in cutoffs:
        res = _cutoff_single(block_records, domain_records, domain_metals,
                             analyte, grade_unit, c, scope, domain_filter,
                             run_id)
        results.append(res)
    return results


def _cutoff_single(block_records: pd.DataFrame,
                   domain_records: pd.DataFrame,
                   domain_metals: pd.DataFrame,
                   analyte: str, grade_unit: str, cutoff: float,
                   scope: str, domain_filter: Optional[str],
                   run_id: str) -> CutoffResult:
    metals = domain_metals[domain_metals["analyte"] == analyte].copy()
    if scope == SCOPE_BLOCK:
        # 块合成品位筛选
        sel_blocks = set(block_records[
            block_records["grade"] >= cutoff]["block_id"])
        sub = domain_records[domain_records["block_id"].isin(sel_blocks)]
        msub = metals[metals["block_id"].isin(sel_blocks)]
        n_blocks = int(len(sel_blocks))
        scope_value = "ALL"
        note = ("BLOCK 口径：以块合成品位选矿（整块吨位计入）；"
                "cutoff 为测试参数，不构成经济边界结论")
    else:  # SCOPE_DOMAIN
        grades = metals[metals["grade"].notna()].copy()
        if domain_filter is not None:
            grades = grades[grades["domain_id"] == domain_filter]
        sel_keys = set(zip(grades[grades["grade"] >= cutoff]["block_id"],
                           grades[grades["grade"] >= cutoff]["domain_id"]))
        sub = domain_records[[(b, d) in sel_keys for b, d in
                              zip(domain_records["block_id"],
                                  domain_records["domain_id"])]]
        msub = metals[[(b, d) in sel_keys for b, d in
                       zip(metals["block_id"], metals["domain_id"])]]
        n_blocks = int(sub["block_id"].nunique()) if not sub.empty else 0
        scope_value = domain_filter or "ALL"
        note = ("DOMAIN 口径：以域品位选矿（仅该域吨位计入）；"
                "cutoff 为测试参数，不构成经济边界结论")
    ore_tonnage: Optional[float]
    if sub.empty:
        ore_tonnage = 0.0          # 无块通过 cutoff（区别于 NULL=数据缺失）
    else:
        ore_tonnage = (float(sub["tonnage"].sum())
                       if sub["tonnage"].notna().any() else None)
    avg_grade = None
    if ore_tonnage is not None and not msub.empty:
        key_t = {(r.block_id, r.domain_id): r.tonnage
                 for r in sub.itertuples(index=False)}
        key_g = {(r.block_id, r.domain_id): r.grade
                 for r in msub.itertuples(index=False)}
        num = 0.0
        den = 0.0
        for k, grad in key_g.items():
            if grad is None or not np.isfinite(grad):
                continue
            t = key_t.get(k)
            if t is not None and np.isfinite(t):
                num += t * grad
                den += t
        avg_grade = float(num / den) if den > 0 else None
    metal_total = (float(msub["metal_tonnes"].sum())
                   if msub["metal_tonnes"].notna().any() else None)
    if sub.empty:
        metal_total = 0.0          # 无块通过 cutoff（区别于 NULL=数据缺失）
    domain_tonnage = {}
    domain_n_blocks = {}
    for dom, dsub in sub.groupby("domain_id"):
        domain_tonnage[str(dom)] = (float(dsub["tonnage"].sum())
                                    if dsub["tonnage"].notna().any()
                                    else None)
        domain_n_blocks[str(dom)] = int(dsub["block_id"].nunique())
    return CutoffResult(
        analyte=analyte, cutoff=float(cutoff), grade_unit=grade_unit,
        scope=scope, scope_value=scope_value,
        ore_tonnage=ore_tonnage, average_grade=avg_grade,
        metal_tonnes=metal_total, n_blocks=n_blocks,
        domain_tonnage=domain_tonnage, domain_n_blocks=domain_n_blocks,
        note=note, run_id=run_id)


def cutoff_results_to_frame(results: Sequence[CutoffResult]) -> pd.DataFrame:
    return pd.DataFrame([asdict(r) for r in results])
