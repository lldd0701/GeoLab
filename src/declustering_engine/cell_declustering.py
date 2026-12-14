"""GeoLab — 3D Cell Declustering（单元去丛集）。

方法（Deutsch, 1989 单元法）：
- 以 cell_size 把样品空间划分为规则三维单元；
- 每个样品被唯一分配到其所在单元；
- 单元内每个样品得到权重 1/(n_occupied_cells × n_samples_in_cell)；
- 多个网格原点偏移（origin offsets）分别计算后取平均，消除网格相位影响；
- 规范化权重使 Σw = 有效样品数 n（对网格平均权重再归一）。

纪律：
- 去丛集结果仅用于对比参考，不自动替代算术平均；
- 不以"加权平均最低"自动选择最佳 cell size（敏感性表供地质统计人员审查）；
- 不默认把权重应用到克里金输入。
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd


@dataclass
class CellDeclusteringConfig:
    cell_size: tuple[float, float, float]
    origin_offsets: Optional[list[tuple[float, float, float]]] = None
    n_offsets: int = 3  # 每维 offset 数（默认 3：0, L/3, 2L/3）


@dataclass
class DeclusteringResult:
    frame: pd.DataFrame          # 含 declustering_weight 列
    diagnostics: dict[str, Any]
    config: dict[str, Any]


def _cell_index(x: float, y: float, z: float,
                cell: tuple[float, float, float],
                origin: tuple[float, float, float]) -> tuple[int, int, int]:
    dx, dy, dz = cell
    ox, oy, oz = origin
    return (int(np.floor((x - ox) / dx)),
            int(np.floor((y - oy) / dy)),
            int(np.floor((z - oz) / dz)))


def _weights_one_offset(points: np.ndarray,
                        cell: tuple[float, float, float],
                        origin: tuple[float, float, float]) -> np.ndarray:
    cells = [_cell_index(p[0], p[1], p[2], cell, origin) for p in points]
    cell_count: dict[tuple, int] = {}
    for c in cells:
        cell_count[c] = cell_count.get(c, 0) + 1
    n_occ = len(cell_count)
    return np.array([1.0 / (n_occ * cell_count[c]) for c in cells])


def _default_offsets(cell: tuple[float, float, float], n: int) -> list[tuple]:
    if n <= 1:
        return [(0.0, 0.0, 0.0)]
    fracs = [i / n for i in range(n)]
    return [(fx * cell[0], fy * cell[1], fz * cell[2])
            for fx, fy, fz in itertools.product(fracs, fracs, fracs)]


def cell_declustering(
    points: np.ndarray,
    values: np.ndarray,
    config: CellDeclusteringConfig,
    domain_ids: Optional[Sequence[str]] = None,
) -> DeclusteringResult:
    """按估值域分别计算去丛集权重（返回每样品权重与诊断）。"""
    p = np.asarray(points, dtype=float)
    v = np.asarray(values, dtype=float)
    if p.ndim != 2 or p.shape[1] != 3 or p.shape[0] != v.shape[0]:
        raise ValueError("points 须为 (N,3) 且与 values 同长度")
    n = p.shape[0]
    offsets = config.origin_offsets or _default_offsets(config.cell_size,
                                                        config.n_offsets)
    doms = (list(domain_ids) if domain_ids is not None
            else ["ALL"] * n)

    weights = np.zeros(n)
    diagnostics: dict[str, Any] = {
        "n_samples": n,
        "cell_size": list(config.cell_size),
        "n_offsets": len(offsets),
        "n_cells_occupied": [],
        "per_domain": {},
        "arithmetic_mean": float(np.mean(v)),
    }
    for dom in sorted(set(doms)):
        mask = np.array([d == dom for d in doms])
        w_acc = np.zeros(int(mask.sum()))
        occ_list = []
        for origin in offsets:
            w = _weights_one_offset(p[mask], config.cell_size, origin)
            w_acc += w
            occ_list.append(int(len(np.unique(
                [_cell_index(pp[0], pp[1], pp[2], config.cell_size, origin)
                 for pp in p[mask]]))))
        w_acc /= len(offsets)                     # 网格相位平均
        w_acc = w_acc / w_acc.sum() * mask.sum()  # 归一化到有效样品数
        weights[mask] = w_acc
        diagnostics["per_domain"][dom] = {
            "n_samples": int(mask.sum()),
            "weight_min": float(w_acc.min()),
            "weight_max": float(w_acc.max()),
            "weight_mean": float(w_acc.mean()),
            "weight_std": float(w_acc.std()),
            "weighted_mean": float(np.average(v[mask], weights=w_acc)),
            "arithmetic_mean": float(np.mean(v[mask])),
            "mean_change_pct": float(
                (np.average(v[mask], weights=w_acc) / np.mean(v[mask]) - 1)
                * 100.0) if np.mean(v[mask]) else float("nan"),
            "n_cells_occupied_by_offset": occ_list,
        }
        diagnostics["n_cells_occupied"].extend(occ_list)

    frame = pd.DataFrame({
        "x": p[:, 0], "y": p[:, 1], "z": p[:, 2],
        "grade": v,
        "estimation_domain_id": doms,
        "declustering_weight": weights,
    })
    diagnostics["weight_sum"] = float(weights.sum())
    diagnostics["weighted_mean_all"] = float(np.average(v, weights=weights))
    return DeclusteringResult(frame=frame, diagnostics=diagnostics,
                              config={"cell_size": list(config.cell_size),
                                      "offsets": [list(o) for o in offsets]})


def sensitivity_analysis(
    points: np.ndarray,
    values: np.ndarray,
    cell_sizes: Sequence[tuple[float, float, float]],
    domain_ids: Optional[Sequence[str]] = None,
) -> list[dict]:
    """多网格尺寸敏感性：样品数/占用单元/权重分布/加权均值对比。"""
    rows = []
    for cs in cell_sizes:
        res = cell_declustering(
            points, values, CellDeclusteringConfig(cell_size=cs),
            domain_ids=domain_ids)
        d = res.diagnostics
        rows.append({
            "cell_size": list(cs),
            "arithmetic_mean": d["arithmetic_mean"],
            "weighted_mean": d["weighted_mean_all"],
            "mean_change_pct": float(
                (d["weighted_mean_all"] / d["arithmetic_mean"] - 1) * 100.0
            ) if d["arithmetic_mean"] else float("nan"),
            "n_cells_occupied_avg": float(np.mean(d["n_cells_occupied"])),
            "weight_cv": float(np.std(res.frame["declustering_weight"]) /
                               np.mean(res.frame["declustering_weight"])),
        })
    return rows


def save_declustering(result: DeclusteringResult,
                      out_dir: str | Path,
                      run_id: str) -> dict[str, Path]:
    out = Path(out_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    p_parquet = out / "declustering_weights.parquet"
    p_csv = out / "declustering_weights.csv"
    result.frame.to_parquet(p_parquet, index=False)
    result.frame.to_csv(p_csv, index=False, encoding="utf-8-sig")
    payload = {"run_id": run_id, "config": result.config,
               "diagnostics": result.diagnostics}
    p_meta = out / "declustering_report.json"
    p_meta.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                                 default=str), encoding="utf-8")
    return {"parquet": p_parquet, "csv": p_csv, "meta": p_meta}
