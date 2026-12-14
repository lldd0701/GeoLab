"""GeoLab — 固定长度组合样算法（长度加权）。

核心公式：
    Composite Grade = Σ(Grade × Overlap Length) / Σ(Valid Overlap Length)

原则：
- 按孔、按估值域独立组合；组合样绝不跨越估值域边界。
- 原始样品跨估值域 → MIXED_DOMAIN，从组合中排除并记录，不拆分品位、不自动选域。
- 缺失区间：不补零、不桥接；覆盖率不足的组合样按 minimum_coverage 处理。
- 低于检出限：按策略 exclude / half_detection_limit / detection_limit_div_sqrt2 /
  detection_limit 处理（默认 exclude），不修改原始 Assay 数据。
- 残余短组合样：retain（默认）/ merge_backward（满足条件时）/ exclude，均记录。
- 原始区间重叠：记录异常，重叠部分只计一次。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Optional

from data_engine.schemas import AssayRow
from domain_engine.registry import MIXED, UNASSIGNED, DomainRegistry
from .units import UnitError, convert, default_target_unit

PROCESSING_VERSION = "compositing-1.0"


@dataclass
class CompositeConfig:
    composite_length_m: float
    composite_origin: float = 0.0
    minimum_coverage: float = 0.0
    residual_policy: str = "retain"          # retain | merge_backward | exclude
    domain_boundary_policy: str = "hard"     # 固定：组合样不跨估值域
    below_detection_policy: str = "exclude"  # exclude | half_detection_limit | detection_limit_div_sqrt2 | detection_limit
    analyte: str = "Mo"
    target_unit: str = ""
    merge_max_ratio: float = 1.5             # merge_backward 条件：合并后长度 <= L * merge_max_ratio


@dataclass
class CompositeRow:
    composite_id: str
    hole_id: str
    from_depth: float
    to_depth: float
    composite_length: float
    valid_length: float
    coverage_ratio: float
    analyte: str
    grade: Optional[float]
    unit: str
    estimation_domain_id: str
    source_sample_ids: list[str]
    below_detection_method: str
    processing_version: str
    run_id: str

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__,
                "source_sample_ids": "|".join(self.source_sample_ids)}


@dataclass
class Anomaly:
    code: str
    level: str  # ERROR / WARNING / INFO
    hole_id: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class CompositeResult:
    rows: list[CompositeRow]
    anomalies: list[Anomaly]
    config: CompositeConfig
    run_id: str
    unit_records: list[dict[str, Any]] = field(default_factory=list)


def _overlap(a_from: float, a_to: float, b_from: float, b_to: float) -> float:
    return max(0.0, min(a_to, b_to) - max(a_from, b_from))


def _below_detection_value(a: AssayRow, policy: str) -> tuple[Optional[float], str]:
    """低于检出限样品的取值与记录方法（不修改原始数据）。"""
    dl = a.detection_limit
    if policy == "exclude":
        return None, "exclude"
    if dl is None:
        return None, "exclude_no_dl"
    if policy == "half_detection_limit":
        return dl / 2.0, "half_detection_limit"
    if policy == "detection_limit_div_sqrt2":
        return dl / math.sqrt(2.0), "detection_limit_div_sqrt2"
    if policy == "detection_limit":
        return dl, "detection_limit"
    raise ValueError(f"未知低于检出限策略：{policy}")


def _check_overlaps(sorted_samples: list[AssayRow], anomalies: list[Anomaly],
                    hole_id: str) -> list[AssayRow]:
    """检出原始化验区间重叠：重叠部分只计一次（后一样品裁剪），并记录异常。"""
    out: list[AssayRow] = []
    prev_to = -1.0
    for a in sorted_samples:
        if a.from_depth < prev_to:
            anomalies.append(Anomaly(
                "RAW_OVERLAP", "WARNING", hole_id,
                f"原始化验区间重叠：{a.sample_id} [{a.from_depth},{a.to_depth}) "
                f"与前一区间 [{out[-1].from_depth},{out[-1].to_depth}) 重叠",
                {"sample_id": a.sample_id, "prev_sample_id": out[-1].sample_id}))
            if a.to_depth <= prev_to:
                continue  # 完全被覆盖：跳过并记录
            # 部分重叠：裁剪起始（重叠段只计前一样品）
            a = a.model_copy(update={"from_depth": prev_to})
        out.append(a)
        prev_to = max(prev_to, a.to_depth)
    return out


def _residual_mergeable(composites: list[CompositeRow],
                        residual_from: float, residual_to: float,
                        config: CompositeConfig) -> bool:
    if not composites:
        return False
    merged_len = residual_to - composites[-1].from_depth
    return merged_len <= config.composite_length_m * config.merge_max_ratio


def composite_hole(
    hole_id: str,
    assays: list[AssayRow],
    registry: DomainRegistry,
    config: CompositeConfig,
    run_id: str,
    anomalies: list[Anomaly],
    unit_records: list[dict[str, Any]],
) -> list[CompositeRow]:
    """单孔组合。assays 必须为同一 hole_id、同一 analyte。"""
    target_unit = config.target_unit or default_target_unit(config.analyte)

    # 1) 单位标准化：未知单位 → UnitError 阻止组合
    converted: list[tuple[AssayRow, float, dict]] = []
    for a in sorted(assays, key=lambda x: x.from_depth):
        rec = convert(a.value, a.unit, target_unit, config.analyte)
        converted.append((a, rec.converted_value, {
            "hole_id": a.hole_id, "sample_id": a.sample_id, "analyte": a.analyte,
            "original_unit": rec.original_unit, "target_unit": rec.target_unit,
            "factor": rec.factor,
        }))
        unit_records.append(converted[-1][2])

    # 2) 原始区间重叠处理
    samples = _check_overlaps([t[0] for t in converted], anomalies, hole_id)
    by_id = {t[0].sample_id: t[1] for t in converted}
    raw_by_id = {t[0].sample_id: t[0] for t in converted}

    # 3) 缺失区间识别（相邻样品间 gap）
    for a, b in zip(samples, samples[1:]):
        if b.from_depth > a.to_depth + 1e-9:
            anomalies.append(Anomaly(
                "MISSING_INTERVAL", "WARNING", hole_id,
                f"未采样间隔：[{a.to_depth}, {b.from_depth})（不补零、不桥接）",
                {"gap_from": a.to_depth, "gap_to": b.from_depth}))

    # 4) 按估值域分段生成组合样
    results: list[CompositeRow] = []
    idx = 0
    domain_segments: list[tuple[float, float, str]] = []
    for r in registry._intervals:
        if r.hole_id == hole_id and r.domain_type == "ESTIMATION":
            domain_segments.append((r.from_depth, r.to_depth, r.domain_id))
    domain_segments.sort()

    for seg_from, seg_to, domain_id in domain_segments:
        start = max(seg_from, config.composite_origin)
        # 组合网格按 origin 对齐
        k = math.floor((start - config.composite_origin) / config.composite_length_m + 1e-9)
        c_from = config.composite_origin + k * config.composite_length_m
        while c_from < seg_to:
            c_to = min(c_from + config.composite_length_m, seg_to)
            row = _build_composite(
                hole_id, c_from, c_to, domain_id, samples, by_id, raw_by_id,
                config, target_unit, run_id, idx, anomalies,
            )
            if row is not None:
                results.append(row)
            idx += 1
            c_from = c_to

    # 5) 残余处理
    if results and config.residual_policy != "retain":
        last = results[-1]
        is_residual = (last.to_depth - last.from_depth) < config.composite_length_m - 1e-9
        if is_residual:
            if config.residual_policy == "exclude":
                anomalies.append(Anomaly(
                    "RESIDUAL_EXCLUDED", "INFO", hole_id,
                    f"残余短组合样被排除：{last.composite_id} [{last.from_depth},{last.to_depth})",
                    {"composite_id": last.composite_id}))
                results.pop()
            elif config.residual_policy == "merge_backward":
                if _residual_mergeable(results[:-1], last.from_depth, last.to_depth, config):
                    prev = results[-2]
                    merged = _merge_composites(prev, last, samples, by_id, raw_by_id,
                                               config, target_unit, run_id, anomalies)
                    results[-2] = merged
                    results.pop()
                    anomalies.append(Anomaly(
                        "RESIDUAL_MERGED", "INFO", hole_id,
                        f"残余短组合样向后合并：{last.composite_id} → {prev.composite_id}",
                        {"residual_id": last.composite_id, "target_id": prev.composite_id}))
                else:
                    anomalies.append(Anomaly(
                        "RESIDUAL_RETAINED", "INFO", hole_id,
                        f"残余短组合样保留（不满足合并条件）：{last.composite_id}",
                        {"composite_id": last.composite_id}))

    return results


def _build_composite(
    hole_id, c_from, c_to, domain_id, samples, by_id, raw_by_id,
    config, target_unit, run_id, idx, anomalies,
) -> Optional[CompositeRow]:
    """构造单个组合样：长度加权 + 覆盖率 + 检出限策略。"""
    num = 0.0
    den = 0.0
    src: list[str] = []
    bd_methods: set[str] = set()
    for a in samples:
        ov = _overlap(c_from, c_to, a.from_depth, a.to_depth)
        if ov <= 0:
            continue
        raw = raw_by_id[a.sample_id]
        if raw.below_detection:
            value, method = _below_detection_value(raw, config.below_detection_policy)
            bd_methods.add(method)
            if value is None:
                anomalies.append(Anomaly(
                    "BELOW_DL_EXCLUDED", "INFO", hole_id,
                    f"低于检出限样品排除：{a.sample_id}（{config.below_detection_policy}）",
                    {"sample_id": a.sample_id, "dl": raw.detection_limit}))
                continue
        else:
            value = by_id[a.sample_id]
            method = "none"
            bd_methods.add(method)
        num += value * ov
        den += ov
        src.append(a.sample_id)

    valid_length = den
    coverage = valid_length / (c_to - c_from)
    row = CompositeRow(
        composite_id=f"{hole_id}-C{idx:03d}",
        hole_id=hole_id,
        from_depth=c_from, to_depth=c_to,
        composite_length=c_to - c_from,
        valid_length=valid_length,
        coverage_ratio=coverage,
        analyte=config.analyte,
        grade=(num / valid_length) if valid_length > 0 else None,
        unit=target_unit,
        estimation_domain_id=domain_id,
        source_sample_ids=sorted(set(src)),
        below_detection_method="+".join(sorted(bd_methods)),
        processing_version=PROCESSING_VERSION,
        run_id=run_id,
    )
    if valid_length <= 0:
        return None  # 完全未覆盖：丢弃（缺失区间已由 MISSING_INTERVAL 记录）
    if coverage < config.minimum_coverage:
        anomalies.append(Anomaly(
            "LOW_COVERAGE", "WARNING", hole_id,
            f"组合样覆盖率不足被丢弃：{row.composite_id} coverage={coverage:.3f}",
            {"composite_id": row.composite_id, "coverage": coverage}))
        return None
    return row


def _merge_composites(prev, residual, samples, by_id, raw_by_id,
                      config, target_unit, run_id, anomalies):
    """残余向后合并：以合并后区间重算长度加权品位。"""
    merged = _build_composite(
        prev.hole_id, prev.from_depth, residual.to_depth, prev.estimation_domain_id,
        samples, by_id, raw_by_id, config, target_unit, run_id,
        int(prev.composite_id.rsplit("C", 1)[1]), anomalies,
    )
    if merged is None:
        merged = replace(prev)
    merged.composite_id = prev.composite_id
    return merged


def run_compositing(
    assays: list[AssayRow],
    registry: DomainRegistry,
    config: CompositeConfig,
    run_id: str,
    analytes: Optional[list[str]] = None,
) -> CompositeResult:
    """对全部钻孔执行组合（多元素、单孔独立、估值域内独立）。"""
    anomalies: list[Anomaly] = []
    unit_records: list[dict[str, Any]] = []
    rows: list[CompositeRow] = []

    target_analytes = analytes or [config.analyte]
    holes = sorted({a.hole_id for a in assays})

    for analyte in target_analytes:
        cfg = CompositeConfig(**{**config.__dict__, "analyte": analyte,
                                 "target_unit": config.target_unit})
        for hid in holes:
            hole_assays = [a for a in assays if a.hole_id == hid and a.analyte == analyte]
            if not hole_assays:
                anomalies.append(Anomaly(
                    "NO_ASSAYS", "WARNING", hid,
                    f"钻孔无 [{analyte}] 化验数据", {"analyte": analyte}))
                continue
            # 跨估值域 / 未指派域样品：从组合中排除并记录（不拆分、不选域）
            eligible: list[AssayRow] = []
            for a in hole_assays:
                q = registry.query_interval(hid, a.from_depth, a.to_depth, "ESTIMATION")
                if q.status == MIXED:
                    anomalies.append(Anomaly(
                        "MIXED_DOMAIN", "WARNING", hid,
                        f"样品跨估值域被排除（保留混合域状态，不拆分品位、不自动选域）："
                        f"{a.sample_id} 涉及 {q.domain_ids}",
                        {"sample_id": a.sample_id, "domains": q.domain_ids}))
                elif q.status == UNASSIGNED:
                    anomalies.append(Anomaly(
                        "UNASSIGNED_DOMAIN", "WARNING", hid,
                        f"样品不在任何估值域内，被排除：{a.sample_id}",
                        {"sample_id": a.sample_id}))
                else:
                    eligible.append(a)
            rows += composite_hole(hid, eligible, registry, cfg, run_id,
                                   anomalies, unit_records)

    return CompositeResult(rows=rows, anomalies=anomalies, config=config,
                           run_id=run_id, unit_records=unit_records)
