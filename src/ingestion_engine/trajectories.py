"""GeoLab — 钻孔轨迹重建（Phase 4.2，模型更新任务之一）。

读取当前项目数据版本（data/processed/drillholes/<version>）的孔口与
测斜表，用 Minimum Curvature 轨迹引擎重建全部钻孔三维轨迹，输出
轨迹采样折线表（供 Web 三维实时显示）：

    data/processed/trajectories/<run_id>/trajectories.parquet
    （hole_id, md, x, y, z）+ trajectories_meta.json

每次运行独立 run_id（TRA 前缀），历史版本不覆盖。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from data_engine.provenance import new_run_id  # noqa: E402
from data_engine.schemas import CollarRow, SurveyRow  # noqa: E402
from drillhole_engine.trajectory import (  # noqa: E402
    build_trajectory,
)

from .pipeline import load_version_tables  # noqa: E402

TRAJ_COLUMNS = ["hole_id", "md", "x", "y", "z", "algorithm"]
SAMPLE_STEP_M = 5.0


def _rows_to_objects(frame: pd.DataFrame, cls) -> list[Any]:
    if frame is None or not len(frame):
        return []
    out = []
    for _, r in frame.iterrows():
        try:
            # CSV 往返后空字符串变 NaN：字符串字段恢复为 ""
            kwargs = {k: ("" if isinstance(v, float) and np.isnan(v)
                          else v) for k, v in r.items()}
            out.append(cls(**kwargs))
        except Exception:  # noqa: BLE001 —— 单行失败不阻断整表
            continue
    return out


def rebuild_trajectories(
    root: str | Path,
    version_run_id: Optional[str] = None,
    run_id: Optional[str] = None,
    step_m: float = SAMPLE_STEP_M,
) -> dict[str, Any]:
    """重建全部钻孔轨迹，输出轨迹折线表。

    version_run_id=None 时使用当前数据版本（无版本时用 fixtures 基线）。
    返回 meta（含 run_id、钻孔数、点数）。
    """
    root = Path(root)
    from .registry import IngestionRegistry
    reg = IngestionRegistry(root)
    current = reg.current_version()
    version_run_id = version_run_id or (current["run_id"] if current else None)

    tables = load_version_tables(root, version_run_id or "BASELINE-FIXTURES")
    collars = _rows_to_objects(tables["collar"], CollarRow)
    surveys = _rows_to_objects(tables["survey"], SurveyRow)

    survey_map: dict[str, list[SurveyRow]] = {}
    for s in surveys:
        survey_map.setdefault(s.hole_id, []).append(s)

    run_id = run_id or new_run_id("TRA")
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for c in collars:
        try:
            traj = build_trajectory(c, survey_map.get(c.hole_id, []))
            rows.extend(_trajectory_rows(traj, c.hole_id, step_m))
        except Exception as exc:  # noqa: BLE001
            errors.append({"hole_id": c.hole_id,
                           "error": f"{type(exc).__name__}: {exc}"})

    out_dir = root / "data" / "processed" / "trajectories" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows, columns=TRAJ_COLUMNS)
    frame.to_parquet(out_dir / "trajectories.parquet", index=False)
    frame.to_csv(out_dir / "trajectories.csv", index=False,
                 encoding="utf-8-sig")
    meta = {
        "run_id": run_id,
        "source_data_version": version_run_id or "BASELINE-FIXTURES",
        "algorithm": "minimum_curvature",
        "sample_step_m": step_m,
        "n_holes": int(frame["hole_id"].nunique()) if len(frame) else 0,
        "n_points": int(len(frame)),
        "holes": sorted(frame["hole_id"].unique().tolist()) if len(frame) else [],
        "errors": errors,
        "synthetic": True,
    }
    (out_dir / "trajectories_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return meta


def _trajectory_rows(traj, hole_id: str,
                     step_m: float = SAMPLE_STEP_M) -> list[dict[str, Any]]:
    """把轨迹按步长采样成折线行（md, x, y, z, algorithm）。"""
    mds = np.arange(traj.md_first, traj.md_last + 1e-9, step_m)
    mds = np.unique(np.concatenate([mds, traj._mds]))
    rows = []
    for m in mds:
        q = traj.query_md(float(m))
        rows.append({"hole_id": hole_id, "md": float(m),
                     "x": float(q["x"]), "y": float(q["y"]),
                     "z": float(q["z"]), "algorithm": traj.algorithm})
    return rows


def latest_trajectories_frame(root: str | Path) -> Optional[pd.DataFrame]:
    """最新轨迹折线表（Web 三维显示用）。"""
    base = Path(root) / "data" / "processed" / "trajectories"
    parqs = sorted(base.glob(str(Path("*") / "trajectories.parquet")))
    if not parqs:
        return None
    return pd.read_parquet(parqs[-1])


def load_version_trajectories_frame(root: str | Path,
                                    version_run_id: str
                                    ) -> Optional[pd.DataFrame]:
    """按数据版本在内存中重建轨迹折线（用于数据版本切换显示，不落盘）。"""
    from .pipeline import load_version_tables
    tables = load_version_tables(root, version_run_id)
    collars = _rows_to_objects(tables["collar"], CollarRow)
    surveys = _rows_to_objects(tables["survey"], SurveyRow)
    survey_map: dict[str, list[SurveyRow]] = {}
    for s in surveys:
        survey_map.setdefault(s.hole_id, []).append(s)
    rows: list[dict[str, Any]] = []
    for c in collars:
        try:
            traj = build_trajectory(c, survey_map.get(c.hole_id, []))
            rows.extend(_trajectory_rows(traj, c.hole_id))
        except Exception:  # noqa: BLE001
            continue
    if not rows:
        return None
    return pd.DataFrame(rows, columns=TRAJ_COLUMNS)


def trajectory_runs(root: str | Path) -> list[str]:
    """全部轨迹重建 run_id（时间升序）。"""
    base = Path(root) / "data" / "processed" / "trajectories"
    return sorted(p.name for p in base.glob("*") if p.is_dir())
