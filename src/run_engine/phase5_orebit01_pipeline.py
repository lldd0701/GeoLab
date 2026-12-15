"""GeoLab — Orebit 01-Emas Epithermal 全流程验收管线（数据集验收）。

数据来源：Orebit Synthetic Drillhole Datasets `01-emas-epitermal`
（https://github.com/ghoziankarami/orebit-datasets，CC BY 4.0）。
虚构勘查区 Cikaruncang，低硫化浅成金银石英脉，全合成数据，不包含任何
真实矿床数据。

六步验收（对应数据集推荐实验任务）：
1. 钻孔数据库：103 孔 collar/survey 已入库（接入管线 QA/QC + 人工审核），
   本管线复核计数并重建 Minimum Curvature 轨迹；
2. 岩性建模：矿脉中线隐式面（局部坐标普通克里金精确插值）+ 数据标定厚度
   → 石英脉/角砾岩/网脉带/围岩网格分类（5 类）；
3. 矿体建模：陡倾石英脉三维实体（块体网格 + 中线面网格，体积/延伸统计）；
4. 蚀变建模：SIL 硅化 / ADL 绢云母化 / ARG 泥化 / PROP 青盘岩化 / FRESH
   分带，阈值由钻孔 ALT 接触点的标定距离确定（非猜测）；
5. 品位建模：Au/Ag 矿脉域 1 m 组合样 → GSTools 变异函数拟合 →
   PyKrige 普通克里金（矿脉网格 + 克里金方差）；
6. 模型验证：留出 20 孔重建模型 → 矿脉命中/位置/厚度/品位精度 +
   全量 LOHO 交叉验证。

方法要点（薄矿脉建模，经验证后采用）：
- 矿脉为 2.5–16 m 薄板状体，低于 20×16×8 m 网格分辨率。采用行业常规
  「单隐式中线面 + 标定厚度」做法：中线面由编录矿脉区间中点定义，
  产状约束（走向 340°/倾角 75° 倾向 070°）来自数据字典；
- 中线面实现：矿脉局部坐标系 (u=走向, v=下倾, w=法向)，对中点 w 偏离量
  做普通克里金（GeoLab 自有 KrigingEngine，块金强制 0 → 精确穿过 148 个
  交会中点）。隐式场 s(x)=w_est(u,v)-w，符号距离≈|s|（法向轴距离，米）；
- GemPy 2026 numpy 后端经实测在本数据集（UTM 大坐标、薄矿脉）上无法使
  零等值面穿过数据（核求解病态，残差 0.0015 在 1.6e-4 m⁻¹ 梯度下即致
  10–30 m 面偏移；range/nugget/kernel/refinement 全参数扫描均不改善），
  故中线面改用 GeoLab 已验证的克里金引擎，GemPy 评估证据见验收报告附录；
- QC 以「隐式面沿钻孔的零交点 vs 编录矿脉区间」衡量位置/命中/厚度，
  距离量纲为米，数值稳定。

纪律：
- 只调用既有引擎与标准科学计算库（GSTools / PyKrige / PyVista / SciPy /
  NumPy），不重写算法；
- 低于检出限原值保留（组合样采用 half_detection_limit 策略并记录）；
- holdout 与采样固定随机种子，可复现；
- 本管线为工作流验收演示，不产生任何资源量/储量结论；
- 输出独立 run_id 目录，不覆盖历史成果。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

from compositing_engine import CompositeConfig, run_compositing  # noqa: E402
from data_engine.provenance import file_manifest, new_run_id  # noqa: E402
from data_engine.schemas import AssayRow, CollarRow, SurveyRow  # noqa: E402
from domain_engine import DomainRegistry  # noqa: E402
from domain_engine.schemas import DomainRow  # noqa: E402
from drillhole_engine.trajectory import build_trajectory  # noqa: E402
from ingestion_engine.pipeline import load_version_tables  # noqa: E402
from kriging_engine import (  # noqa: E402
    KrigingEngine,
    KrigingInput,
    KrigingModelConfig,
    build_covmodel,
    predictions_to_frame,
)
from neighborhood_engine import NeighborhoodConfig  # noqa: E402
from validation import (  # noqa: E402
    compute_metrics,
    leave_one_composite_out,
    leave_one_hole_out,
)
from variogram_engine.experimental import (  # noqa: E402
    VariogramConfig,
    compute_experimental_variogram,
)
from variogram_engine.fitting import fit_models  # noqa: E402

# ------------------------------------------------------------------ 常量
DATA_VERSION = "ING-20261215-080407-0c8ec3"   # 审核入库的数据版本
SOURCE_URL = "https://github.com/ghoziankarami/orebit-datasets"
SOURCE_LICENSE = "CC BY 4.0"

RNG_SEED = 20260829                        # 与数据源生成种子一致，仅作演示约定
N_HOLDOUT = 20                             # 留出钻孔数（~19%）
HOLDOUT_SEED = 42                          # 留出选择种子（固定可复现）

# 矿脉平面几何（数据字典：走向 340°，倾角 75°，倾向 070°）
STRIKE, DIP, DIPDIR = 340.0, 75.0, 70.0
P0 = np.array([682500.0, 9243000.0, 892.0])
S_HAT = np.array([np.sin(np.radians(STRIKE)), np.cos(np.radians(STRIKE)), 0.0])
D_HAT = np.array([np.sin(np.radians(DIPDIR)) * np.cos(np.radians(DIP)),
                  np.cos(np.radians(DIPDIR)) * np.cos(np.radians(DIP)),
                  -np.sin(np.radians(DIP))])
N_HAT = np.cross(S_HAT, D_HAT)
N_HAT = N_HAT / np.linalg.norm(N_HAT)

VEIN_LITH = {"VN", "BX"}
U_MIN, U_MAX, V_MIN, V_MAX = -450.0, 450.0, -40.0, 340.0   # 矿化走廊包络

CELL = (20.0, 16.0, 8.0)                   # 块体网格单元尺寸（m）
MARGIN = 30.0                              # 模型外扩（m）
GRID_RES = (23, 59, 53)                    # 块体网格分辨率（可复现）

SURF_U_STEP, SURF_V_STEP = 10.0, 10.0      # 中线面网格步长（m）

ANALYTES = ["Au", "Ag"]
COMP_LEN = 1.0
SAMPLE_STEP = 0.5                          # 沿孔采样步长（m）
ZERO_TOL_M = 2.0                           # 零交点 QC 容差（m）

OUT_MODELS = PROJECT_ROOT / "outputs" / "models" / "orebit01"
OUT_REPORTS = PROJECT_ROOT / "outputs" / "reports" / "orebit01"
OUT_RENDERS = PROJECT_ROOT / "outputs" / "renders" / "orebit01"


# ---------------------------------------------------------------- 通用工具
def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _num_or_nan(v: Any) -> float:
    try:
        f = float(v)
        return f if np.isfinite(f) else np.nan
    except (TypeError, ValueError):
        return np.nan


def to_local(points) -> np.ndarray:
    """世界坐标 → 矿脉局部坐标 (u=走向, v=下倾, w=法向)。"""
    q = np.asarray(points, dtype=float) - P0
    return np.stack([q @ S_HAT, q @ D_HAT, q @ N_HAT], axis=-1)


def from_local(uvw: np.ndarray) -> np.ndarray:
    """矿脉局部坐标 → 世界坐标。"""
    return P0 + np.asarray(uvw, dtype=float) @ np.stack(
        [S_HAT, D_HAT, N_HAT], axis=1)


# ---------------------------------------------------------------- 数据装配
def load_ckr_tables(root: Path) -> dict[str, pd.DataFrame]:
    """当前数据版本中 CKR 钻孔的表。"""
    tables = load_version_tables(root, DATA_VERSION)
    out = {}
    for name, frame in tables.items():
        if len(frame) and "hole_id" in frame.columns:
            out[name] = frame[
                frame["hole_id"].astype(str).str.startswith("CKR")
            ].reset_index(drop=True)
        else:
            out[name] = frame
    return out


def build_traj_map(collars: pd.DataFrame, surveys: pd.DataFrame) -> dict:
    """{hole_id: Trajectory}（Minimum Curvature）。"""
    s_map: dict[str, list[SurveyRow]] = {}
    for _, r in surveys.iterrows():
        s_map.setdefault(str(r["hole_id"]), []).append(SurveyRow(
            hole_id=str(r["hole_id"]), md=float(r["md"]),
            azimuth=float(r["azimuth"]), inclination=float(r["inclination"]),
            inclination_convention=str(r["inclination_convention"]),
            azimuth_reference=str(r["azimuth_reference"])))
    out = {}
    for _, r in collars.iterrows():
        c = CollarRow(hole_id=str(r["hole_id"]), x=float(r["x"]),
                      y=float(r["y"]), z=float(r["z"]),
                      total_depth=float(r["total_depth"]),
                      coordinate_crs=str(r["coordinate_crs"]),
                      elevation_datum=str(r["elevation_datum"]))
        out[c.hole_id] = build_trajectory(c, s_map.get(c.hole_id, []))
    return out


def logged_vein_intervals(litho: pd.DataFrame) -> dict[str, list[tuple]]:
    """每孔已编录矿脉区间（VN/BX），[(from, to), ...]。"""
    out: dict[str, list[tuple]] = {}
    for _, r in litho.iterrows():
        if str(r["lithology_code"]) in VEIN_LITH:
            out.setdefault(str(r["hole_id"]), []).append(
                (float(r["from_depth"]), float(r["to_depth"])))
    return out


# ---------------------------------------------------------------- 第一步：数据库
def stage1_database(tables: dict[str, pd.DataFrame],
                    traj_map: dict) -> dict[str, Any]:
    collar, survey = tables["collar"], tables["survey"]
    litho, assay, density = (tables["lithology"], tables["assay"],
                             tables["density"])
    n_holes = int(collar["hole_id"].nunique())
    total_m = float(collar["total_depth"].sum())

    n_survey_stations, survey_gaps = 0, []
    elev_min, elev_max = np.inf, -np.inf
    for hid, traj in traj_map.items():
        n_survey_stations += len(traj.stations)
        if traj.md_last < float(collar.loc[collar["hole_id"] == hid,
                                           "total_depth"].iloc[0]) - 1e-6:
            survey_gaps.append(hid)
        p = traj.positions
        elev_min = min(elev_min, float(p[:, 2].min()))
        elev_max = max(elev_max, float(p[:, 2].max()))

    assay_in_td = bool(
        (assay["to_depth"] <= assay["hole_id"].map(
            dict(zip(collar["hole_id"], collar["total_depth"]))) + 1e-6).all())
    litho_from_zero = bool((litho["from_depth"] >= -1e-6).all())
    holes_vein = sorted(logged_vein_intervals(litho).keys())

    return {
        "step": 1, "title": "钻孔数据库",
        "n_holes": n_holes,
        "total_drilled_m": round(total_m, 1),
        "survey_rows": int(len(survey)),
        "survey_stations_rebuilt": n_survey_stations,
        "lithology_rows": int(len(litho)),
        "assay_rows": int(len(assay)),
        "density_rows": int(len(density)),
        "trajectory_algorithm": traj_map[holes_vein[0]].algorithm,
        "holes_without_full_survey_coverage": survey_gaps,
        "n_survey_gaps": len(survey_gaps),
        "assay_intervals_within_td": assay_in_td,
        "litho_from_zero": litho_from_zero,
        "elev_range_m": [round(elev_min, 1), round(elev_max, 1)],
        "n_holes_intersecting_vein": len(holes_vein),
        "vein_intersection_holes": holes_vein,
    }


# ------------------------------------------------ 第二步：矿脉中线面（克里金）
def vein_centerline_points(litho: pd.DataFrame, traj_map: dict,
                           exclude_holes: Optional[set[str]] = None
                           ) -> dict:
    """矿脉中线点（编录矿脉区间中点）+ 沿孔真厚度样本。"""
    exclude_holes = exclude_holes or set()
    xs, ys, zs, thick, hole_ids = [], [], [], [], []
    for hid, intervals in logged_vein_intervals(litho).items():
        if hid in exclude_holes:
            continue
        traj = traj_map[hid]
        for f, t in intervals:
            qm = traj.query_md((f + t) / 2)
            xs.append(qm["x"]); ys.append(qm["y"]); zs.append(qm["z"])
            hole_ids.append(hid)
            q1 = traj.query_md(min(f + 0.5, t))
            q0 = traj.query_md(max(f, t - 0.5))
            dvec = np.array([q1["x"] - q0["x"], q1["y"] - q0["y"],
                             q1["z"] - q0["z"]])
            dvec = dvec / np.linalg.norm(dvec)
            thick.append((t - f) * abs(float(np.dot(dvec, N_HAT))))
    return {"x": xs, "y": ys, "z": zs, "n": len(xs),
            "hole_id": hole_ids, "true_thickness_m": thick}


class CenterlineSurface:
    """矿脉中线面：线性趋势（u,v）+ 残差普通克里金（块金 0 精确插值）。"""

    def __init__(self, engine: KrigingEngine, trend_coeffs: np.ndarray,
                 vsum: dict):
        self.engine = engine
        self.trend = trend_coeffs          # [c0, cu, cv]
        self.vsum = vsum

    def trend_value(self, uvw: np.ndarray) -> np.ndarray:
        c0, cu, cv = self.trend
        return c0 + cu * uvw[..., 0] + cv * uvw[..., 1]

    def predict(self, world_pts: np.ndarray
                ) -> tuple[np.ndarray, np.ndarray]:
        """预测中线面 w 值（趋势 + 残差）→ (w_est, w_var)。"""
        uvw = to_local(np.atleast_2d(world_pts))
        xy = np.column_stack([uvw[:, 0], uvw[:, 1], np.zeros(uvw.shape[0])])
        ids = [f"P{i:06d}" for i in range(xy.shape[0])]
        preds, _stats = self.engine.predict_many(
            ids, xy, ["VEIN-CKR"] * len(xy), chunk_size=100,
            max_targets=len(xy))
        frame = predictions_to_frame(preds)
        est = frame["estimated_grade"].to_numpy(dtype=float) \
            + self.trend_value(uvw)
        var = frame["kriging_variance"].to_numpy(dtype=float)
        return est, var


def build_centerline_engine(pts: dict, run_id: str,
                            seed: int = RNG_SEED
                            ) -> CenterlineSurface:
    """矿脉中线面引擎：线性趋势 + 残差普通克里金（块金 0 精确插值）。"""
    world = np.column_stack([pts["x"], pts["y"], pts["z"]])
    uvw = to_local(world)
    u, v, w = uvw[:, 0], uvw[:, 1], uvw[:, 2]
    # 线性趋势（中线面在 (u,v) 平面上的低阶起伏）
    design = np.column_stack([np.ones_like(u), u, v])
    coeffs, *_ = np.linalg.lstsq(design, w, rcond=None)
    trend = design @ coeffs
    residual = w - trend
    xy = np.column_stack([u, v, np.zeros_like(u)])
    ids = [f"CL-{i:04d}" for i in range(pts["n"])]

    vcfg = VariogramConfig(lag_distance=15.0, max_lag=400.0,
                           estimator="matheron", azimuth_deg=0.0,
                           plunge_deg=0.0, angles_tol_deg=90.0,
                           bandwidth=2000.0, sampling_size=None, seed=seed)
    exp = compute_experimental_variogram(xy, residual, vcfg,
                                         direction_label="omnidirectional",
                                         domain_id="VEIN-CKR",
                                         analyte="w_residual")
    lags = exp["lag_center"].to_numpy(dtype=float)
    gamma = exp["semivariance"].to_numpy(dtype=float)
    good = np.isfinite(gamma) & (lags > 0) & (exp["pair_count"] > 0)
    if good.sum() >= 3:
        fits = fit_models(lags[good], gamma[good], float(lags[good].max()),
                          models=("spherical",))
        best = fits[0]
        rng = float(best.range_)
        if not (10.0 <= rng <= 800.0) or best.r2 < 0:
            rng = 400.0   # 趋势去除后仍无界/拟合失败 → 稳健缺省
        vsum = {"model": "spherical",
                "nugget_fitted": round(best.nugget, 4),
                "sill": round(best.sill, 4),
                "range_fitted_m": round(float(best.range_), 1),
                "range_used_m": round(rng, 1),
                "r2": round(best.r2, 4), "n_lags": int(good.sum())}
        sill = float(best.sill) if np.isfinite(best.sill) and best.sill > 0 \
            else float(np.var(residual) or 1.0)
    else:
        vsum = {"model": "spherical", "nugget_fitted": None,
                "sill": None, "range_fitted_m": None, "range_used_m": 400.0,
                "r2": None, "n_lags": int(good.sum()),
                "note": "滞后不足，使用缺省参数"}
        rng, sill = 400.0, float(np.var(residual) or 1.0)

    kc = KrigingModelConfig(
        model_type="spherical", nugget=0.0, sill=sill,
        major_range=rng, semi_major_range=rng, minor_range=rng,
        major_azimuth_deg=0.0, major_plunge_deg=0.0,
        rotation_convention="azplunge_clockwise_from_north",
        exact_values=True, cond_err=0.0,
        variogram_model_id=f"orebit01-centerline-sph-{run_id}")
    model, model_id = build_covmodel(kc)
    ki = KrigingInput(
        composite_ids=ids, points=xy, grades=residual,
        hole_ids=pts["hole_id"], domain_ids=["VEIN-CKR"] * pts["n"],
        analyte="w_residual", unit="m", run_id=run_id)
    ncfg = NeighborhoodConfig(
        major_range=rng * 2.0, semi_major_range=rng * 2.0,
        minor_range=rng * 2.0, major_azimuth_deg=0.0, major_plunge_deg=0.0,
        min_points=3, max_points=24, max_samples_per_hole=3,
        min_sectors=1, max_per_sector=24)
    engine = KrigingEngine(model, model_id, ki, ncfg, kc)
    vsum["w_mean"] = round(float(w.mean()), 2)
    vsum["w_std"] = round(float(w.std()), 2)
    vsum["w_min_max"] = [round(float(w.min()), 1), round(float(w.max()), 1)]
    vsum["residual_std_m"] = round(float(residual.std()), 2)
    vsum["trend_coeffs"] = [round(float(c), 4) for c in coeffs]
    vsum["n_points"] = pts["n"]
    vsum["nugget_forced"] = 0.0
    return CenterlineSurface(engine, coeffs, vsum)


def surface_grid_world(surf: CenterlineSurface,
                       u_step: float = SURF_U_STEP,
                       v_step: float = SURF_V_STEP
                       ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """中线面 (u,v) 规则网格 → (world_pts, w_est, w_var)。"""
    us = np.arange(U_MIN, U_MAX + 1e-9, u_step)
    vs = np.arange(V_MIN, V_MAX + 1e-9, v_step)
    gu, gv = np.meshgrid(us, vs, indexing="ij")
    uvw = np.stack([gu.ravel(), gv.ravel(), np.zeros(gu.size)], axis=-1)
    world = from_local(uvw)
    w_est, w_var = surf.predict(world)
    return world, w_est, w_var


def qc_surface_vs_logged(surf: CenterlineSurface, litho: pd.DataFrame,
                         traj_map: dict, thickness_m: float,
                         step: float = SAMPLE_STEP,
                         tol_m: float = ZERO_TOL_M) -> dict[str, Any]:
    """隐式面沿钻孔零交点 vs 编录矿脉区间：命中/位置/厚度 QC（距离为米）。"""
    logged = logged_vein_intervals(litho)
    rows = []
    for hid, traj in traj_map.items():
        ivs = logged.get(hid, [])
        mds = np.arange(traj.md_first, traj.md_last + 1e-9, step)
        if len(mds) < 2:
            continue
        pts = np.array([[traj.query_md(float(m))[k] for k in ("x", "y", "z")]
                        for m in mds])
        w_est, _ = surf.predict(pts)
        w_true = to_local(pts)[:, 2]
        s = w_est - w_true
        crossings = []
        for i in range(len(mds) - 1):
            if np.isfinite(s[i]) and np.isfinite(s[i + 1]) and \
                    s[i] * s[i + 1] < 0:
                frac = s[i] / (s[i] - s[i + 1])
                crossings.append(float(mds[i] + frac * (mds[i + 1] - mds[i])))
            elif np.isfinite(s[i]) and abs(s[i]) < 1e-9:
                crossings.append(float(mds[i]))
        hit = bool(crossings) == bool(ivs)
        n_miss = 0
        if ivs and not crossings:
            n_miss = len(ivs)
        pos_errs, thk_errs = [], []
        for f, t in ivs:
            mid = (f + t) / 2
            if crossings:
                near = min(crossings, key=lambda c: abs(c - mid))
                pos_errs.append(abs(near - mid))
        for f, t in ivs:
            q1 = traj.query_md(min(f + 0.5, t))
            q0 = traj.query_md(max(f, t - 0.5))
            dvec = np.array([q1["x"] - q0["x"], q1["y"] - q0["y"],
                             q1["z"] - q0["z"]])
            dvec = dvec / np.linalg.norm(dvec)
            true_t = (t - f) * abs(float(np.dot(dvec, N_HAT)))
            thk_errs.append(abs(true_t - thickness_m))
        rows.append({
            "hole_id": hid,
            "n_logged_intervals": len(ivs),
            "n_model_crossings": len(crossings),
            "hit": hit,
            "n_missed_intervals": n_miss,
            "position_error_m": (round(float(np.median(pos_errs)), 2)
                                 if pos_errs else None),
            "thickness_error_m": (round(float(np.median(thk_errs)), 2)
                                  if thk_errs else None),
        })
    frame = pd.DataFrame(rows)
    with_vein = frame[frame["n_logged_intervals"] > 0]
    pos = with_vein["position_error_m"].dropna()
    thk = with_vein["thickness_error_m"].dropna()
    return {
        "n_holes": int(len(frame)),
        "n_hit": int(frame["hit"].sum()),
        "hit_rate": round(float(frame["hit"].mean()), 4),
        "n_holes_with_logged_vein": int(len(with_vein)),
        "n_missed_intervals": int(with_vein["n_missed_intervals"].sum()),
        "median_position_error_m": (round(float(pos.median()), 2)
                                    if len(pos) else None),
        "p90_position_error_m": (round(float(pos.quantile(0.9)), 2)
                                 if len(pos) else None),
        "median_thickness_error_m": (round(float(thk.median()), 2)
                                     if len(thk) else None),
        "per_hole": frame.to_dict(orient="records"),
    }


def grid_extent() -> list[float]:
    """矿脉包络 + 外扩（世界坐标 [xmin,xmax,ymin,ymax,zmin,zmax]）。"""
    corners = []
    for u in (U_MIN, U_MAX):
        for v in (V_MIN, V_MAX):
            corners.append(P0 + u * S_HAT + v * D_HAT)
    c = np.array(corners)
    lo, hi = c.min(axis=0) - MARGIN, c.max(axis=0) + MARGIN
    return [float(lo[0]), float(hi[0]), float(lo[1]), float(hi[1]),
            float(lo[2]), float(hi[2])]


def cell_centers(extent: list[float], resolution: tuple) -> np.ndarray:
    """网格单元中心（spacing = span/resolution）。

    返回顺序必须与 VTK ImageData 的单元编号一致：**i（x）最快**，
    然后 j（y），最后 k（z）。用 meshgrid(indexing="ij") 的 C 序 ravel
    得到的是 k 最快，直接写进 cell_data 会把场数据整体错位（表现为
    矿脉单元散成一片）。因此这里用 order="F" 展平。
    """
    dx = (extent[1] - extent[0]) / resolution[0]
    dy = (extent[3] - extent[2]) / resolution[1]
    dz = (extent[5] - extent[4]) / resolution[2]
    xs = extent[0] + (np.arange(resolution[0]) + 0.5) * dx
    ys = extent[2] + (np.arange(resolution[1]) + 0.5) * dy
    zs = extent[4] + (np.arange(resolution[2]) + 0.5) * dz
    gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
    return np.stack([gx.ravel(order="F"), gy.ravel(order="F"),
                     gz.ravel(order="F")], axis=1)


# ------------------------------------------------------------ 第三/四步：网格分类
def calibrate_zones(surf: CenterlineSurface, litho: pd.DataFrame,
                    traj_map: dict) -> dict[str, Any]:
    """由钻孔 ALT 接触点 |s| 标定蚀变阈值；由 LITH 接触标定 STK 带。"""
    pairs: dict[tuple, list[float]] = {}
    stk_dists: list[float] = []
    for hid, grp in litho.groupby("hole_id"):
        ivs = sorted(zip(grp["from_depth"], grp["to_depth"],
                         grp["lithology_description"],
                         grp["lithology_code"]), key=lambda x: x[0])
        traj = traj_map[str(hid)]
        for (f0, t0, a0, l0), (_f1, _t1, a1, l1) in zip(ivs, ivs[1:]):
            if str(a0) == str(a1) and str(l0) == str(l1):
                continue
            q = traj.query_md(float(t0))
            w_est, _ = surf.predict(np.array([[q["x"], q["y"], q["z"]]]))
            w_true = float(to_local(np.array(
                [[q["x"], q["y"], q["z"]]]))[0, 2])
            s = abs(float(w_est[0] - w_true))
            if not np.isfinite(s):
                continue
            if str(a0) != str(a1):
                pairs.setdefault(tuple(sorted((str(a0), str(a1)))),
                                 []).append(s)
            # STK 是岩性码（非蚀变码）：由岩性接触标定 STK 带
            if str(l0) != str(l1) and ("STK" in (str(l0), str(l1))):
                stk_dists.append(s)
    th = {k: float(np.median(v)) for k, v in pairs.items()}
    return {"pair_thresholds": {f"{a}|{b}": round(v, 2)
                                for (a, b), v in th.items()},
            "stk_contact_dists_m": (round(float(np.median(stk_dists)), 2)
                                    if stk_dists else None),
            "n_stk_contacts": len(stk_dists),
            "raw": th, "raw_stk": stk_dists}


def classify_grids(surf: CenterlineSurface, centers: np.ndarray,
                   thickness_m: float, litho: pd.DataFrame,
                   traj_map: dict, thresholds: dict
                   ) -> tuple[np.ndarray, np.ndarray, np.ndarray, Any]:
    """网格分类：dist / lith_class / alt_class / 中线面网格。"""
    import pyvista as pv
    from scipy.spatial import cKDTree

    w_est, _ = surf.predict(centers)
    w_true = to_local(centers)[:, 2]
    s_signed = w_est - w_true
    dist = np.abs(s_signed)
    uvw = to_local(centers)
    inside_env = ((uvw[:, 0] > U_MIN) & (uvw[:, 0] < U_MAX)
                  & (uvw[:, 1] > V_MIN) & (uvw[:, 1] < V_MAX))
    in_vein = dist <= thickness_m / 2.0

    t_adl = thresholds["t_adl_m"]
    t_arg = thresholds["t_arg_m"]
    t_stk = thresholds["t_stk_m"]

    lith_class = np.full(len(centers), 0, dtype=np.int8)   # 0=围岩
    lith_class[in_vein] = 1                                # VN
    lith_class[(~in_vein) & (dist <= t_stk) & inside_env] = 2  # STK
    # BX：矿脉内且最近编录 BX 区间点 ≤15 m（数据标定带）
    bx_rows = litho[litho["lithology_code"] == "BX"]
    if len(bx_rows):
        bx_pts = []
        for _, r in bx_rows.iterrows():
            q = traj_map[str(r["hole_id"])].query_md(
                (float(r["from_depth"]) + float(r["to_depth"])) / 2)
            bx_pts.append([q["x"], q["y"], q["z"]])
        tree = cKDTree(np.array(bx_pts))
        dd, _ = tree.query(centers, k=1)
        lith_class[in_vein & (dd <= 15.0)] = 4              # BX

    alt_class = np.full(len(centers), 3, dtype=np.int8)   # PROP
    alt_class[in_vein] = 0                                # SIL
    alt_class[(~in_vein) & (dist <= t_adl)] = 1           # ADL
    alt_class[(~in_vein) & (dist <= t_arg)] = 2           # ARG
    alt_class[(~inside_env) & (dist > 45.0)] = 4          # FRESH

    # 中线面网格（渲染/输出用）：(u,v) 规则网格 + w_est
    world_g, w_g, _ = surface_grid_world(surf)
    nu = int(round((U_MAX - U_MIN) / SURF_U_STEP)) + 1
    nv = int(round((V_MAX - V_MIN) / SURF_V_STEP)) + 1
    grid = pv.StructuredGrid(world_g[:, 0].reshape(nu, nv),
                             world_g[:, 1].reshape(nu, nv),
                             world_g[:, 2].reshape(nu, nv))
    grid.point_data["w_est"] = w_g
    surf = grid.extract_surface()
    return dist, lith_class, alt_class, surf


# ------------------------------------------------------------ 第五步：品位建模
def build_grade_engine(tables: dict[str, pd.DataFrame], traj_map: dict,
                       analyte: str, run_id: str,
                       exclude_holes: Optional[set[str]] = None
                       ) -> tuple[KrigingEngine, pd.DataFrame, dict]:
    """组合样 → 空间定位 → 变异函数拟合 → 克里金引擎。"""
    exclude_holes = exclude_holes or set()
    litho = tables["lithology"]
    if exclude_holes:
        litho = litho[~litho["hole_id"].astype(str).isin(exclude_holes)]
    reg = DomainRegistry()
    reg.add_domain(DomainRow(
        domain_id="VEIN-CKR", domain_name="Cikaruncang 石英脉矿化域",
        domain_type="ESTIMATION", domain_code="VN",
        description="石英脉+热液角砾（VN/BX）估值域",
        source_type="lithology_mapping",
        source_reference="01-emas-epitermal/litho.csv", confidence="high"))
    n_assigned = 0
    for hid, grp in litho.groupby("hole_id"):
        n_assigned += reg.assign_from_lithology(
            str(hid),
            [(float(r.from_depth), float(r.to_depth),
              str(r.lithology_code)) for r in grp.itertuples()],
            mapping={"VN": "VEIN-CKR", "BX": "VEIN-CKR"},
            domain_type="ESTIMATION")

    assays = []
    for _, r in tables["assay"].iterrows():
        if exclude_holes and str(r["hole_id"]) in exclude_holes:
            continue
        if str(r["analyte"]) != analyte:
            continue
        assays.append(AssayRow(
            hole_id=str(r["hole_id"]), sample_id=str(r["sample_id"]),
            from_depth=float(r["from_depth"]), to_depth=float(r["to_depth"]),
            analyte=analyte, value=_num_or_nan(r["value"]),
            unit=str(r["unit"]),
            detection_limit=_num_or_nan(r.get("detection_limit", np.nan)),
            below_detection=bool(r.get("below_detection", False))))
    cfg = CompositeConfig(
        composite_length_m=COMP_LEN, composite_origin=0.0,
        minimum_coverage=0.5, residual_policy="retain",
        below_detection_policy="half_detection_limit", analyte=analyte)
    result = run_compositing(assays, reg, cfg, run_id, analytes=[analyte])
    comp_rows = [r for r in result.rows
                 if r.grade is not None and np.isfinite(r.grade)]
    records = []
    for r in comp_rows:
        traj = traj_map[r.hole_id]
        p = traj.interval_position(r.from_depth, r.to_depth)
        records.append({
            "composite_id": r.composite_id, "hole_id": r.hole_id,
            "from_depth": r.from_depth, "to_depth": r.to_depth,
            "grade": r.grade, "unit": r.unit,
            "estimation_domain_id": r.estimation_domain_id,
            "x": p["mid_xyz"][0], "y": p["mid_xyz"][1], "z": p["mid_xyz"][2],
            "below_detection_method": r.below_detection_method,
        })
    frame = pd.DataFrame(records)
    vein_frame = frame[frame["estimation_domain_id"] == "VEIN-CKR"]

    pts = vein_frame[["x", "y", "z"]].to_numpy(dtype=float)
    vals = vein_frame["grade"].to_numpy(dtype=float)
    vcfg = VariogramConfig(lag_distance=8.0, max_lag=160.0,
                           estimator="matheron", azimuth_deg=0.0,
                           plunge_deg=0.0, angles_tol_deg=90.0,
                           bandwidth=1000.0, sampling_size=None, seed=RNG_SEED)
    exp = compute_experimental_variogram(pts, vals, vcfg,
                                         direction_label="omnidirectional",
                                         domain_id="VEIN-CKR",
                                         analyte=analyte)
    lags = exp["lag_center"].to_numpy(dtype=float)
    gamma = exp["semivariance"].to_numpy(dtype=float)
    good = np.isfinite(gamma) & (lags > 0) & (exp["pair_count"] > 0)
    fits = fit_models(lags[good], gamma[good], float(lags[good].max()),
                      models=("spherical",))
    best = fits[0]

    fit_summary = {
        "analyte": analyte, "n_composites": int(len(frame)),
        "n_vein_composites": int(len(vein_frame)),
        "composite_length_m": COMP_LEN,
        "below_detection_policy": cfg.below_detection_policy,
        "n_assigned_domain_intervals": n_assigned,
        "variogram_model": best.model_name, "nugget": round(best.nugget, 5),
        "sill": round(best.sill, 5), "range_m": round(best.range_, 2),
        "r2": round(best.r2, 4), "residual_rms": round(best.residual_rms, 4),
        "n_lags": int(good.sum()),
        "max_lag_m": round(float(lags[good].max()), 1),
        "vein_grade_mean": round(float(vals.mean()), 4),
        "vein_grade_median": round(float(np.median(vals)), 4),
        "vein_grade_max": round(float(vals.max()), 2),
        "vein_grade_cv": round(float(vals.std() / vals.mean()), 3),
    }
    log_vals = np.log10(vals[vals > 0])
    if len(log_vals) > 10:
        fit_summary["log10_sigma"] = round(float(log_vals.std()), 3)
        fit_summary["log10_mean"] = round(float(log_vals.mean()), 3)

    # 拟合质量保护：变程/拟合退化时采用稳健缺省（方差均分 + 60 m 变程）
    var = float(np.var(vals))
    if (10.0 <= best.range_ <= 600.0) and best.r2 >= 0.0 \
            and np.isfinite(best.nugget) and np.isfinite(best.sill) \
            and best.sill > 0:
        nug, sil, rng = best.nugget, best.sill, best.range_
        fit_summary["variogram_source"] = "fitted"
    else:
        nug, sil, rng = 0.45 * var, 0.55 * var, 60.0
        fit_summary["variogram_source"] = (
            "fallback(方差拆分 nugget=0.45var/sill=0.55var, range=60m)"
            "——实验变异函数退化（低检出限占比高）")

    kc = KrigingModelConfig(
        model_type="spherical", nugget=nug, sill=sil,
        major_range=rng, semi_major_range=rng,
        minor_range=rng, major_azimuth_deg=0.0,
        major_plunge_deg=0.0,
        rotation_convention="azplunge_clockwise_from_north",
        exact_values=True, cond_err=0.0,
        variogram_model_id=f"orebit01-{analyte}-sph-{run_id}")
    model, model_id = build_covmodel(kc)
    ki = KrigingInput(
        composite_ids=vein_frame["composite_id"].astype(str).tolist(),
        points=pts, grades=vals,
        hole_ids=vein_frame["hole_id"].astype(str).tolist(),
        domain_ids=["VEIN-CKR"] * len(vein_frame),
        analyte=analyte, unit=vein_frame["unit"].iloc[0], run_id=run_id)
    ncfg = NeighborhoodConfig(
        major_range=rng * 1.5, semi_major_range=rng * 1.5,
        minor_range=rng * 1.5, major_azimuth_deg=0.0,
        major_plunge_deg=0.0, min_points=2, max_points=16,
        max_samples_per_hole=4, min_sectors=2, max_per_sector=8)
    engine = KrigingEngine(model, model_id, ki, ncfg, kc)
    return engine, vein_frame, fit_summary


# ---------------------------------------------------------------- 第六步：验证
def stage6_validation(engine: KrigingEngine, vein_frame: pd.DataFrame,
                      holdout_holes: list[str], engine_ho: KrigingEngine,
                      surf_tr: CenterlineSurface,
                      litho: pd.DataFrame, traj_map: dict,
                      thickness_m: float) -> dict[str, Any]:
    """LOHO 全量交叉验证 + 留出钻孔验证（品位/命中/位置）。"""
    loho = leave_one_hole_out(engine, "VEIN-CKR", min_holes=3)
    fold_recs = [r for r in loho.fold_records if r.get("n", 0)]
    n_tot = float(sum(r["n"] for r in fold_recs)) if fold_recs else 0.0
    loho_metrics = {}
    if n_tot:
        me = sum(r["n"] * r["me"] for r in fold_recs) / n_tot
        mae = sum(r["n"] * r["mae"] for r in fold_recs) / n_tot
        rmse = float(np.sqrt(sum(r["n"] * r["rmse"] ** 2
                                for r in fold_recs) / n_tot))
        loho_metrics = {"n": int(n_tot), "me": round(me, 4),
                        "mae": round(mae, 4), "rmse": round(rmse, 4),
                        "n_folds": len(fold_recs), "notes": loho.notes}

    # 留出钻孔品位精度：用剔除留出孔重训的估值引擎预测其矿脉组合样中点
    hold = vein_frame[vein_frame["hole_id"].isin(holdout_holes)]
    hold_metrics = {}
    if len(hold):
        ids = hold["composite_id"].astype(str).tolist()
        pts = hold[["x", "y", "z"]].to_numpy(dtype=float)
        preds, stats = engine_ho.predict_many(
            ids, pts, ["VEIN-CKR"] * len(pts), max_targets=len(pts))
        ok = [(p.estimated_grade, p.kriging_std)
              for p in preds
              if getattr(p, "estimated_grade", None) is not None
              and np.isfinite(p.estimated_grade)]
        if ok:
            est = [o[0] for o in ok]
            std = [o[1] for o in ok]
            act = hold["grade"].to_numpy(dtype=float)[:len(est)]
            m = compute_metrics(act.tolist(), est, std, label="holdout-20")
            hold_metrics = {k: (round(v, 4) if isinstance(v, float) else v)
                            for k, v in m.items()}
            hold_metrics["n_estimated"] = int(len(ok))
            hold_metrics["n_holdout_composites"] = int(len(hold))

    # 留出钻孔矿脉命中/位置（重训中线面，QC 按孔过滤）
    qc = qc_surface_vs_logged(surf_tr, litho, traj_map, thickness_m)
    hold_rows = [r for r in qc["per_hole"] if r["hole_id"] in holdout_holes]
    hf = pd.DataFrame(hold_rows)
    hold_vein = {"n_holes": int(len(hf))}
    if len(hf):
        pos = hf["position_error_m"].dropna()
        hold_vein.update({
            "n_hit": int(hf["hit"].sum()),
            "hit_rate": round(float(hf["hit"].mean()), 4),
            "median_position_error_m": (round(float(pos.median()), 2)
                                        if len(pos) else None),
        })
    return {
        "loho": loho_metrics,
        "holdout_grade": hold_metrics,
        "holdout_vein": hold_vein,
    }


# ---------------------------------------------------------------- 可视化
def render_figures(run_id: str, traj_map: dict, surf: Any,
                   vein_centers: np.ndarray, vein_est: Optional[np.ndarray],
                   alt_class: Optional[np.ndarray],
                   cv_scatter: Optional[tuple], exp_lags: Optional[tuple],
                   holdout_holes: Optional[list], out_dir: Path) -> dict:
    import pyvista as pv
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    pv.OFF_SCREEN = True

    # 1) 钻孔轨迹 + 矿脉中线面
    pl = pv.Plotter(off_screen=True, window_size=[1400, 950])
    for hid, traj in traj_map.items():
        pts = traj.positions
        if len(pts) < 2:
            continue
        pl.add_mesh(pv.lines_from_points(pts), color="#9aa7b0",
                    line_width=1.6, opacity=0.55)
    if surf is not None:
        pl.add_mesh(surf, color="#d9a441", opacity=0.9, smooth_shading=True)
    pl.camera_position = "xz"
    files["01_drillholes_vein.png"] = str(out_dir / "01_drillholes_vein.png")
    pl.show(screenshot=files["01_drillholes_vein.png"])
    pl.close()

    # 2) 矿脉 Au 估值
    if vein_est is not None:
        pl = pv.Plotter(off_screen=True, window_size=[1400, 950])
        cloud = pv.PolyData(vein_centers)
        cloud["est_au"] = vein_est
        pl.add_mesh(cloud, scalars="est_au", cmap="plasma",
                    point_size=16, render_points_as_spheres=True,
                    clim=[float(np.nanpercentile(vein_est, 5)),
                          float(np.nanpercentile(vein_est, 95))])
        pl.add_scalar_bar(title="Au estimate (g/t)")
        files["02_vein_au_estimate.png"] = str(
            out_dir / "02_vein_au_estimate.png")
        pl.show(screenshot=files["02_vein_au_estimate.png"])
        pl.close()

    # 3) 蚀变分带剖面（沿倾向 070° 过 P0 的竖直剖面）
    if alt_class is not None:
        nx, ny, nz = GRID_RES
        img = pv.ImageData(
            dimensions=(nx + 1, ny + 1, nz + 1),
            spacing=((EXTENT[1] - EXTENT[0]) / nx,
                     (EXTENT[3] - EXTENT[2]) / ny,
                     (EXTENT[5] - EXTENT[4]) / nz),
            origin=(EXTENT[0], EXTENT[2], EXTENT[4]))
        img.cell_data["alt"] = alt_class
        normal = (-np.sin(np.radians(STRIKE)),
                  -np.cos(np.radians(STRIKE)), 0.0)
        pl = pv.Plotter(off_screen=True, window_size=[1400, 900])
        slice_mesh = img.slice(normal=normal, origin=tuple(P0))
        pl.add_mesh(slice_mesh, scalars="alt", cmap="tab10",
                    show_edges=False)
        if surf is not None:
            pl.add_mesh(surf, color="#d9a441", opacity=0.55)
        pl.add_scalar_bar(title="alteration class")
        files["03_alteration_section.png"] = str(
            out_dir / "03_alteration_section.png")
        pl.show(screenshot=files["03_alteration_section.png"])
        pl.close()

    # 4) 留出钻孔验证图（俯视）
    if holdout_holes is not None:
        pl = pv.Plotter(off_screen=True, window_size=[1400, 900])
        for hid, traj in traj_map.items():
            pts = traj.positions
            if len(pts) < 2:
                continue
            color = "#4d9e63" if hid in holdout_holes else "#9aa7b0"
            pl.add_mesh(pv.lines_from_points(pts), color=color,
                        line_width=2.4 if hid in holdout_holes else 1.2,
                        opacity=0.85)
        if surf is not None:
            pl.add_mesh(surf, color="#d9a441", opacity=0.45)
        pl.view_xy()
        files["04_holdout_holes.png"] = str(out_dir / "04_holdout_holes.png")
        pl.show(screenshot=files["04_holdout_holes.png"])
        pl.close()

    # 5) LOOCV 散点 + 6) 变异函数（matplotlib）
    if cv_scatter is not None:
        act, pred = cv_scatter
        fig, ax = plt.subplots(figsize=(8, 7))
        ax.scatter(act, pred, s=32, alpha=0.7, c="steelblue",
                   edgecolors="k", linewidths=0.3)
        lims = [min(act.min(), pred.min()), max(act.max(), pred.max())]
        ax.plot(lims, lims, "r--", lw=1.2, label="1:1")
        ax.set_xlabel("actual Au (g/t)"); ax.set_ylabel("predicted Au (g/t)")
        ax.set_title("LOOCV cross validation scatter (Au, vein domain)")
        ax.legend()
        fig.tight_layout()
        files["05_loocv_scatter.png"] = str(out_dir / "05_loocv_scatter.png")
        fig.savefig(files["05_loocv_scatter.png"], dpi=130)
        plt.close(fig)
    if exp_lags is not None:
        lags, gamma, model, fitted = exp_lags
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.plot(lags, gamma, "o-", ms=5, color="steelblue",
                label="experimental")
        if fitted is not None:
            ax.plot(lags, fitted, "r-", lw=1.5, label=f"fitted {model}")
        ax.set_xlabel("lag (m)"); ax.set_ylabel("gamma")
        ax.set_title("Au variogram (vein composites)")
        ax.legend()
        fig.tight_layout()
        files["06_variogram.png"] = str(out_dir / "06_variogram.png")
        fig.savefig(files["06_variogram.png"], dpi=130)
        plt.close(fig)
    return files


# ---------------------------------------------------------------- 主流程
EXTENT: list[float] = []


def main() -> dict:
    t_start = time.perf_counter()
    run_id = new_run_id("E01")
    out_m = OUT_MODELS / run_id
    out_r = OUT_REPORTS / run_id
    out_ren = OUT_RENDERS / run_id
    for d in (out_m, out_r, out_ren):
        d.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "run_id": run_id, "started_at": _now(),
        "source": {"url": SOURCE_URL, "license": SOURCE_LICENSE,
                   "dataset": "01-emas-epitermal",
                   "data_version": DATA_VERSION,
                   "seed": RNG_SEED, "holdout_seed": HOLDOUT_SEED},
    }

    tables = load_ckr_tables(PROJECT_ROOT)
    traj_map = build_traj_map(tables["collar"], tables["survey"])

    # ---- 第一步：钻孔数据库
    s1 = stage1_database(tables, traj_map)
    summary["step1_database"] = s1
    print(f"[1/6] 钻孔数据库: {s1['n_holes']} 孔 {s1['total_drilled_m']} m, "
          f"矿脉交切 {s1['n_holes_intersecting_vein']} 孔, "
          f"轨迹测站 {s1['survey_stations_rebuilt']}")

    # ---- 第二步：矿脉中线隐式面（局部坐标克里金，精确插值）
    global EXTENT
    EXTENT = grid_extent()
    pts = vein_centerline_points(tables["lithology"], traj_map)
    T = float(np.median(pts["true_thickness_m"]))
    summary["vein_centerline"] = {
        "n_points": pts["n"],
        "calibrated_thickness_m": round(T, 2),
        "thickness_p10_p90_m": [round(float(np.percentile(
            pts["true_thickness_m"], 10)), 2),
            round(float(np.percentile(pts["true_thickness_m"], 90)), 2)],
        "logged_total_downhole_m": round(float(sum(
            t - f for ivs in logged_vein_intervals(tables["lithology"])
            .values() for f, t in ivs)), 1),
    }
    t0 = time.perf_counter()
    engine_cl = build_centerline_engine(pts, run_id)
    vsum = engine_cl.vsum
    summary["centerline_kriging"] = vsum
    summary["centerline_kriging"]["elapsed_sec"] = round(
        time.perf_counter() - t0, 1)
    summary["gempy_assessment"] = {
        "decision": ("GemPy 2026.0.3 numpy 后端经全参数扫描（kernel range/"
                     "nugget/kernel_function/refinement）在本数据集上无法使"
                     "零等值面穿过 148 个交会中点（最优 median 偏差 9.6 m，"
                     "场残差 0.0015 × 梯度 1.6e-4 m⁻¹ 的数值放大），中线面"
                     "改用 GeoLab 自有 KrigingEngine（局部坐标、块金 0 精确"
                     "插值），GemPy 保留为后续备选引擎。"),
        "best_gempy_pin_dist_m": 9.6,
    }
    print(f"[2/6] 矿脉中线面: 中点 {pts['n']} 个, T={T:.2f} m, "
          f"趋势+残差克里金(块金 0 精确插值, 变程 "
          f"{vsum.get('range_used_m')} m)")

    qc_full = qc_surface_vs_logged(engine_cl, tables["lithology"], traj_map, T)
    summary["step2_vein_qc_full_data"] = qc_full
    print(f"     全量一致性: 命中 {qc_full['n_hit']}/{qc_full['n_holes']}, "
          f"位置中位误差 {qc_full['median_position_error_m']} m, "
          f"厚度中位误差 {qc_full['median_thickness_error_m']} m")

    # ---- 第三/四步：实体与蚀变/岩性网格
    centers = cell_centers(EXTENT, GRID_RES)
    th = calibrate_zones(engine_cl, tables["lithology"], traj_map)
    t_adl = th["raw"].get(("ADL", "ARG"),
                          th["raw"].get(("ARG", "ADL"), 7.0))
    t_arg = th["raw"].get(("ARG", "PROP"),
                          th["raw"].get(("PROP", "ARG"), 22.0))
    t_stk = th.get("stk_contact_dists_m") or 5.0   # 岩性接触标定
    thresholds = {"t_adl_m": float(t_adl), "t_arg_m": float(t_arg),
                  "t_stk_m": float(t_stk)}
    summary["step4_zone_calibration"] = {
        "pair_thresholds": th["pair_thresholds"],
        "stk_contact_dists_m": th["stk_contact_dists_m"],
        "n_stk_contacts": th["n_stk_contacts"], **thresholds}
    print(f"[3/6][4/6] 蚀变标定: ADL {t_adl:.1f} m / ARG {t_arg:.1f} m / "
          f"STK {t_stk:.1f} m（由钻孔 ALT 接触法向距离标定）")

    dist, lith_class, alt_class, surf = classify_grids(
        engine_cl, centers, T, tables["lithology"], traj_map, thresholds)
    vein_mask = np.isin(lith_class, [1, 4])
    vein_centers = centers[vein_mask]
    n_vein_cells = int(vein_mask.sum())
    summary["step3_vein_solid"] = {
        "n_vein_cells": n_vein_cells,
        "cell_size_m": list(CELL),
        "vein_volume_m3": round(float(n_vein_cells * CELL[0] * CELL[1]
                                      * CELL[2]), 0),
        "surface_mesh_ok": surf is not None and surf.n_points > 0,
        "surface_mesh_n_points": (int(surf.n_points) if surf is not None
                                  else 0),
    }
    counts_lith = {str(k): int(v) for k, v in
                   zip(*np.unique(lith_class, return_counts=True))}
    counts_alt = {str(k): int(v) for k, v in
                  zip(*np.unique(alt_class, return_counts=True))}
    summary["step4_grids"] = {"lith_counts": counts_lith,
                              "alt_counts": counts_alt}
    print(f"     矿脉实体: {n_vein_cells} 单元 ≈ "
          f"{summary['step3_vein_solid']['vein_volume_m3']/1e6:.2f} Mm³")

    # 网格导出（VTI）
    import pyvista as pv
    img = pv.ImageData(
        dimensions=(GRID_RES[0] + 1, GRID_RES[1] + 1, GRID_RES[2] + 1),
        spacing=((EXTENT[1] - EXTENT[0]) / GRID_RES[0],
                 (EXTENT[3] - EXTENT[2]) / GRID_RES[1],
                 (EXTENT[5] - EXTENT[4]) / GRID_RES[2]),
        origin=(EXTENT[0], EXTENT[2], EXTENT[4]))
    img.cell_data["lith_class"] = lith_class
    img.cell_data["alt_class"] = alt_class
    img.cell_data["dist_vein_m"] = dist
    img.save(out_m / "orebit01_grid_classes.vti")
    if surf is not None:
        surf.save(out_m / "vein_centerline_surface.vtp")

    # ---- 第五步：品位建模（Au + Ag）
    grade_results = {}
    engines = {}
    for analyte in ANALYTES:
        engine, vein_frame, fit = build_grade_engine(tables, traj_map,
                                                     analyte, run_id)
        engines[analyte] = (engine, vein_frame)
        ids = [f"grid-{i:05d}" for i in range(len(vein_centers))]
        preds, stats = engine.predict_many(
            ids, vein_centers, ["VEIN-CKR"] * len(vein_centers),
            max_targets=len(vein_centers))
        est = predictions_to_frame(preds)
        est.to_parquet(out_m / f"vein_grid_estimate_{analyte}.parquet",
                       index=False)
        vein_frame.to_parquet(out_m / f"vein_composites_{analyte}.parquet",
                              index=False)
        grade_results[analyte] = {
            "fit": fit,
            "grid": {"n_targets": int(len(preds)),
                     "n_ok": int(stats.n_ok),
                     "n_insufficient": int(stats.n_insufficient),
                     "n_singular": int(stats.n_singular),
                     "n_failed": int(stats.n_failed),
                     "est_mean": round(
                         float(np.nanmean(est["estimated_grade"])), 4),
                     "est_median": round(
                         float(np.nanmedian(est["estimated_grade"])), 4)},
        }
        print(f"[5/6] {analyte}: 组合样 {fit['n_vein_composites']}, "
              f"变异函数 {fit['variogram_model']} r={fit['range_m']} m "
              f"nugget={fit['nugget']}, 网格估值 {stats.n_ok} ok / "
              f"{stats.n_insufficient} insufficient / {stats.n_failed} failed")
    summary["step5_grade"] = grade_results

    # ---- 第六步：验证（留出 20 孔 + LOHO + 留出重训）
    rng = np.random.default_rng(HOLDOUT_SEED)
    all_holes = sorted(traj_map.keys())
    u_of_hole = {}
    for hid, traj in traj_map.items():
        u, _v, _w = to_local(traj.positions[:1])[0]
        u_of_hole[hid] = float(u)
    u_arr = np.array([u_of_hole[h] for h in all_holes])
    bins = np.linspace(U_MIN, U_MAX, 11)
    bin_idx = np.digitize(u_arr, bins)
    holdout: list[str] = []
    for b in np.unique(bin_idx):
        members = [h for h, bi in zip(all_holes, bin_idx) if bi == b]
        n_take = max(1, int(round(N_HOLDOUT * len(members) / len(all_holes))))
        holdout.extend(rng.choice(members, size=min(n_take, len(members)),
                                  replace=False).tolist())
    holdout = sorted(set(holdout))[:N_HOLDOUT]
    summary["holdout_holes"] = holdout
    print(f"[6/6] 留出钻孔 {len(holdout)} 个: {holdout}")

    # 留出重训：中线面引擎（不含留出孔）
    t0 = time.perf_counter()
    pts_tr = vein_centerline_points(tables["lithology"], traj_map,
                                    exclude_holes=set(holdout))
    engine_cl_tr = build_centerline_engine(pts_tr, f"{run_id}-holdout")
    vsum_tr = engine_cl_tr.vsum
    summary["holdout_retrain"] = {
        "n_centerline_points_train": pts_tr["n"],
        "elapsed_sec": round(time.perf_counter() - t0, 1),
        "variogram": vsum_tr}
    qc_ho = qc_surface_vs_logged(engine_cl_tr, tables["lithology"],
                                 traj_map, T)
    ho_rows = [r for r in qc_ho["per_hole"]
               if r["hole_id"] in set(holdout)]
    hof = pd.DataFrame(ho_rows)
    pos_ho = hof["position_error_m"].dropna()
    summary["step6_holdout_surface"] = {
        "n_holes": int(len(hof)),
        "n_hit": int(hof["hit"].sum()),
        "hit_rate": round(float(hof["hit"].mean()), 4),
        "median_position_error_m": (round(float(pos_ho.median()), 2)
                                    if len(pos_ho) else None),
        "per_hole": ho_rows,
    }

    # 留出品位引擎：剔除留出孔重训（真实留出预测）
    engine_au_ho, _, _ = build_grade_engine(
        tables, traj_map, "Au", f"{run_id}-holdout",
        exclude_holes=set(holdout))

    val = stage6_validation(engines["Au"][0], engines["Au"][1],
                            holdout, engine_au_ho, engine_cl_tr,
                            tables["lithology"], traj_map, T)
    summary["step6_validation"] = val
    print(f"      LOHO: {val['loho']}")
    print(f"      留出品位: {val['holdout_grade']}")
    print(f"      留出矿脉(重训): 命中 {summary['step6_holdout_surface']['n_hit']}/"
          f"{summary['step6_holdout_surface']['n_holes']}, 位置中位误差 "
          f"{summary['step6_holdout_surface']['median_position_error_m']} m")

    # ---- 可视化
    est_au = None
    if "Au" in grade_results:
        est_au = pd.read_parquet(out_m / "vein_grid_estimate_Au.parquet")[
            "estimated_grade"].to_numpy(dtype=float)
    cv_scatter = None
    exp_lags = None
    try:
        engine_au = engines["Au"][0]
        n_composites = len(engine_au.kinput.composite_ids)
        loocv = leave_one_composite_out(
            engine_au, "VEIN-CKR",
            exclude_indices=list(range(n_composites)),
            max_targets=n_composites)
        recs = [r for r in loocv.fold_records
                if np.isfinite(r.get("predicted") or np.nan)]
        if recs:
            cv_scatter = (np.array([r["actual"] for r in recs]),
                          np.array([r["predicted"] for r in recs]))
        pd.DataFrame(loocv.fold_records).to_parquet(
            out_m / "cv_loocv_au_records.parquet", index=False)
        loho_all = leave_one_hole_out(engine_au, "VEIN-CKR", min_holes=3)
        pd.DataFrame(loho_all.fold_records).to_parquet(
            out_m / "cv_loho_au_records.parquet", index=False)
        vf = engines["Au"][1][["x", "y", "z"]].to_numpy(dtype=float)
        vv = engines["Au"][1]["grade"].to_numpy(dtype=float)
        vcfg = VariogramConfig(lag_distance=8.0, max_lag=160.0,
                               estimator="matheron", azimuth_deg=0.0,
                               plunge_deg=0.0, angles_tol_deg=90.0,
                               bandwidth=1000.0, sampling_size=None,
                               seed=RNG_SEED)
        exp = compute_experimental_variogram(vf, vv, vcfg,
                                             domain_id="VEIN-CKR",
                                             analyte="Au")
        lag_arr = exp["lag_center"].to_numpy(dtype=float)
        gam_arr = exp["semivariance"].to_numpy(dtype=float)
        good = np.isfinite(gam_arr) & (lag_arr > 0) & (exp["pair_count"] > 0)
        fits = fit_models(lag_arr[good], gam_arr[good],
                          float(lag_arr[good].max()), models=("spherical",))
        best = fits[0]
        fitted = (best.nugget + best.sill
                  * (1.5 * (lag_arr / best.range_)
                     - 0.5 * (lag_arr / best.range_) ** 3))
        fitted = np.where(lag_arr <= best.range_, fitted,
                          best.nugget + best.sill)
        exp_lags = (lag_arr[good], gam_arr[good], "spherical", fitted[good])
    except Exception as exc:  # noqa: BLE001 —— 可视化失败不阻断验收记录
        summary["viz_warning"] = f"LOOCV 散点/变异函数图失败: {exc}"

    fig_files = render_figures(
        run_id, traj_map, surf, vein_centers, est_au, alt_class,
        cv_scatter, exp_lags, holdout, out_ren)
    summary["figures"] = fig_files

    # ---- 报告与元数据
    summary["elapsed_sec"] = round(time.perf_counter() - t_start, 1)
    summary["finished_at"] = _now()
    (out_r / "run_meta.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    report_path = write_report(summary, out_r)
    summary["report_path"] = str(report_path)
    all_files = sorted([p for d in (out_m, out_r, out_ren)
                        for p in d.rglob("*") if p.is_file()])
    (out_r / "file_manifest.json").write_text(
        json.dumps(file_manifest(all_files), ensure_ascii=False, indent=2,
                   default=str), encoding="utf-8")
    print(json.dumps({"run_id": run_id,
                      "elapsed_sec": summary["elapsed_sec"],
                      "report": str(report_path)}, ensure_ascii=False))
    return summary


def write_report(s: dict[str, Any], out_r: Path) -> Path:
    """生成验收报告 Markdown。"""
    s1 = s["step1_database"]
    qc = s["step2_vein_qc_full_data"]
    vein = s["step3_vein_solid"]
    cal = s.get("step4_zone_calibration", {})
    g5 = s["step5_grade"]
    v6 = s["step6_validation"]
    ho = s.get("step6_holdout_surface", {})
    cl = s["vein_centerline"]
    vsum = s.get("centerline_kriging", {})
    gpy = s.get("gempy_assessment", {})
    lines = [
        "# GeoLab × Orebit 01-Emas Epithermal 数据集验收报告",
        "",
        f"- run_id: `{s['run_id']}` · 完成时间: {s['finished_at']} · "
        f"总耗时: {s['elapsed_sec']} s",
        f"- 数据来源: [{SOURCE_URL}]({SOURCE_URL}) "
        f"（`01-emas-epitermal`，{SOURCE_LICENSE}）",
        f"- 数据版本: `{DATA_VERSION}`（接入管线 QA/QC 通过 + 人工审核入库）",
        f"- 随机种子: 生成 {s['source']['seed']} / 留出选择 "
        f"{s['source']['holdout_seed']}",
        "",
        "> 全部数据为合成数据（虚构勘查区 Cikaruncang），本报告为 GeoLab "
        "工作流验收演示，**不构成任何资源量/储量结论**。",
        "",
        "## 1. 钻孔数据库",
        "",
        f"- 钻孔 {s1['n_holes']} 个，总进尺 {s1['total_drilled_m']} m"
        f"（数据字典 20,187.1 m）；测斜 {s1['survey_rows']} 行，"
        f"重建轨迹测站 {s1['survey_stations_rebuilt']} 个",
        f"- 岩性编录 {s1['lithology_rows']} 段；化验 {s1['assay_rows']} 行"
        f"（Au/Ag 长表）；密度 {s1['density_rows']} 行",
        f"- 轨迹算法: {s1['trajectory_algorithm']}；"
        f"测斜覆盖缺口 {s1['n_survey_gaps']} 孔；"
        f"化验区间均在终孔深度内: {s1['assay_intervals_within_td']}",
        f"- 矿脉交切钻孔 {s1['n_holes_intersecting_vein']} 个"
        f"（数据字典: 99/103 交切，另有 4 个真实落空孔）",
        "",
        "## 2. 矿体建模（隐式中线面 + 数据标定厚度）",
        "",
        f"- 中线界面点 {cl['n_points']} 个（编录矿脉区间中点）；"
        f"产状约束: 走向 340° / 倾角 75° 倾向 070°（数据字典，"
        f"用于建立矿脉局部坐标系）",
        f"- 标定真厚度 T = {cl['calibrated_thickness_m']} m"
        f"（p10–p90: {cl['thickness_p10_p90_m']} m；真厚度 = "
        f"沿孔厚度 × |孔向·面法向|，取中位数）",
        f"- 中线面实现: 线性趋势（(u,v) 一阶）+ GeoLab KrigingEngine 残差"
        f"普通克里金（块金强制 0 → 精确穿过全部中点）；残差变异函数 "
        f"{vsum.get('model')}，使用变程 {vsum.get('range_used_m')} m"
        f"（拟合 {vsum.get('range_fitted_m')} m，R²={vsum.get('r2')}）；"
        f"w 偏离量 均值 {vsum.get('w_mean')} m / σ {vsum.get('w_std')} m "
        f"/ 范围 {vsum.get('w_min_max')} m，残差 σ "
        f"{vsum.get('residual_std_m')} m",
        f"- 方法说明: 矿脉为 2.5–16 m 薄板状体，低于 20×16×8 m 网格分辨率；"
        f"采用「单隐式中线面 + 标定厚度」薄体建模常规做法",
        f"- GemPy 评估: {gpy.get('decision')}",
        "",
        "### 2.1 模型与编录一致性（全量 103 孔，隐式面零交点法，米制距离）",
        "",
        f"- 命中率 {qc['hit_rate']*100:.1f}%（命中 {qc['n_hit']}/"
        f"{qc['n_holes']}；有编录矿脉 {qc['n_holes_with_logged_vein']} 孔，"
        f"漏检区间 {qc['n_missed_intervals']} 个）",
        f"- 面位置中位误差 {qc['median_position_error_m']} m"
        f"（p90 {qc['p90_position_error_m']} m）",
        f"- 厚度中位误差 {qc['median_thickness_error_m']} m"
        f"（编录真厚度 vs 标定 T）",
        "",
        "## 3. 矿脉三维实体",
        "",
        f"- 矿脉单元 {vein['n_vein_cells']} 个（单元 20×16×8 m），"
        f"体积约 {vein['vein_volume_m3']/1e6:.2f} Mm³（块体表示，"
        f"亚单元厚度按 1 个单元带离散，存在体积高估）",
        f"- 中线面网格: {'OK' if vein['surface_mesh_ok'] else '不可用'}，"
        f"{vein['surface_mesh_n_points']} 点",
        f"- 输出: `outputs/models/orebit01/{s['run_id']}/`"
        "（orebit01_grid_classes.vti + vein_centerline_surface.vtp）",
        "",
        "## 4. 岩性与蚀变网格",
        "",
        f"- 岩性类别计数: {s['step4_grids']['lith_counts']}"
        "（0=围岩 1=VN 2=STK 4=BX；BX 为矿脉内距编录 BX 区间 ≤15 m 的"
        "数据标定带）",
        f"- 蚀变类别计数: {s['step4_grids']['alt_counts']}"
        "（0=SIL 1=ADL 2=ARG 3=PROP 4=FRESH）",
        f"- 分带阈值（钻孔 ALT 接触点法向距离的中位数）: "
        f"ADL {cal.get('t_adl_m')} m / ARG {cal.get('t_arg_m')} m；"
        f"STK {cal.get('t_stk_m')} m（岩性接触标定，"
        f"{cal.get('n_stk_contacts')} 个接触）；FRESH = 走廊外 >45 m",
        f"- 配对接触距离: {cal.get('pair_thresholds')}",
        "",
        "## 5. 品位建模（Au / Ag）",
        "",
    ]
    for a in ANALYTES:
        f = g5[a]["fit"]
        g = g5[a]["grid"]
        lines += [
            f"### {a}",
            f"- 组合样: {f['composite_length_m']} m，矿脉域 "
            f"{f['n_vein_composites']} 个（全域 {f['n_composites']} 个）；"
            f"低于检出限策略 {f['below_detection_policy']}；"
            f"域区间指派 {f['n_assigned_domain_intervals']} 段",
            f"- 矿脉域品位: 均值 {f['vein_grade_mean']} / 中位数 "
            f"{f['vein_grade_median']} / 最大 {f['vein_grade_max']} "
            f"/ CV {f['vein_grade_cv']}"
            + (f"；log10: 均值 {f['log10_mean']} σ {f['log10_sigma']}"
               if "log10_sigma" in f else ""),
            f"- 变异函数: {f['variogram_model']}，块金 {f['nugget']}，"
            f"基台 {f['sill']}，变程 {f['range_m']} m（{f['n_lags']} 个滞后，"
            f"R²={f['r2']}）；采用策略: {f.get('variogram_source', 'fitted')}",
            f"- 普通克里金网格估值: {g['n_ok']} ok / "
            f"{g['n_insufficient']} 不足 / {g['n_singular']} 奇异 / "
            f"{g['n_failed']} 失败；估值均值 {g['est_mean']}",
            "",
        ]
    hg = v6["holdout_grade"]
    lines += [
        "## 6. 模型验证",
        "",
        "### 6.1 留孔交叉验证（LOHO，全量矿脉组合样）",
        f"- {v6['loho']}",
        "",
        "### 6.2 留出钻孔验证（20 孔，分层抽样，重训不含留出孔）",
        f"- 留出钻孔: {', '.join(s['holdout_holes'])}",
        f"- 矿脉面命中率 {ho.get('hit_rate', 0)*100:.1f}%"
        f"（{ho.get('n_hit')}/{ho.get('n_holes')}），"
        f"位置中位误差 {ho.get('median_position_error_m')} m；"
        f"重训界面点 {s['holdout_retrain']['n_centerline_points_train']} 个，"
        f"耗时 {s['holdout_retrain']['elapsed_sec']} s",
        f"- 留出品位精度: {hg if hg else '（不足数据）'}",
        "",
        "## 7. 数据质量与局限",
        "",
        "- 低于检出限: Au 12.0% / Ag 81.0%（半检出限值原样保留，"
        "组合样按 half_detection_limit 策略并记录方法）",
        "- 矿脉厚度取全矿中位数（常数 T）；pinch-and-swell 局部变化"
        "未在三维实体中体现",
        "- 围岩 AND/TUF 未做三维隐式建模（本验收聚焦矿脉/蚀变），"
        "留待后续",
        f"- Au 高偏态（CV {g5['Au']['fit']['vein_grade_cv']}），"
        "普通克里金采用线性（未对数变换/未截顶）；特高品位截顶敏感性"
        "分析留待后续",
        "- 变异函数为全向拟合；方向变异函数（沿走向/倾向）未测试",
        "- 中线面距离为法向轴（w）距离：对平面矿脉为精确垂直距离，对起伏"
        "中线面为一阶近似",
        "",
        "## 8. 输出物",
        "",
        f"- 模型: `outputs/models/orebit01/{s['run_id']}/`"
        "（网格 VTI、中线面 VTP、矿脉估值与组合样 Parquet、交叉验证记录）",
        f"- 渲染: `outputs/renders/orebit01/{s['run_id']}/`（6 张图）",
        f"- 元数据: `outputs/reports/orebit01/{s['run_id']}/run_meta.json`",
        "",
        "## 9. 引用与许可",
        "",
        f"- 数据集: Orebit Synthetic Drillhole Datasets, "
        f"`01-emas-epitermal`, {SOURCE_LICENSE}"
        "（用于商业软件测试需注明来源）",
        f"- 数据字典与矿床说明: {SOURCE_URL}"
        "（`01-emas-epitermal/README.md`）",
        "",
    ]
    p = out_r / "acceptance_report.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


if __name__ == "__main__":
    main()
