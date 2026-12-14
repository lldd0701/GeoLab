"""GeoLab — 三维 Ordinary Kriging 求解器（Phase 3F-2）。

每个估值目标点：
1. 必须经过 Neighborhood Engine 搜索（只使用同一估值域样品）；
2. 用共享 GSTools CovModel 计算各向异性半方差（isometrize 等效距离）；
3. 构建 (n+1) 阶普通克里金系统 Kλ=k₀ 并求解；
4. 记录条件数、伪逆回退、负方差容差处理与状态。

纪律：
- 禁止估值时自动重新拟合变异函数；
- exact_values/cond_err 显式配置；
- 重复坐标诊断；奇异矩阵不静默；
- 克里金方差不得出现明显负值；浮点误差内微小负值按容差截零并记录；
- 不自动把负估值截断为零；不足邻域/数值失败保留状态。
"""

from __future__ import annotations

import numpy as np

from .schemas import KrigingInput, KrigingPrediction

_SINGULAR = "SINGULAR"
_FAILED = "FAILED"
_OK = "OK"
_INSUFFICIENT = "INSUFFICIENT_NEIGHBORS"


def anisotropic_distances(model, points: np.ndarray,
                          target: np.ndarray) -> np.ndarray:
    """样品点到目标点的各向异性半方差距离：h = ‖M·Δpos‖。

    使用 GSTools CovModel.isometrize 的线性变换（旋转 + 各向同性化），
    与 PyKrige pykrige_kwargs 桥接的内部距离语义一致（已实测核对）。
    """
    delta = points - target
    iso = model.isometrize(delta.T)          # (3,N)
    return np.linalg.norm(iso, axis=0)


def pairwise_anisotropic_distances(model, points: np.ndarray) -> np.ndarray:
    """样品间的各向异性距离矩阵（n 为局部邻域规模，非全数据集）。"""
    n = points.shape[0]
    d = np.zeros((n, n))
    for i in range(n):
        d[i, :] = anisotropic_distances(model, points, points[i])
    return d


def _diagnose_duplicates(points: np.ndarray, tol: float = 1e-9) -> int:
    """重复坐标对数诊断（O(n²)，n 为局部邻域规模）。"""
    n = points.shape[0]
    dup = 0
    for i in range(n):
        for j in range(i + 1, n):
            if np.linalg.norm(points[i] - points[j]) <= tol:
                dup += 1
    return dup


def solve_ok_system(model, neigh_points: np.ndarray, neigh_grades: np.ndarray,
                    target: np.ndarray, *, exact_values: bool = True,
                    cond_err: float = 0.0,
                    pseudo_inv_tol: float = 1e-10,
                    cond_number_warn: float = 1e12
                    ) -> tuple[np.ndarray, float, float, bool, float]:
    """求解普通克里金系统。

    返回 (weights(含拉格朗日乘子在末位), estimate, kriging_variance,
          pseudo_inv_used, condition_number)。
    奇异时抛 np.linalg.LinAlgError（由调用方记录状态）。
    """
    n = neigh_points.shape[0]
    d = pairwise_anisotropic_distances(model, neigh_points)
    gamma = model.variogram(d)
    # 标准 OK 变差函数系统：γ(0)=0（块金体现在非对角项 h→0 极限与 k0 中）。
    # 与 PyKrige _get_kriging_matrix 的对角置零约定一致（已实测核对）。
    np.fill_diagonal(gamma, 0.0)
    K = np.zeros((n + 1, n + 1))
    K[:n, :n] = gamma
    K[:n, n] = 1.0
    K[n, :n] = 1.0
    K[n, n] = 0.0
    if cond_err > 0:
        np.fill_diagonal(K[:n, :n], np.diag(K[:n, :n]) + cond_err)
    h0 = anisotropic_distances(model, neigh_points, target)
    k0 = np.concatenate([model.variogram(h0), [1.0]])
    if exact_values:
        # 目标与样品重合时 γ(0)=0（精确插值），与 PyKrige exact_values 一致
        k0[:n] = np.where(h0 <= 1e-12, 0.0, k0[:n])

    cond = float(np.linalg.cond(K))
    used_pinv = False
    if cond > cond_number_warn or not np.isfinite(cond):
        # 数值异常：伪逆回退并记录
        lam = np.linalg.pinv(K, rcond=pseudo_inv_tol) @ k0
        used_pinv = True
    else:
        lam = np.linalg.solve(K, k0)
    w = lam[:n]
    mu = lam[n]
    estimate = float(w @ neigh_grades)
    # OK（带测量误差 σe²）：σ² = λ·γ₀ + μ + σe²·‖λ‖²
    # （σe²·‖λ‖² 项来自 Var(ΣλᵢZ(xᵢ)−Z(x₀)) 的展开，不可省略；
    #   否则方差随 cond_err 增大反而减小，与理论不符。）
    variance = float(w @ k0[:n] + mu)
    if cond_err > 0:
        variance += float(cond_err * (w @ w))
    return lam, estimate, variance, used_pinv, cond


def estimate_point(model, model_id: str, kinput: KrigingInput,
                   neigh: "NeighborhoodResult",
                   target_id: str, target: np.ndarray,
                   *, exact_values: bool = True, cond_err: float = 0.0,
                   pseudo_inv_tol: float = 1e-10,
                   cond_number_warn: float = 1e12,
                   variance_neg_tol: float = 1e-9
                   ) -> KrigingPrediction:
    """对单点执行普通克里金估值（邻域由 Neighborhood Engine 提供）。"""
    dom = kinput.domain_ids[neigh.indices[0]] if neigh.indices else ""
    base = KrigingPrediction(
        target_id=target_id, x=float(target[0]), y=float(target[1]),
        z=float(target[2]), estimated_grade=float("nan"),
        kriging_variance=float("nan"), kriging_std=float("nan"),
        neighbor_count=len(neigh.indices),
        distinct_hole_count=len(set(neigh.hole_ids)),
        search_distance=neigh.max_distance,
        estimation_status=neigh.status,
        estimation_domain_id=dom, variogram_model_id=model_id,
        analyte=kinput.analyte, unit=kinput.unit,
        neighbor_ids=[kinput.composite_ids[i] for i in neigh.indices],
        run_id=kinput.run_id,
    )
    if neigh.status != _OK or len(neigh.indices) < 2:
        base.estimation_status = _INSUFFICIENT
        return base
    idx = np.asarray(neigh.indices)
    pts = np.asarray(kinput.points)[idx]
    g = np.asarray(kinput.grades)[idx]
    if not np.all(np.isfinite(g)):
        base.estimation_status = _FAILED
        return base
    try:
        lam, est, var, pinv_used, cond = solve_ok_system(
            model, pts, g, target, exact_values=exact_values,
            cond_err=cond_err, pseudo_inv_tol=pseudo_inv_tol,
            cond_number_warn=cond_number_warn)
    except np.linalg.LinAlgError:
        base.estimation_status = _SINGULAR
        return base
    if not np.isfinite(est) or not np.isfinite(var):
        base.estimation_status = _FAILED
        return base
    # 浮点误差容差内微小负方差截零并记录；明显负方差 → FAILED
    if var < 0:
        if -var <= variance_neg_tol * (model.var + model.nugget):
            var = 0.0
        else:
            base.estimation_status = _FAILED
            return base
    base.estimated_grade = est
    base.kriging_variance = var
    base.kriging_std = float(np.sqrt(max(var, 0.0)))
    base.weights = [float(w) for w in lam[:len(idx)]]
    base.condition_number = cond
    base.pseudo_inv_used = pinv_used
    base.estimation_status = _OK
    return base


def duplicate_coordinate_diagnosis(model, neigh_points: np.ndarray) -> int:
    """重复坐标诊断（局部邻域内）。"""
    return _diagnose_duplicates(neigh_points)
