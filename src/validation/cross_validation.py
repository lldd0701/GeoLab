"""GeoLab — 克里金交叉验证引擎（Phase 3F-2）。

三种方案：
- LOOCV（Leave-One-Composite-Out）：逐个组合样留出。
- Leave-One-Hole-Out：以 hole_id 分组整孔留出。
- Spatial Block CV：互不重叠空间区块留出（多分块尺度敏感性）。

数据泄漏纪律：
- 固定变异函数交叉验证：变异函数参数来自全部数据拟合（Phase 3F-1），
  交叉验证仅验证估值过程本身 → 必须标注 fixed-variogram conditional
  validation；留出样品的品位不参与变异函数拟合（参数已冻结）。
- 本阶段不开展“每折重拟合变异函数”的完整独立验证
  （标注为后续工作，不伪造结果）。
- 钻孔不足时报告数据不足，禁止伪造验证结果。
"""

from __future__ import annotations

from typing import Callable, Optional, Sequence

import numpy as np

from kriging_engine.batch import KrigingEngine
from kriging_engine.schemas import CrossValidationResult, KrigingInput


def _fold_metrics(actual: list[float], predicted: list[float],
                  fold_key: str) -> dict:
    arr_a = np.asarray(actual, dtype=float)
    arr_p = np.asarray(predicted, dtype=float)
    if arr_a.size == 0:
        return {"fold": fold_key, "n": 0}
    valid = np.isfinite(arr_p)
    n_failed = int((~valid).sum())
    err = arr_p[valid] - arr_a[valid]
    if err.size == 0:
        return {"fold": fold_key, "n": int(arr_a.size), "n_failed": n_failed}
    return {
        "fold": fold_key,
        "n": int(err.size),
        "n_failed": n_failed,
        "me": float(np.mean(err)),
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
    }


def leave_one_composite_out(engine: KrigingEngine, domain: str,
                            exclude_indices: Sequence[int],
                            max_targets: Optional[int] = None
                            ) -> CrossValidationResult:
    """LOOCV：逐个留出样品，其余样品估值其位置。"""
    res = CrossValidationResult(scheme="loocv")
    res.notes.append(
        "fixed-variogram conditional validation：变异函数参数冻结自全部数据拟合"
        "（Phase 3F-1），留出样品品位不参与参数拟合；仅验证估值过程。")
    res.notes.append(
        "同一钻孔内相邻组合样距离近，LOOCV 结果可能偏乐观，"
        "需与 Leave-One-Hole-Out 对比解读。")
    ki = engine.kinput
    pts = np.asarray(ki.points)
    folds = list(exclude_indices)
    for i in folds:
        if ki.domain_ids[i] != domain:
            continue
        p = engine.predict_one(str(ki.composite_ids[i]), pts[i], domain,
                               exclude_indices=[i])
        if p.estimation_status == "OK":
            res.fold_records.append({
                "composite_id": ki.composite_ids[i], "hole_id": ki.hole_ids[i],
                "x": float(pts[i, 0]), "y": float(pts[i, 1]),
                "z": float(pts[i, 2]), "actual": float(ki.grades[i]),
                "predicted": p.estimated_grade,
                "kriging_std": p.kriging_std,
                "neighbor_count": p.neighbor_count,
                "distinct_hole_count": p.distinct_hole_count,
            })
        else:
            res.fold_records.append({
                "composite_id": ki.composite_ids[i], "hole_id": ki.hole_ids[i],
                "x": float(pts[i, 0]), "y": float(pts[i, 1]),
                "z": float(pts[i, 2]), "actual": float(ki.grades[i]),
                "predicted": float("nan"),
                "kriging_std": float("nan"),
                "neighbor_count": p.neighbor_count,
                "distinct_hole_count": p.distinct_hole_count,
                "status": p.estimation_status,
            })
    if len(res.fold_records) < 2:
        res.notes.append("数据不足：有效折数 < 2，无法形成可靠验证。")
    return res


def leave_one_hole_out(engine: KrigingEngine, domain: str,
                       min_holes: int = 3) -> CrossValidationResult:
    """整孔留出交叉验证。钻孔不足时报告数据不足。"""
    res = CrossValidationResult(scheme="leave_one_hole_out")
    res.notes.append(
        "fixed-variogram conditional validation（变异函数参数冻结，见 LOOCV 说明）。")
    ki = engine.kinput
    pts = np.asarray(ki.points)
    dom_mask = np.array([d == domain for d in ki.domain_ids])
    holes = sorted({h for h, m in zip(ki.hole_ids, dom_mask) if m})
    if len(holes) < min_holes:
        res.notes.append(
            f"数据不足：域 {domain} 仅 {len(holes)} 个钻孔"
            f"（要求 ≥{min_holes}），不执行留孔验证，未伪造结果。")
        return res
    for hole in holes:
        fold_mask = np.array([h == hole for h in ki.hole_ids]) & dom_mask
        fold_idx = np.flatnonzero(fold_mask)
        actual, predicted = [], []
        for i in fold_idx:
            p = engine.predict_one(str(ki.composite_ids[i]), pts[i], domain,
                                   exclude_indices=fold_idx.tolist())
            actual.append(float(ki.grades[i]))
            predicted.append(p.estimated_grade if p.estimation_status == "OK"
                             else float("nan"))
        res.fold_records.append(
            _fold_metrics(actual, predicted, fold_key=str(hole)) |
            {"n_composites": len(fold_idx)})
    return res


def spatial_block_cv(engine: KrigingEngine, domain: str,
                     block_sizes: Sequence[tuple[float, float, float]],
                     max_targets_per_scale: int = 200) -> list[CrossValidationResult]:
    """空间分块交叉验证（多分块尺度敏感性）。

    将域内样品空间范围按 block_size 划分为互不重叠区块，逐块留出。
    分块尺度应参考变异函数变程与钻孔分布（由调用方给定并记录）。
    """
    ki = engine.kinput
    pts = np.asarray(ki.points)
    dom_mask = np.array([d == domain for d in ki.domain_ids])
    results = []
    for bs in block_sizes:
        res = CrossValidationResult(scheme="spatial_block")
        res.notes.append(
            "fixed-variogram conditional validation（变异函数参数冻结）。")
        res.notes.append(f"block_size={list(bs)}；分块尺度须参考变异函数变程"
                         "与钻孔分布（敏感性分析用途）。")
        bx, by, bz = bs
        origin = pts[dom_mask].min(axis=0)
        steps = np.array([bx, by, bz], dtype=float)
        keys = {}
        for i in np.flatnonzero(dom_mask):
            cell_xyz = np.floor((pts[i] - origin) / steps).astype(int)
            cell = (int(cell_xyz[0]), int(cell_xyz[1]), int(cell_xyz[2]))
            keys.setdefault(cell, []).append(i)
        if len(keys) < 2:
            res.notes.append(f"block_size={list(bs)}：有效区块数 <2，"
                             "该尺度无法交叉验证，记录为数据不足。")
            results.append(res)
            continue
        blocks = list(keys.values())
        # 控制计算量：区块数过多时限制目标点数
        total_targets = sum(len(b) for b in blocks)
        if total_targets > max_targets_per_scale:
            blocks = [b for b in blocks if len(b) <= max_targets_per_scale]
        for b in blocks:
            actual, predicted = [], []
            for i in b:
                p = engine.predict_one(str(ki.composite_ids[i]), pts[i],
                                       domain, exclude_indices=b)
                actual.append(float(ki.grades[i]))
                predicted.append(p.estimated_grade
                                 if p.estimation_status == "OK"
                                 else float("nan"))
            res.fold_records.append(
                _fold_metrics(actual, predicted, fold_key=f"block{len(res.fold_records)}")
                | {"n_composites": len(b)})
        results.append(res)
    return results
