"""GeoLab — 密度模块（Phase 3H）。

职责：
- 密度样品按域统计（均值/标准差/CV/极值）；
- 异常检查（物理范围 + 域内统计 k·σ，只标记不删除）；
- 域密度赋值：经审核域平均（显式参数）或样品统计均值；
- NULL 纪律：无真实密度数据的域 → density=None，禁止自动填入假设值；
- 区分密度口径（干体积密度 vs 其他），全部输出记录 basis 与单位。

输入约定：密度样品 DataFrame 列须含 hole_id/sample_id/from_depth/
to_depth/density/density_unit/measurement_method，可选 density_basis 与
分组列（estimation_domain_id / lithology_domain_id / x/y/z）。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Optional

import numpy as np
import pandas as pd

from .schemas import (DENSITY_BASIS_DRY_BULK, DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
                      DENSITY_METHOD_DOMAIN_MEAN_SAMPLES, DENSITY_NULL_NO_DATA,
                      DensityAssignmentRecord, DensityConfig,
                      DensityDomainStats)


def density_frame_stats(frame: pd.DataFrame, domain_column: str,
                        density_column: str = "density",
                        density_basis: str = DENSITY_BASIS_DRY_BULK,
                        density_unit: str = "t/m3") -> list[DensityDomainStats]:
    """按域统计密度样品（描述统计，不修改样品）。"""
    if frame is None or frame.empty:
        return []
    if domain_column not in frame.columns:
        raise KeyError(f"缺少分组列 {domain_column}")
    out = []
    for dom, sub in frame.groupby(domain_column, dropna=False):
        vals = pd.to_numeric(sub[density_column], errors="coerce")
        vals = vals[np.isfinite(vals)]
        if vals.empty:
            continue
        dom_id = str(dom)
        out.append(DensityDomainStats(
            domain_id=dom_id, n=int(vals.size), mean=float(vals.mean()),
            std=float(vals.std(ddof=1)) if vals.size > 1 else 0.0,
            cv=float(vals.std(ddof=1) / vals.mean()) if vals.size > 1
            and vals.mean() > 0 else np.nan,
            min=float(vals.min()), max=float(vals.max()),
            density_basis=density_basis, density_unit=density_unit))
    return out


def flag_density_outliers(frame: pd.DataFrame, domain_column: str,
                          config: DensityConfig,
                          density_column: str = "density"
                          ) -> tuple[pd.DataFrame, dict]:
    """密度异常检查：物理范围 + 域内 k·σ。只打标（is_statistical_outlier /
    is_physical_outlier），不删除、不截断。返回 (带标记 frame, 汇总)。"""
    df = frame.copy()
    df["is_statistical_outlier"] = False
    df["is_physical_outlier"] = False
    lo, hi = config.physical_bounds
    df["is_physical_outlier"] = (~df[density_column].between(lo, hi))
    summary: dict[str, dict] = {}
    for dom, sub in df.groupby(domain_column, dropna=False):
        vals = pd.to_numeric(sub[density_column], errors="coerce")
        n_phys = int(sub["is_physical_outlier"].sum())
        n_stat = 0
        if vals.notna().sum() > 2 and vals.std(ddof=1) > 0:
            mu, sd = vals.mean(), vals.std(ddof=1)
            mask = (vals - mu).abs() > config.outlier_k * sd
            idx = sub.index[mask]
            df.loc[idx, "is_statistical_outlier"] = True
            n_stat = int(mask.sum())
        summary[str(dom)] = {"n": int(vals.notna().sum()),
                             "n_statistical_outliers": n_stat,
                             "n_physical_outliers": n_phys}
    return df, summary


def assign_domain_densities(stats: list[DensityDomainStats],
                            config: DensityConfig,
                            run_id: str = "") -> list[DensityAssignmentRecord]:
    """按配置生成域密度赋值记录（全链路记录来源与统计）。"""
    config.validate()
    by_domain = {s.domain_id: s for s in stats}
    records: list[DensityAssignmentRecord] = []
    if config.method == DENSITY_METHOD_AUDITED_DOMAIN_MEAN:
        # 经审核的域平均密度：只接受显式参数；缺失域 → None（不假设）
        domains = sorted(set(config.audited_domain_densities)
                         | set(by_domain))
        for dom in domains:
            density = config.audited_domain_densities.get(dom)
            s = by_domain.get(dom)
            records.append(DensityAssignmentRecord(
                domain_id=dom, density=density,
                density_basis=config.density_basis,
                density_unit=config.density_unit,
                method=config.method,
                source="user-audited domain mean parameter",
                n_samples=s.n if s else None,
                sample_mean=s.mean if s else None,
                sample_std=s.std if s else None,
                audited=True, reviewer=config.reviewer,
                note=config.audited_note, run_id=run_id))
    else:  # DOMAIN_MEAN_FROM_SAMPLES
        for s in sorted(stats, key=lambda x: x.domain_id):
            records.append(DensityAssignmentRecord(
                domain_id=s.domain_id, density=s.mean,
                density_basis=s.density_basis, density_unit=s.density_unit,
                method=config.method,
                source="density samples domain mean",
                n_samples=s.n, sample_mean=s.mean, sample_std=s.std,
                audited=False, reviewer="",
                note=(f"由 {s.n} 个密度样品按域统计；异常值已标记未剔除"
                      f"（物理 {s.n_physical_outliers} / 统计 "
                      f"{s.n_statistical_outliers}）"), run_id=run_id))
    return records


def density_map(records: list[DensityAssignmentRecord]) -> dict[str, float]:
    """{domain_id: density}；缺失域（None）不进入 map（保持 NULL 纪律）。"""
    return {r.domain_id: r.density for r in records if r.density is not None}


def records_to_frame(records: list[DensityAssignmentRecord]) -> pd.DataFrame:
    return pd.DataFrame([asdict(r) for r in records])


def stats_to_frame(stats: list[DensityDomainStats]) -> pd.DataFrame:
    return pd.DataFrame([asdict(s) for s in stats])
