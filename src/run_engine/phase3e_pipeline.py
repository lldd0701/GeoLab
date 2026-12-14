"""GeoLab — Phase 3E 演示管线：矿化域 → 组合样 → 品位统计。

使用 tests/fixtures 人工合成数据（非真实矿床数据）。

输出：
- data/processed/domains/<run_id>/      域定义（按类型）与版本历史
- data/processed/composites/<run_id>/   组合样 Parquet + CSV + 异常日志
- outputs/reports/grade_statistics/<run_id>/  统计报告 + 直方图/累积频率图
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pandas as pd

from compositing_engine import CompositeConfig, run_compositing, save_composites
from compositing_engine.composite import PROCESSING_VERSION
from data_engine.provenance import file_manifest, new_run_id
from data_engine.readers import read_assay_csv
from domain_engine import DomainRegistry
from domain_engine.schemas import DomainRow
from grade_statistics_engine.report import build_report

FIX = PROJECT_ROOT / "tests" / "fixtures"


def load_domains() -> DomainRegistry:
    reg = DomainRegistry()
    df = pd.read_csv(FIX / "domains_definition.csv", dtype=str).fillna("")
    for _, r in df.iterrows():
        reg.add_domain(DomainRow(
            domain_id=r["domain_id"], domain_name=r["domain_name"],
            domain_type=r["domain_type"], domain_code=r["domain_code"],
            description=r["description"],
            parent_domain_id=r["parent_domain_id"] or None,
            source_type=r["source_type"],
            source_reference=r["source_reference"],
            confidence=r["confidence"],
        ))
    dfi = pd.read_csv(FIX / "estimation_domains.csv", dtype=str).fillna("")
    for _, r in dfi.iterrows():
        reg.assign_interval(str(r["hole_id"]), float(r["from_depth"]),
                            float(r["to_depth"]), str(r["domain_id"]),
                            confidence=str(r["confidence"]))
    # 岩性编码映射演示（合成岩性区间）
    reg.assign_from_lithology(
        "DH-001",
        [(0, 20, "OVB"), (20, 150, "SKN"), (150, 193, "POR")],
        {"OVB": "LD-01", "SKN": "LD-02", "POR": "LD-03"},
    )
    return reg


def main() -> dict:
    run_id = new_run_id("E3")
    print(f"[Phase3E] run_id = {run_id}")

    inputs = [FIX / "domains_definition.csv",
              FIX / "estimation_domains.csv",
              FIX / "assay_multielement.csv"]
    manifest = file_manifest(inputs)

    registry = load_domains()
    domain_dir = PROJECT_ROOT / "data" / "processed" / "domains" / run_id
    registry.save(domain_dir)

    assay_rows, parse_errors = read_assay_csv(FIX / "assay_multielement.csv")
    if parse_errors:
        print(f"[Phase3E] WARNING: assay parse errors = {len(parse_errors)}")

    config = CompositeConfig(
        composite_length_m=10,
        composite_origin=0,
        minimum_coverage=0.0,
        residual_policy="retain",
        domain_boundary_policy="hard",
        below_detection_policy="exclude",
        analyte="Mo",
        target_unit="",
    )
    analytes = ["Mo", "Cu", "Re", "Au", "Ag"]
    result = run_compositing(assay_rows, registry, config, run_id,
                             analytes=analytes)
    paths = save_composites(
        result, PROJECT_ROOT / "data" / "processed" / "composites")

    # 品位统计（对每种元素 × 全数据 与 分估值域）
    comp_df = pd.read_parquet(paths["parquet"])
    records: dict[str, dict] = {}
    for analyte in analytes:
        sub = comp_df[comp_df["analyte"] == analyte].dropna(subset=["grade"])
        if sub.empty:
            continue
        records[f"{analyte}_all"] = {
            "analyte": analyte,
            "unit": sub["unit"].iloc[0],
            "values": sub["grade"].tolist(),
            "lengths": sub["valid_length"].tolist(),
            "label": f"{analyte} 品位统计（全部估值域）",
        }
        for dom, g in sub.groupby("estimation_domain_id"):
            records[f"{analyte}_{dom}"] = {
                "analyte": analyte,
                "unit": sub["unit"].iloc[0],
                "values": g["grade"].tolist(),
                "lengths": g["valid_length"].tolist(),
                "label": f"{analyte} 品位统计（{dom}）",
            }

    report_dir = PROJECT_ROOT / "outputs" / "reports" / "grade_statistics" / run_id
    report_path = build_report(
        report_dir, run_id, records,
        {"n_composites": len(comp_df),
         "composite_length_m": config.composite_length_m,
         "source": "合成演示数据（tests/fixtures，非真实矿床数据）"},
    )

    meta = {
        "phase": "3E",
        "run_id": run_id,
        "processing_version": PROCESSING_VERSION,
        "input_files": manifest,
        "config": config.__dict__,
        "analytes": analytes,
        "n_composites": len(result.rows),
        "n_anomalies": len(result.anomalies),
        "anomaly_summary": {},
        "outputs": {
            "domains": [str(p) for p in domain_dir.glob("*.json")],
            "composites_parquet": str(paths["parquet"]),
            "composites_csv": str(paths["csv"]),
            "anomalies": str(paths["anomalies"]),
            "report": str(report_path),
        },
    }
    for a in result.anomalies:
        key = f"{a.code}:{a.level}"
        meta["anomaly_summary"][key] = meta["anomaly_summary"].get(key, 0) + 1

    import json
    meta_path = report_dir / "run_meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2,
                                    default=str), encoding="utf-8")
    print(f"[Phase3E] composites = {len(result.rows)}, "
          f"anomalies = {len(result.anomalies)}")
    print(f"[Phase3E] report = {report_path}")
    return meta


if __name__ == "__main__":
    main()
