"""GeoLab — 吨位与金属量模块（Phase 3H）。

纪律：
- 仅使用 is_active=True 且 is_leaf=True 的末级块体，禁止父块与子块重复计量；
- Tonnage = Block Volume × Bulk Density（t/m³；密度缺失 → tonnage=None）；
- 混合域块体按域体积占比分域：Domain Volume = Block Volume × Fraction，
  Domain Tonnage = Domain Volume × Domain Density；各域结果单独保留；
- 金属量：品位百分数 → Metal = Tonnes × Grade/100；
  g/t 或 ppm → Metal = Tonnes × Grade/1,000,000；
- 品位取 3G-2 域级估值（block_domain_estimates）；缺失 → metal=None；
- 域体积和与块体积守恒校验（容差内，超差块标记）。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Optional, Sequence

import numpy as np
import pandas as pd

from .schemas import (DENSITY_NULL_DOMAIN_UNKNOWN, DENSITY_NULL_NO_DATA,
                      DENSITY_NULL_UNASSIGNED, GRADE_UNIT_GT,
                      GRADE_UNIT_PERCENT, GRADE_UNIT_PPM, DomainMetalRecord,
                      DomainResourceRecord, DomainResourceSummary)

UNASSIGNED_DOMAINS = ("UNASSIGNED", "DOMAIN_CONFLICT")


def _metal_from_grade(tonnage: Optional[float], grade: Optional[float],
                      grade_unit: str) -> Optional[float]:
    if tonnage is None or grade is None or not np.isfinite(grade):
        return None
    if grade_unit == GRADE_UNIT_PERCENT:
        return float(tonnage * grade / 100.0)
    if grade_unit in (GRADE_UNIT_GT, GRADE_UNIT_PPM):
        return float(tonnage * grade / 1_000_000.0)
    raise ValueError(f"未知品位单位 {grade_unit}（percent | g/t | ppm）")


def compute_domain_resources(blocks: pd.DataFrame,
                             fractions: pd.DataFrame,
                             density_map: dict[str, float],
                             density_basis: str, density_method: str,
                             run_id: str,
                             volume_tol: float = 1e-6
                             ) -> tuple[list[DomainResourceRecord], dict]:
    """块 × 域资源记录（吨位）。只处理 active leaf 块体。

    blocks 须含 is_active/is_leaf/block_volume/block_id 列；
    fractions 须含 block_id/domain_id/volume_fraction 列。
    返回 (records, 守恒审计报告)。
    """
    if "is_active" not in blocks.columns or "is_leaf" not in blocks.columns:
        raise KeyError("blocks 须含 is_active/is_leaf 列")
    leaves = blocks[blocks["is_active"].astype(bool)
                    & blocks["is_leaf"].astype(bool)]
    n_skipped_inactive = len(blocks) - len(leaves)
    records: list[DomainResourceRecord] = []
    volume_mismatch: list[str] = []
    n_blocks_processed = 0
    for _, b in leaves.iterrows():
        bid = str(b["block_id"])
        volume = float(b["block_volume"])
        sub = fractions[fractions["block_id"] == bid]
        if sub.empty:
            continue
        frac_sum = float(sub["volume_fraction"].sum())
        if abs(frac_sum - 1.0) > volume_tol:
            volume_mismatch.append(bid)
        n_blocks_processed += 1
        for _, f in sub.iterrows():
            dom = str(f["domain_id"])
            frac = float(f["volume_fraction"])
            eff_vol = volume * frac
            if dom in UNASSIGNED_DOMAINS:
                records.append(DomainResourceRecord(
                    block_id=bid, domain_id=dom, volume_fraction=frac,
                    effective_volume=eff_vol, density=None,
                    density_basis=density_basis, density_method=density_method,
                    tonnage=None, density_status=DENSITY_NULL_UNASSIGNED,
                    run_id=run_id))
                continue
            density = density_map.get(dom)
            if density is None:
                records.append(DomainResourceRecord(
                    block_id=bid, domain_id=dom, volume_fraction=frac,
                    effective_volume=eff_vol, density=None,
                    density_basis=density_basis, density_method=density_method,
                    tonnage=None,
                    density_status=(DENSITY_NULL_DOMAIN_UNKNOWN
                                    if dom not in density_map
                                    else DENSITY_NULL_NO_DATA),
                    run_id=run_id))
                continue
            records.append(DomainResourceRecord(
                block_id=bid, domain_id=dom, volume_fraction=frac,
                effective_volume=eff_vol, density=density,
                density_basis=density_basis, density_method=density_method,
                tonnage=eff_vol * density, density_status="ASSIGNED",
                run_id=run_id))
    audit = {
        "n_blocks_input": len(blocks),
        "n_active_leaves": int(len(leaves)),
        "n_skipped_inactive": int(n_skipped_inactive),
        "n_blocks_processed": n_blocks_processed,
        "n_fraction_sum_mismatch": len(volume_mismatch),
        "fraction_sum_mismatch_blocks": volume_mismatch[:20],
        "conserved": len(volume_mismatch) == 0,
    }
    return records, audit


def compute_domain_metals(resources: Sequence[DomainResourceRecord],
                          domain_estimates: pd.DataFrame,
                          grade_units: dict[str, str],
                          run_id: str) -> list[DomainMetalRecord]:
    """块 × 域 × 元素金属量（品位取域级估值，OK 之外不计）。"""
    by_key = {(str(r["block_id"]), str(r["estimation_domain_id"]),
               str(r["analyte"])): r for _, r in domain_estimates.iterrows()}
    tonnage_by_key = {(r.block_id, r.domain_id): r.tonnage for r in resources}
    out: list[DomainMetalRecord] = []
    for r in resources:
        for analyte, unit in grade_units.items():
            est = by_key.get((r.block_id, r.domain_id, analyte))
            grade = None
            source = "NULL_NO_ESTIMATE"
            if est is not None and est["estimation_status"] == "OK":
                grade = float(est["estimated_grade"])
                source = "DOMAIN_ESTIMATE"
            tonnage = tonnage_by_key[(r.block_id, r.domain_id)]
            out.append(DomainMetalRecord(
                block_id=r.block_id, domain_id=r.domain_id, analyte=analyte,
                grade=grade, grade_unit=unit, grade_source=source,
                tonnage=tonnage,
                metal_tonnes=_metal_from_grade(tonnage, grade, unit),
                run_id=run_id))
    return out


def aggregate_domain_summaries(resources: Sequence[DomainResourceRecord],
                               metals: Sequence[DomainMetalRecord],
                               run_id: str) -> list[DomainResourceSummary]:
    """域级汇总（吨位、吨位加权平均品位、金属量、NULL 统计）。"""
    res_df = pd.DataFrame([asdict(r) for r in resources])
    metal_df = pd.DataFrame([asdict(m) for m in metals])
    out: list[DomainResourceSummary] = []
    for dom, sub in res_df.groupby("domain_id", sort=True):
        n_null = int(sub["tonnage"].isna().sum())
        total_vol = float(sub["effective_volume"].sum())
        total_ton = (float(sub["tonnage"].sum())
                     if sub["tonnage"].notna().any() else None)
        grade_sum, metal_sum, n_null_metal = {}, {}, {}
        msub = metal_df[metal_df["domain_id"] == dom]
        for analyte, msub_a in msub.groupby("analyte"):
            ok = msub_a.dropna(subset=["grade", "metal_tonnes"])
            n_null_metal[analyte] = int(len(msub_a) - len(ok))
            if ok.empty:
                grade_sum[analyte] = None
                metal_sum[analyte] = None
                continue
            w = ok["tonnage"].to_numpy(dtype=float)
            if w.sum() > 0:
                grade_sum[analyte] = float(
                    (ok["grade"].to_numpy(dtype=float) * w).sum() / w.sum())
            else:
                grade_sum[analyte] = None
            metal_sum[analyte] = float(ok["metal_tonnes"].sum())
        out.append(DomainResourceSummary(
            domain_id=str(dom), n_blocks=int(sub["block_id"].nunique()),
            total_volume=total_vol, total_tonnage=total_ton,
            n_null_density_blocks=n_null, grade=grade_sum, metal=metal_sum,
            n_null_metal=n_null_metal, run_id=run_id))
    return out


def total_summary(summaries: Sequence[DomainResourceSummary],
                  exclude_domains: Sequence[str] = UNASSIGNED_DOMAINS
                  ) -> dict:
    """全域汇总（仅计有真实密度与品位的域；UNASSIGNED 不计吨位）。"""
    total_vol = 0.0
    total_ton = 0.0
    n_blocks = 0
    n_null_density = 0
    metal: dict[str, float] = {}
    grade: dict[str, float] = {}
    ton_by_analyte: dict[str, float] = {}
    n_null_metal: dict[str, int] = {}
    for s in summaries:
        if s.domain_id in exclude_domains:
            continue
        total_vol += s.total_volume
        n_blocks += s.n_blocks
        n_null_density += s.n_null_density_blocks
        if s.total_tonnage is not None:
            total_ton += s.total_tonnage
        for a, m in s.metal.items():
            if m is None:
                continue
            metal[a] = metal.get(a, 0.0) + m
            # 吨位加权品位需要该域该元素的品位与吨位
            if s.grade.get(a) is not None and s.total_tonnage is not None:
                grade[a] = (grade.get(a, 0.0)
                            + s.grade[a] * s.total_tonnage)
                ton_by_analyte[a] = ton_by_analyte.get(a, 0.0) + s.total_tonnage
            n_null_metal[a] = n_null_metal.get(a, 0) + s.n_null_metal.get(a, 0)
    for a, t in ton_by_analyte.items():
        if t > 0:
            grade[a] = grade[a] / t
        else:
            grade[a] = None
    return {"total_volume_m3": total_vol, "total_tonnage_t": total_ton,
            "n_blocks": n_blocks, "n_null_density_blocks": n_null_density,
            "average_grade": grade, "metal_tonnes": metal,
            "n_null_metal": n_null_metal}


def resources_to_frame(records: Sequence[DomainResourceRecord]) -> pd.DataFrame:
    return pd.DataFrame([asdict(r) for r in records])


def metals_to_frame(records: Sequence[DomainMetalRecord]) -> pd.DataFrame:
    return pd.DataFrame([asdict(m) for m in records])


def summaries_to_frame(summaries: Sequence[DomainResourceSummary]
                       ) -> pd.DataFrame:
    rows = []
    for s in summaries:
        d = asdict(s)
        d["grade"] = {k: v for k, v in d["grade"].items()}
        rows.append(d)
    return pd.DataFrame(rows)
