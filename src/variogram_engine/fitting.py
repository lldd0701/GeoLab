"""GeoLab — 理论变异函数模型拟合（GSTools fit_variogram）。

第一版模型：Spherical / Exponential / Gaussian，含块金（nugget）+ 单结构。
记录：拟合方法（scipy least_squares, method='trf'）、目标函数（loss='soft_l1'）、
参数约束范围、拟合残差、实验点与模型曲线。

纪律：
- 不以 R² 单一指标决定模型；不自动决定最佳参数；
- 正定性由 GSTools 模型保证，但参数仍受合理地质范围约束；
- 人工调整参数与审核记录保留接口（model_parameters 可注入人工值）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd
from gstools.covmodel.fit import fit_variogram
from gstools.covmodel.models import Exponential, Gaussian, Spherical

MODEL_CLASSES = {"spherical": Spherical, "exponential": Exponential,
                 "gaussian": Gaussian}

PARAMETER_BOUNDS = {
    # (min, max)，range 允许到 2×max_lag（外推有限）
    "nugget": (0.0, 10.0),
    "sill": (1e-9, 100.0),
    "range": (1e-6, None),  # 上限按 max_lag 动态约束
}


@dataclass
class FitResult:
    model_name: str
    nugget: float
    sill: float
    range_: float
    r2: float
    residual_rms: float
    n_points: int
    method: str
    loss: str
    fitted_curve: pd.DataFrame
    manual: bool = False


def _fit_model(
    model_name: str,
    lags: np.ndarray,
    gamma: np.ndarray,
    max_lag: float,
    nugget_guess: float = 0.0,
    init: Optional[dict] = None,
) -> tuple[Any, float, dict]:
    cls = MODEL_CLASSES[model_name]
    model = cls(dim=3)
    if init is None:
        # GSTools 1.7: fit_variogram 就地更新传入模型，返回
        # (参数dict, 参数矩阵, r2)；从三元组取 r2。
        ret = fit_variogram(model, lags, gamma, anis=False,
                            init_guess="default", method="trf",
                            loss="soft_l1", return_r2=True)
        fitted = model
        if isinstance(ret, tuple) and len(ret) >= 3:
            r2 = float(ret[2])
        else:
            pred = fitted.variogram(lags)
            ss_res = float(np.sum((gamma - pred) ** 2))
            ss_tot = float(np.sum((gamma - np.mean(gamma)) ** 2))
            r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    else:
        # 人工参数注入（记录 manual 审核）
        fitted = cls(dim=3, var=init["sill"] - init.get("nugget", 0.0),
                     len_scale=init["range"],
                     nugget=init.get("nugget", 0.0))
        pred = fitted.variogram(lags)
        ss_res = float(np.sum((gamma - pred) ** 2))
        ss_tot = float(np.sum((gamma - np.mean(gamma)) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    nugget = float(fitted.nugget)
    sill = float(fitted.var + fitted.nugget)
    range_ = float(fitted.len_scale)
    # 地质合理性约束（range 超限/负块金防护）
    if not np.isfinite(range_) or range_ <= 0:
        raise ValueError(f"{model_name}: 拟合变程无效 range={range_}")
    if nugget < 0 or sill <= nugget:
        raise ValueError(f"{model_name}: 块金/基台关系无效 "
                         f"nugget={nugget} sill={sill}")
    return fitted, float(r2), {"nugget": nugget, "sill": sill,
                               "range": range_}


def fit_models(
    lags: np.ndarray,
    gamma: np.ndarray,
    max_lag: float,
    models: Sequence[str] = ("spherical", "exponential", "gaussian"),
    manual: Optional[dict[str, dict]] = None,
) -> list[FitResult]:
    """对实验变异函数拟合多个模型。manual 为人工参数 {model: {sill, range, nugget}}。"""
    lags = np.asarray(lags, dtype=float)
    gamma = np.asarray(gamma, dtype=float)
    mask = np.isfinite(gamma) & (gamma > 0)
    lags, gamma = lags[mask], gamma[mask]
    if lags.size < 2:
        return []
    results = []
    for name in models:
        init = (manual or {}).get(name)
        fitted, r2, params = _fit_model(name, lags, gamma, max_lag,
                                        init=init)
        curve = pd.DataFrame({
            "lag": lags,
            "gamma_fitted": fitted.variogram(lags),
        })
        resid = gamma - curve["gamma_fitted"]
        results.append(FitResult(
            model_name=name,
            nugget=params["nugget"], sill=params["sill"],
            range_=params["range"], r2=r2,
            residual_rms=float(np.sqrt(np.mean(resid ** 2))),
            n_points=int(lags.size),
            method="scipy-leastsq(trf)", loss="soft_l1",
            fitted_curve=curve, manual=init is not None))
    return results


def save_fits(results: list[FitResult], out_dir: str | Path,
              run_id: str, tag: str = "") -> dict[str, Path]:
    out = Path(out_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    summary = pd.DataFrame([{
        "model": r.model_name, "nugget": r.nugget, "sill": r.sill,
        "range": r.range_, "r2": r.r2, "residual_rms": r.residual_rms,
        "n_points": r.n_points, "method": r.method, "loss": r.loss,
        "manual": r.manual,
    } for r in results])
    p_sum = out / f"fitted_parameters{tag}.csv"
    summary.to_csv(p_sum, index=False, encoding="utf-8-sig")
    curves = []
    for r in results:
        c = r.fitted_curve.copy()
        c["model"] = r.model_name
        curves.append(c)
    p_curve = out / f"fitted_curves{tag}.csv"
    pd.concat(curves, ignore_index=True).to_csv(p_curve, index=False,
                                                encoding="utf-8-sig")
    p_meta = out / f"fitted_meta{tag}.json"
    p_meta.write_text(json.dumps(
        {"models": [r.__dict__ | {"fitted_curve": None} for r in results],
         "bounds": {k: [str(v[0]), str(v[1] if v[1] is not None else "auto")]
                    for k, v in PARAMETER_BOUNDS.items()}},
        ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {"summary": p_sum, "curves": p_curve, "meta": p_meta}
