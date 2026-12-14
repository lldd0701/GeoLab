"""GeoLab — 块体克里金验证（Phase 3G-2）。

验证工具（全部基于人工构造的已知合成品位场，非真实矿床数据）：
- 解析参考块平均品位：可分离场 + 平面界面的**精确**积分（不依赖离散采样，
  与估值引擎的离散化方法独立）；
- 数值参考（中点规则积分，独立对照解析解）；
- 回归指标、方差有效性指标、离散分辨率收敛、块尺寸效应、各向异性对比、
  域隔离检验。

纪律：合成场仅用于方法验证，不得冒充实际矿床结果。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

import numpy as np

from .schemas import BlockRecord

_PI = np.pi


# ---------------------------------------------------------------- 平面界面精确占比
def clip_polygon_halfplane(poly: Sequence[tuple[float, float]],
                           g: Callable[[float, float], float]) -> list:
    """Sutherland–Hodgman：保留 g(x,z) ≤ 0 的多边形部分。"""
    out = []
    n = len(poly)
    for i in range(n):
        cur = poly[i]
        nxt = poly[(i + 1) % n]
        gc, gn = g(*cur), g(*nxt)
        if gc <= 0:
            out.append(cur)
        if (gc > 0) != (gn > 0):
            t = gc / (gc - gn)
            out.append((cur[0] + t * (nxt[0] - cur[0]),
                        cur[1] + t * (nxt[1] - cur[1])))
    return out


def shoelace_area(poly: Sequence[tuple[float, float]]) -> float:
    if len(poly) < 3:
        return 0.0
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, z1 = poly[i]
        x2, z2 = poly[(i + 1) % n]
        s += x1 * z2 - x2 * z1
    return abs(s) / 2.0


def planar_interface_fraction(x0: float, x1: float, z0: float, z1: float,
                              b: float, a: float) -> float:
    """矩形 [x0,x1]×[z0,z1] 内满足 z ≤ b + a·x 的面积占比（精确解析）。

    用于与 3G-1 确定性采样体积占比对照，并作为域占比的独立参考。
    """
    rect = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
    clipped = clip_polygon_halfplane(rect, lambda x, z: z - a * x - b)
    area = shoelace_area(clipped)
    return area / ((x1 - x0) * (z1 - z0))


# ---------------------------------------------------------------- 可分离场解析平均
def avg_sin_2pi(x0: float, x1: float, amp: float, wavelength: float,
                phase: float = 0.0) -> float:
    """sin(2πx/L + φ) 在 [x0,x1] 的平均（解析反导数）。"""
    if x1 <= x0:
        return 0.0
    w = 2.0 * _PI / wavelength
    integral = -amp / w * (np.cos(w * x1 + phase) - np.cos(w * x0 + phase))
    return float(integral / (x1 - x0))


@dataclass
class ElementFieldSpec:
    """单元素合成品位场参数（域均值 + 可分离平滑分量）。"""
    m1: float                    # 域 1（界面上方）均值
    m2: float                    # 域 2（界面下方）均值
    ax: float = 0.0              # X 方向正弦振幅
    lx: float = 400.0
    px: float = 0.0
    ay: float = 0.0
    ly: float = 800.0
    py: float = 0.0
    az: float = 0.0
    lz: float = 300.0
    pz: float = 0.0


class SyntheticGradeField:
    """已知合成三维品位场（平面界面 + 可分离平滑分量，解析可积）。

    g(x,y,z) = m_d(x,y,z) + ax·sin(2πx/lx+px) + ay·sin(2πy/ly+py)
             + az·sin(2πz/lz+pz)，其中 d 由界面 z = b + a·x 判定。
    块平均品位可用解析反导数精确计算（与离散化估值独立）。
    """

    def __init__(self, specs: dict[str, ElementFieldSpec], b: float = -100.0,
                 a: float = -0.3, domain_above: str = "1",
                 domain_below: str = "2"):
        self.specs = specs
        self.b = b
        self.a = a
        self.domain_above = domain_above
        self.domain_below = domain_below

    def domain_id(self, x, y, z) -> str:
        """界面 z = b + a·x；z ≥ 界面 → 上方域，否则下方域。"""
        return np.where(z >= self.b + self.a * x, self.domain_above,
                        self.domain_below)

    def value(self, x, y, z, analyte: str) -> np.ndarray:
        """品位场取值（数组广播）。"""
        sp = self.specs[analyte]
        m = np.where(z >= self.b + self.a * x, sp.m1, sp.m2)
        s = (sp.ax * np.sin(2 * _PI * x / sp.lx + sp.px)
             + sp.ay * np.sin(2 * _PI * y / sp.ly + sp.py)
             + sp.az * np.sin(2 * _PI * z / sp.lz + sp.pz))
        return m + s

    def block_average(self, block: BlockRecord, analyte: str,
                      f_below: Optional[float] = None) -> float:
        """块平均品位解析解：m1·(1−f₂) + m2·f₂ + 可分离分量逐轴平均。

        f_below 为下方域（域 2）精确占比；未给时按块体 x/z 范围解析计算。
        要求块体轴对齐（世界坐标 X/Z 与局部一致，本阶段演示 az=90）。
        """
        sp = self.specs[analyte]
        x0 = block.centroid_x - block.size_x / 2.0
        x1 = block.centroid_x + block.size_x / 2.0
        y0 = block.centroid_y - block.size_y / 2.0
        y1 = block.centroid_y + block.size_y / 2.0
        z0 = block.centroid_z - block.size_z / 2.0
        z1 = block.centroid_z + block.size_z / 2.0
        if f_below is None:
            f_below = planar_interface_fraction(x0, x1, z0, z1,
                                                self.b, self.a)
        base = sp.m1 * (1.0 - f_below) + sp.m2 * f_below
        base += avg_sin_2pi(x0, x1, sp.ax, sp.lx, sp.px)
        base += avg_sin_2pi(y0, y1, sp.ay, sp.ly, sp.py)
        base += avg_sin_2pi(z0, z1, sp.az, sp.lz, sp.pz)
        return float(base)

    def exact_block_average(self, block: BlockRecord, analyte: str) -> float:
        return self.block_average(block, analyte)


def numerical_block_average(fn: Callable[[float, float, float], float],
                            block: BlockRecord, n: int = 64) -> float:
    """数值参考：中点规则 n×n×n（独立于解析解，用于交叉校验）。"""
    axis = (np.arange(n, dtype=float) + 0.5) / n
    xx, yy, zz = np.meshgrid(axis, axis, axis, indexing="ij")
    x0 = block.centroid_x - block.size_x / 2.0
    y0 = block.centroid_y - block.size_y / 2.0
    z0 = block.centroid_z - block.size_z / 2.0
    pts = np.column_stack([x0 + xx.ravel() * block.size_x,
                           y0 + yy.ravel() * block.size_y,
                           z0 + zz.ravel() * block.size_z])
    return float(np.mean(fn(pts[:, 0], pts[:, 1], pts[:, 2])))


# ---------------------------------------------------------------- 指标
def regression_metrics(true: np.ndarray, est: np.ndarray) -> dict:
    """估计 vs 真值：RMSE / MAE / Bias / 相关系数 / 回归斜率。"""
    t = np.asarray(true, dtype=float)
    e = np.asarray(est, dtype=float)
    mask = np.isfinite(t) & np.isfinite(e)
    t, e = t[mask], e[mask]
    n = t.size
    if n == 0:
        return {"n": 0}
    resid = e - t
    rmse = float(np.sqrt(np.mean(resid ** 2)))
    mae = float(np.mean(np.abs(resid)))
    bias = float(np.mean(resid))
    corr = (float(np.corrcoef(t, e)[0, 1]) if n > 1 and np.std(t) > 0
            and np.std(e) > 0 else np.nan)
    slope = (float(np.polyfit(t, e, 1)[0]) if n > 1 else np.nan)
    return {"n": n, "rmse": rmse, "mae": mae, "bias": bias, "corr": corr,
            "slope": slope}


def variance_metrics(true: np.ndarray, est: np.ndarray,
                     var: np.ndarray) -> dict:
    """估值方差有效性：平均方差 / MSE、中位方差 / 中位平方误差。"""
    t = np.asarray(true, dtype=float)
    e = np.asarray(est, dtype=float)
    v = np.asarray(var, dtype=float)
    mask = np.isfinite(t) & np.isfinite(e) & np.isfinite(v) & (v >= 0)
    t, e, v = t[mask], e[mask], v[mask]
    if t.size == 0:
        return {"n": 0}
    se = (e - t) ** 2
    mse = float(np.mean(se))
    mean_var = float(np.mean(v))
    return {"n": t.size, "mean_var": mean_var, "mse": mse,
            "var_mse_ratio": float(mean_var / mse) if mse > 0 else np.nan,
            "median_var": float(np.median(v)),
            "median_se": float(np.median(se)),
            "median_ratio": (float(np.median(v) / np.median(se))
                             if np.median(se) > 0 else np.nan)}


def convergence_summary(est_by_res: dict[int, dict[str, float]]) -> dict:
    """离散分辨率收敛：相邻分辨率的块品位最大/平均绝对差。"""
    out = {}
    res_list = sorted(est_by_res)
    for i in range(len(res_list) - 1):
        r_lo, r_hi = res_list[i], res_list[i + 1]
        common = set(est_by_res[r_lo]) & set(est_by_res[r_hi])
        diffs = [abs(est_by_res[r_lo][b] - est_by_res[r_hi][b])
                 for b in common]
        if diffs:
            out[f"{r_lo}->{r_hi}"] = {
                "n": len(diffs), "max_abs": float(max(diffs)),
                "mean_abs": float(np.mean(diffs)),
                "median_abs": float(np.median(diffs))}
    return out


def block_size_comparison(parent_est: dict[str, float],
                          subs_by_parent: dict[str, list[str]],
                          sub_est: dict[str, float],
                          sub_volume: dict[str, float]) -> dict:
    """块尺寸效应：父块估值 vs 子块体积加权平均。"""
    pairs = []
    for pid, sids in subs_by_parent.items():
        if pid not in parent_est:
            continue
        vols = [sub_volume.get(s, 0.0) for s in sids]
        vals = [sub_est.get(s, np.nan) for s in sids]
        if not vols or sum(vols) <= 0 or not all(np.isfinite(vals)):
            continue
        wm = float(np.dot(vols, vals) / sum(vols))
        pairs.append((parent_est[pid], wm))
    if not pairs:
        return {"n": 0}
    p = np.array(pairs)
    return {"n": len(pairs),
            "corr": float(np.corrcoef(p[:, 0], p[:, 1])[0, 1]),
            "rmse": float(np.sqrt(np.mean((p[:, 0] - p[:, 1]) ** 2))),
            "mae": float(np.mean(np.abs(p[:, 0] - p[:, 1]))),
            "bias": float(np.mean(p[:, 0] - p[:, 1]))}
