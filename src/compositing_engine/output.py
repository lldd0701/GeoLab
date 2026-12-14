"""GeoLab — 组合样结果输出（Parquet + CSV，版本化，不覆盖旧版本）。"""

from __future__ import annotations

import json
from pathlib import Path

from .composite import Anomaly, CompositeResult

REQUIRED_COLUMNS = [
    "composite_id", "hole_id", "from_depth", "to_depth", "composite_length",
    "valid_length", "coverage_ratio", "analyte", "grade", "unit",
    "estimation_domain_id", "source_sample_ids", "below_detection_method",
    "processing_version", "run_id",
]


def save_composites(result: CompositeResult, out_dir: str | Path) -> dict[str, Path]:
    """保存组合样：<out_dir>/<run_id>/composites.parquet + composites.csv + anomalies.json。"""
    out_dir = Path(out_dir)
    run_dir = out_dir / result.run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    import pandas as pd

    rows = [r.to_dict() for r in result.rows]
    df = pd.DataFrame(rows, columns=REQUIRED_COLUMNS)
    df = df.sort_values(["hole_id", "analyte", "from_depth"]).reset_index(drop=True)

    parquet_path = run_dir / "composites.parquet"
    csv_path = run_dir / "composites.csv"
    df.to_parquet(parquet_path, index=False)
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    anomalies_path = run_dir / "anomalies.json"
    payload = {
        "run_id": result.run_id,
        "config": result.config.__dict__,
        "anomalies": [
            {"code": a.code, "level": a.level, "hole_id": a.hole_id,
             "message": a.message, "context": a.context}
            for a in result.anomalies
        ],
        "unit_records": result.unit_records,
        "n_composites": len(result.rows),
        "n_anomalies": len(result.anomalies),
    }
    anomalies_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")

    return {"parquet": parquet_path, "csv": csv_path, "anomalies": anomalies_path}


def anomaly_summary(result: CompositeResult) -> dict[str, int]:
    counts: dict[str, int] = {}
    for a in result.anomalies:
        counts[f"{a.code}:{a.level}"] = counts.get(f"{a.code}:{a.level}", 0) + 1
    return counts
