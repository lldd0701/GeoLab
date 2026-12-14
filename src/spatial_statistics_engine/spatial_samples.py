"""GeoLab — 组合样三维空间定位。

用 Minimum Curvature 轨迹引擎把 Phase 3E 组合样中点（mid_md）换算为
真实三维坐标（X=Easting, Y=Northing, Z=Elevation），生成标准空间样品表。

纪律：
- 必须经过轨迹计算，不得用孔口坐标 + 深度近似；
- 不修改 Phase 3E 组合样；单位不明时阻止计算；
- 外推/UNASSIGNED 等异常样品单独统计。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from data_engine.schemas import CollarRow, SurveyRow
from drillhole_engine.trajectory import Trajectory, build_trajectory

SPATIAL_COLUMNS = [
    "composite_id", "hole_id", "mid_md", "x", "y", "z",
    "analyte", "grade", "unit", "composite_length", "valid_length",
    "coverage_ratio", "estimation_domain_id", "source_sample_ids", "run_id",
]


@dataclass
class SpatialSampleResult:
    frame: pd.DataFrame
    excluded: list[dict[str, Any]] = field(default_factory=list)
    unit_errors: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def _mid_md(row: pd.Series) -> float:
    return (float(row["from_depth"]) + float(row["to_depth"])) / 2.0


def locate_composites(
    composites: pd.DataFrame,
    collars: list[CollarRow],
    surveys: list[SurveyRow],
    run_id: str,
    analyte: Optional[str] = None,
) -> SpatialSampleResult:
    """将组合样表定位为三维空间样品表。"""
    collar_map = {c.hole_id: c for c in collars}
    survey_map: dict[str, list[SurveyRow]] = {}
    for s in surveys:
        survey_map.setdefault(s.hole_id, []).append(s)

    trajectories: dict[str, Trajectory] = {}
    missing_traj = [h for h in composites["hole_id"].unique()
                    if h not in collar_map]
    for h in sorted({h for h in composites["hole_id"].unique()
                     if h in collar_map}):
        trajectories[h] = build_trajectory(collar_map[h],
                                           survey_map.get(h, []))

    sub = composites if analyte is None else composites[
        composites["analyte"] == analyte]
    if sub.empty:
        return SpatialSampleResult(frame=pd.DataFrame(columns=SPATIAL_COLUMNS),
                                   metadata={"note": "no rows"})

    units = sub["unit"].dropna().unique().tolist()
    if len(units) > 1:
        msg = f"单位不一致：{units}，阻止计算"
        return SpatialSampleResult(frame=pd.DataFrame(columns=SPATIAL_COLUMNS),
                                   unit_errors=[msg])

    rows: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for _, r in sub.iterrows():
        hid = r["hole_id"]
        mid = _mid_md(r)
        if hid not in trajectories:
            excluded.append({"composite_id": r["composite_id"],
                             "reason": "missing_trajectory"})
            continue
        q = trajectories[hid].query_md(mid)
        if q["is_extrapolated"]:
            excluded.append({"composite_id": r["composite_id"],
                             "reason": f"extrapolated:{q['extrapolation']}",
                             "mid_md": mid})
        rows.append({
            "composite_id": r["composite_id"], "hole_id": hid,
            "mid_md": mid, "x": q["x"], "y": q["y"], "z": q["z"],
            "analyte": r["analyte"], "grade": r["grade"],
            "unit": r["unit"], "composite_length": r["composite_length"],
            "valid_length": r["valid_length"],
            "coverage_ratio": r["coverage_ratio"],
            "estimation_domain_id": r["estimation_domain_id"],
            "source_sample_ids": r["source_sample_ids"], "run_id": run_id,
        })

    frame = pd.DataFrame(rows, columns=SPATIAL_COLUMNS)
    metadata = {
        "run_id": run_id,
        "n_input": len(sub),
        "n_located": len(rows),
        "n_excluded": len(excluded),
        "units": units,
        "holes": sorted(trajectories.keys()),
    }
    return SpatialSampleResult(frame=frame, excluded=excluded,
                               metadata=metadata)


def save_spatial_samples(result: SpatialSampleResult,
                         out_dir: str | Path) -> dict[str, Path]:
    out_dir = Path(out_dir) / result.metadata["run_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    p_parquet = out_dir / "spatial_samples.parquet"
    p_csv = out_dir / "spatial_samples.csv"
    result.frame.to_parquet(p_parquet, index=False)
    result.frame.to_csv(p_csv, index=False, encoding="utf-8-sig")
    meta = {**result.metadata, "excluded": result.excluded,
            "unit_errors": result.unit_errors}
    p_meta = out_dir / "spatial_meta.json"
    p_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2,
                                 default=str), encoding="utf-8")
    return {"parquet": p_parquet, "csv": p_csv, "meta": p_meta}
