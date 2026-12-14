"""GeoLab — 交叉验证指标（Phase 3F-2）。

指标：ME、MAE、RMSE、MedAE、Pearson r、Spearman ρ、回归斜率/截距、
Mean Standardized Error（MSE）、Root Mean Squared Standardized Error
（RMSSE）、90%/95% 预测区间覆盖率（Prediction Interval Coverage）。

纪律：不允许仅用 R² 作为模型优劣判断依据。
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np
from scipy import stats


def compute_metrics(actual: Sequence[float], predicted: Sequence[float],
                    kriging_std: Optional[Sequence[float]] = None,
                    label: str = "") -> dict:
    """计算全部验证指标。

    kriging_std：克里金标准差（标准化误差与预测区间覆盖所需）；
    缺省时仅返回误差与相关性指标。
    """
    a = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)
    m = np.isfinite(a) & np.isfinite(p)
    a, p = a[m], p[m]
    n = int(a.size)
    out: dict = {"label": label, "n": n}
    if n < 2:
        out["note"] = "有效样品数不足，未计算指标"
        return out
    err = p - a
    out["me"] = float(np.mean(err))
    out["mae"] = float(np.mean(np.abs(err)))
    out["rmse"] = float(np.sqrt(np.mean(err ** 2)))
    out["median_absolute_error"] = float(np.median(np.abs(err)))
    if n >= 2 and np.std(a) > 0 and np.std(p) > 0:
        out["pearson_r"] = float(np.corrcoef(a, p)[0, 1])
        out["spearman_rho"] = float(stats.spearmanr(a, p).statistic)
    slope, intercept, _, _, _ = stats.linregress(a, p)
    out["regression_slope"] = float(slope)
    out["regression_intercept"] = float(intercept)
    out["r2"] = float(stats.linregress(a, p).rvalue ** 2)
    if kriging_std is not None:
        s = np.asarray(kriging_std, dtype=float)[m]
        if np.all(np.isfinite(s)) and np.all(s > 0):
            std_err = err / s
            out["mean_standardized_error"] = float(np.mean(std_err))
            out["rmss"] = float(np.sqrt(np.mean(std_err ** 2)))
            for pct in (90.0, 95.0):
                z = float(stats.norm.ppf(1 - (1 - pct / 100) / 2))
                covered = float(np.mean(np.abs(std_err) <= z))
                out[f"pi_{int(pct)}_coverage"] = covered
        else:
            out["standardized_error_note"] = (
                "kriging_std 含非正值，标准化指标未计算")
    return out


def by_group_metrics(records: Sequence[dict], group_key: str,
                     value_keys: tuple = ("actual", "predicted"),
                     std_key: str = "kriging_std") -> dict:
    """按分组键统计指标（元素/估值域/钻孔）。"""
    groups: dict[str, dict] = {}
    for r in records:
        key = str(r.get(group_key, "ALL"))
        groups.setdefault(key, {"actual": [], "predicted": [],
                                "kriging_std": []})
        if (r.get(value_keys[0]) is not None
                and r.get(value_keys[1]) is not None):
            groups[key]["actual"].append(float(r[value_keys[0]]))
            groups[key]["predicted"].append(float(r[value_keys[1]]))
            if std_key in r and r[std_key] is not None:
                groups[key]["kriging_std"].append(float(r[std_key]))
    return {k: compute_metrics(v["actual"], v["predicted"],
                               v["kriging_std"] or None, label=k)
            for k, v in groups.items()}
