"""GeoLab — Phase 3F-2 演示管线：三维普通克里金 + 交叉验证。

数据来源（全部为人工合成数据，非真实矿床）：
- Phase 3F-1 空间样品表（16 个 Mo 组合样，合成钻孔 DH-001/DH-002）→
  点位估值、LOOCV、留孔（2 孔 <3 报告数据不足）、空间分块；
- tests/fixtures/field_iso_spherical.csv（Cholesky 精确合成场，600 点，
  按索引分派 15 个合成钻孔）→ 留孔/空间分块/敏感性演示（明确标注合成）。

纪律：
- 估值使用 Phase 3F-1 已审核拟合参数（spherical），禁止估值时自动重拟合；
- exact_values 明确为 true；cond_err 显式 0；
- 点位估值 = 组合样中点作为点支持近似（run_meta 注明），
  不是块体平均品位，不用于资源量计算；
- 负估值不截零、不截顶；不足邻域保留状态，不用全域平均替代；
- 留孔钻孔不足时如实报告数据不足，不伪造验证结果；
- 交叉验证变异函数参数冻结 → 标注 fixed-variogram conditional validation；
- 随机采样固定种子；合成数据不得冒充真实矿床成果。
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

from data_engine.provenance import file_manifest, new_run_id, sha256_file
from kriging_engine import (
    KrigingEngine,
    KrigingInput,
    KrigingModelConfig,
    KrigingRunMetadata,
    build_covmodel,
    predictions_to_frame,
)
from neighborhood_engine import NeighborhoodConfig
from validation import (
    by_group_metrics,
    compute_metrics,
    leave_one_composite_out,
    leave_one_hole_out,
    spatial_block_cv,
)

FIX = PROJECT_ROOT / "tests" / "fixtures"
SPATIAL_IN = (PROJECT_ROOT / "data" / "processed" / "spatial_samples"
              / "F1-20261214-143820-da26de" / "spatial_samples.parquet")
FITTED_IN = (PROJECT_ROOT / "outputs" / "models" / "variograms" / "fitted"
             / "F1-20261214-143820-da26de" / "fitted_parameters_synth_iso.csv")
FIELD_ISO = FIX / "field_iso_spherical.csv"

OUT_KRIGING = PROJECT_ROOT / "outputs" / "models" / "kriging"
OUT_REPORT = PROJECT_ROOT / "outputs" / "reports" / "kriging"
OUT_CV = PROJECT_ROOT / "outputs" / "reports" / "cross_validation"

RNG_SEED = 20261214          # 固定随机种子（敏感性采样可复现）
N_SYNTH_HOLES = 15           # 合成场 600 点 → 15 个合成钻孔（每 40 点一孔）
CV_SAMPLE_SIZE = 150         # 合成场 LOOCV 采样目标数（固定种子）
SENS_SAMPLE_SIZE = 120       # 敏感性实验采样目标数（固定种子）
SENS_BLOCK_SIZES = [(20, 20, 20), (40, 40, 40)]


def _versions() -> dict:
    import gstools, pykrige
    return {
        "python": sys.version.split()[0],
        "gstools": gstools.__version__,
        "pykrige": pykrige.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
    }


def _sha256(path: Path) -> str:
    return sha256_file(path)


def _plot_pyvista_png(plotter, path: Path) -> None:
    import pyvista as pv
    pv.OFF_SCREEN = True
    path.parent.mkdir(parents=True, exist_ok=True)
    plotter.show(screenshot=str(path))
    plotter.close()


# ---------------------------------------------------------------- 引擎装配
def build_spatial_engine(run_id: str):
    """由 Phase 3F-1 空间样品与拟合参数装配估值引擎。"""
    frame = pd.read_parquet(SPATIAL_IN)
    fits = pd.read_csv(FITTED_IN)
    row = fits[fits["model"] == "spherical"].iloc[0]
    nugget = float(row["nugget"])
    sill = float(row["sill"])
    rng = float(row["range"])

    kc = KrigingModelConfig(
        model_type="spherical", nugget=nugget, sill=sill,
        major_range=rng, semi_major_range=rng, minor_range=rng,
        major_azimuth_deg=0.0, major_plunge_deg=0.0,
        rotation_convention="azplunge_clockwise_from_north",
        exact_values=True, cond_err=0.0,
        variogram_model_id=f"F1-fitted-spherical-{run_id}")
    model, model_id = build_covmodel(kc)

    pts = frame[["x", "y", "z"]].to_numpy(dtype=float)
    ki = KrigingInput(
        composite_ids=frame["composite_id"].astype(str).tolist(),
        points=pts,
        grades=frame["grade"].to_numpy(dtype=float),
        hole_ids=frame["hole_id"].astype(str).tolist(),
        domain_ids=frame["estimation_domain_id"].astype(str).tolist(),
        analyte="Mo", unit=frame["unit"].iloc[0],
        run_id=run_id)
    # 全向拟合（各向同性）→ 搜索椭球退化为球，半径 1.5×变程
    ncfg = NeighborhoodConfig(
        major_range=rng * 1.5, semi_major_range=rng * 1.5,
        minor_range=rng * 1.5, major_azimuth_deg=0.0, major_plunge_deg=0.0,
        min_points=2, max_points=10, max_samples_per_hole=5,
        min_sectors=2, max_per_sector=5)
    return KrigingEngine(model, model_id, ki, ncfg, kc), frame


def build_synth_engine(run_id: str, profile: dict):
    """合成多孔场引擎（明确标注合成演示；变异函数参数取自合成场生成参数）。"""
    df = pd.read_csv(FIELD_ISO)
    pts = df[["x", "y", "z"]].to_numpy(dtype=float)
    g = df["value"].to_numpy(dtype=float)
    n = len(df)
    holes = [f"SYN-H{i // (n // N_SYNTH_HOLES):02d}" for i in range(n)]
    kc = KrigingModelConfig(
        model_type="spherical", nugget=0.05, sill=1.0,
        major_range=30.0, semi_major_range=30.0, minor_range=30.0,
        exact_values=True, cond_err=0.0,
        variogram_model_id=f"SYNTH-iso-spherical-{run_id}")
    model, model_id = build_covmodel(kc)
    ki = KrigingInput(
        composite_ids=[f"SYN-C{i:04d}" for i in range(n)],
        points=pts, grades=g, hole_ids=holes,
        domain_ids=["SYN-DEMO"] * n,
        analyte="demo", unit="合成演示", run_id=run_id)
    ncfg = NeighborhoodConfig(
        major_range=45.0, semi_major_range=45.0, minor_range=45.0,
        major_azimuth_deg=0.0, major_plunge_deg=0.0,
        min_points=int(profile["min_points"]),
        max_points=int(profile["max_points"]),
        max_samples_per_hole=int(profile["max_samples_per_hole"]),
        min_sectors=2, max_per_sector=int(profile["max_points"]))
    return KrigingEngine(model, model_id, ki, ncfg, kc), df


# ---------------------------------------------------------------- 估值步骤
def step_point_estimation(engine, frame, domain: str, out_dir: Path) -> dict:
    """网格点位估值 + 已知测试点位（样品自身坐标）估值。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    dom = frame[frame["estimation_domain_id"] == domain]
    p = dom[["x", "y", "z"]].to_numpy(dtype=float)
    lo, hi = p.min(axis=0), p.max(axis=0)
    pad = np.maximum((hi - lo) * 0.1, 5.0)
    xs = np.linspace(lo[0] - pad[0], hi[0] + pad[0], 12)
    ys = np.linspace(lo[1] - pad[1], hi[1] + pad[1], 12)
    zs = np.linspace(lo[2] - pad[2], hi[2] + pad[2], 5)
    grid_preds, gstats = engine.predict_grid(xs, ys, zs, domain,
                                             max_targets=1000)
    grid_df = predictions_to_frame(grid_preds)
    grid_df.to_parquet(out_dir / "grid_predictions.parquet", index=False)

    # 已知测试点位 = 域内样品自身坐标（点位估值与样品点重合场景）
    ids = dom["composite_id"].astype(str).tolist()
    pt_preds, pstats = engine.predict_many(ids, p, [domain] * len(p),
                                           max_targets=200)
    pt_df = predictions_to_frame(pt_preds)
    pt_df.to_parquet(out_dir / "point_predictions.parquet", index=False)
    return {
        "domain": domain,
        "n_grid_targets": len(grid_preds),
        "grid_status": {"ok": gstats.n_ok, "insufficient": gstats.n_insufficient,
                        "singular": gstats.n_singular, "failed": gstats.n_failed,
                        "elapsed_sec": gstats.elapsed_sec},
        "n_point_targets": len(pt_preds),
        "point_status": {"ok": pstats.n_ok, "insufficient": pstats.n_insufficient,
                         "singular": pstats.n_singular, "failed": pstats.n_failed},
        "grid_edges": {"x": xs.tolist(), "y": ys.tolist(), "z": zs.tolist()},
    }


# ---------------------------------------------------------------- 交叉验证
def step_cv_spatial(engine, frame, out_dir: Path) -> dict:
    """16 点空间样品：逐域 LOOCV + 留孔 + 空间分块（全部固定变异函数）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(frame)
    domains = sorted(frame["estimation_domain_id"].unique())
    loo_by_domain, hole_by_domain, block_by_domain = {}, {}, {}
    for d in domains:
        idx = [i for i in range(n)
               if frame["estimation_domain_id"].iloc[i] == d]
        r = leave_one_composite_out(engine, d, idx)
        recs = [x for x in r.fold_records if x.get("predicted") is not None]
        pd.DataFrame(r.fold_records).to_parquet(
            out_dir / f"cv_loocv_{d}.parquet", index=False)
        if recs:
            loo_by_domain[d] = compute_metrics(
                [x["actual"] for x in recs],
                [x["predicted"] for x in recs],
                [x["kriging_std"] for x in recs], label=f"LOOCV-{d}")
        h = leave_one_hole_out(engine, d, min_holes=3)
        hole_by_domain[d] = {"notes": h.notes, "fold_records": h.fold_records}
        bs = spatial_block_cv(engine, d, [(20, 20, 20), (30, 30, 30)])
        block_by_domain[d] = [
            {"scale": list(s), "notes": r.notes,
             "fold_records": r.fold_records}
            for s, r in zip([(20, 20, 20), (30, 30, 30)], bs)]
        pd.DataFrame(h.fold_records).to_parquet(
            out_dir / f"cv_leave_one_hole_out_{d}.parquet", index=False)
        for k, r in enumerate(bs):
            pd.DataFrame(r.fold_records).to_parquet(
                out_dir / f"cv_spatial_block_scale{k+1}_{d}.parquet",
                index=False)
    summary = {
        "loocv_by_domain": loo_by_domain,
        "leave_one_hole_out": hole_by_domain,
        "spatial_block": block_by_domain,
    }
    (out_dir / "cv_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return summary


def step_cv_synth(engine, out_dir: Path) -> dict:
    """合成多孔场：留孔 15 折 + 空间分块两尺度 + LOOCV 采样。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(engine.kinput.composite_ids)
    rng = np.random.default_rng(RNG_SEED)
    loo_idx = rng.choice(n, size=min(CV_SAMPLE_SIZE, n), replace=False)
    loo = leave_one_composite_out(engine, "SYN-DEMO", loo_idx.tolist())
    hole = leave_one_hole_out(engine, "SYN-DEMO", min_holes=3)
    blocks = spatial_block_cv(engine, "SYN-DEMO", SENS_BLOCK_SIZES,
                              max_targets_per_scale=400)
    pd.DataFrame(loo.fold_records).to_parquet(
        out_dir / "synth_cv_loocv_sampled.parquet", index=False)
    pd.DataFrame(hole.fold_records).to_parquet(
        out_dir / "synth_cv_leave_one_hole_out.parquet", index=False)
    for k, r in enumerate(blocks):
        pd.DataFrame(r.fold_records).to_parquet(
            out_dir / f"synth_cv_spatial_block_scale{k+1}.parquet", index=False)

    def _m(records, label):
        recs = [x for x in records
                if x.get("predicted") is not None
                and np.isfinite(x["predicted"])]
        if not recs:
            return {"label": label, "n": 0}
        return compute_metrics([x["actual"] for x in recs],
                               [x["predicted"] for x in recs],
                               [x["kriging_std"] for x in recs],
                               label=label)

    def _fold_level_metrics(fold_records, label):
        """折级汇总记录（LOHO/空间分块）按样品数加权聚合为整体指标。"""
        recs = [r for r in fold_records
                if r.get("n", 0) and r.get("rmse") is not None]
        if not recs:
            return {"label": label, "n": 0}
        n_tot = float(sum(r["n"] for r in recs))
        me = sum(r["n"] * r["me"] for r in recs) / n_tot
        mae = sum(r["n"] * r["mae"] for r in recs) / n_tot
        rmse = float(np.sqrt(
            sum(r["n"] * r["rmse"] ** 2 for r in recs) / n_tot))
        return {"label": label, "n": int(n_tot), "me": me, "mae": mae,
                "rmse": rmse, "n_folds": len(recs)}

    summary = {
        "loocv_sampled": {
            "n_targets": len(loo_idx), "seed": RNG_SEED,
            "metrics": _m(loo.fold_records, "LOOCV-sampled"),
            "notes": loo.notes},
        "leave_one_hole_out": {
            "n_folds": len(hole.fold_records),
            "metrics": _fold_level_metrics(hole.fold_records, "LOHO"),
            "notes": hole.notes},
        "spatial_block": [
            {"scale": list(bs), "notes": r.notes,
             "metrics": _fold_level_metrics(
                 r.fold_records, f"Block-{list(bs)}")}
            for bs, r in zip(SENS_BLOCK_SIZES, blocks)],
    }
    (out_dir / "synth_cv_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return summary


# ---------------------------------------------------------------- 敏感性
def step_sensitivity(run_id: str, out_dir: Path) -> dict:
    """邻域参数敏感性：small/medium/large × 固定采样 LOOCV。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    profiles = {
        "small": {"min_points": 2, "max_points": 8, "max_samples_per_hole": 3},
        "medium": {"min_points": 4, "max_points": 16, "max_samples_per_hole": 4},
        "large": {"min_points": 8, "max_points": 32, "max_samples_per_hole": 8},
    }
    df = pd.read_csv(FIELD_ISO)
    rng = np.random.default_rng(RNG_SEED)
    idx = rng.choice(len(df), size=SENS_SAMPLE_SIZE, replace=False)
    rows = []
    for name, prof in profiles.items():
        eng, _ = build_synth_engine(run_id, prof)
        loo = leave_one_composite_out(eng, "SYN-DEMO", idx.tolist())
        recs = [x for x in loo.fold_records if x.get("predicted") is not None]
        m = compute_metrics([x["actual"] for x in recs],
                            [x["predicted"] for x in recs],
                            [x["kriging_std"] for x in recs],
                            label=name)
        m["profile"] = name
        m["max_points"] = prof["max_points"]
        m["max_samples_per_hole"] = prof["max_samples_per_hole"]
        m["elapsed_sec"] = getattr(loo, "elapsed_sec", None)
        rows.append(m)
    pd.DataFrame(rows).to_parquet(out_dir / "sensitivity.parquet", index=False)
    return {"seed": RNG_SEED, "n_targets": int(len(idx)), "rows": rows}


# ---------------------------------------------------------------- 可视化
def plot_figures(engine, frame, domain, grid_df, pt_df, sens_rows,
                 report_dir: Path, cv_dir: Path) -> dict:
    import pyvista as pv
    report_dir.mkdir(parents=True, exist_ok=True)
    cv_dir.mkdir(parents=True, exist_ok=True)
    files = {}

    # 1) 三维组合样分布（按估值域着色）
    pl = pv.Plotter(off_screen=True, window_size=[1200, 900])
    for d in sorted(frame["estimation_domain_id"].unique()):
        sub = frame[frame["estimation_domain_id"] == d]
        cloud = pv.PolyData(sub[["x", "y", "z"]].to_numpy())
        pl.add_mesh(cloud, point_size=14, render_points_as_spheres=True,
                    label=d)
    pl.add_legend()
    files["spatial_samples_3d.png"] = report_dir / "spatial_samples_3d.png"
    _plot_pyvista_png(pl, files["spatial_samples_3d.png"])

    # 2) 估值点与网格估值品位空间分布
    ok = grid_df[grid_df["estimation_status"] == "OK"]
    pl = pv.Plotter(off_screen=True, window_size=[1200, 900])
    pts = ok[["x", "y", "z"]].to_numpy()
    cloud = pv.PolyData(pts)
    cloud["grade"] = ok["estimated_grade"].to_numpy()
    pl.add_mesh(cloud, scalars="grade", cmap="viridis", point_size=10,
                render_points_as_spheres=True, clim=[grid_df.estimated_grade.min(),
                                                     grid_df.estimated_grade.max()])
    pl.add_scalar_bar(title="estimated grade")
    files["kriging_grid_estimate_3d.png"] = \
        report_dir / "kriging_grid_estimate_3d.png"
    _plot_pyvista_png(pl, files["kriging_grid_estimate_3d.png"])

    # 3) Kriging Variance 分布
    pl = pv.Plotter(off_screen=True, window_size=[1200, 900])
    cloud = pv.PolyData(pts)
    cloud["var"] = ok["kriging_variance"].to_numpy()
    pl.add_mesh(cloud, scalars="var", cmap="inferno", point_size=10,
                render_points_as_spheres=True)
    pl.add_scalar_bar(title="kriging variance")
    files["kriging_variance_3d.png"] = report_dir / "kriging_variance_3d.png"
    _plot_pyvista_png(pl, files["kriging_variance_3d.png"])

    # 4) 搜索椭球 + 邻域样品（演示目标点）
    dom = frame[frame["estimation_domain_id"] == domain]
    target = dom[["x", "y", "z"]].to_numpy(dtype=float).mean(axis=0)
    nres = engine.neighborhood.search(target, domain)
    pl = pv.Plotter(off_screen=True, window_size=[1200, 900])
    dom_pts = dom[["x", "y", "z"]].to_numpy(dtype=float)
    pl.add_mesh(pv.PolyData(dom_pts), color="grey", point_size=9,
                render_points_as_spheres=True, label="samples")
    if nres.indices:
        neigh = dom_pts[nres.indices]
        pl.add_mesh(pv.PolyData(neigh), color="red", point_size=13,
                    render_points_as_spheres=True, label="neighbors")
    r = engine.neighborhood.config.major_range
    sph = pv.Sphere(radius=r, center=target)
    pl.add_mesh(sph, color="cyan", opacity=0.18, style="wireframe",
                label="search ellipsoid")
    pl.add_mesh(pv.PolyData(target[None, :]), color="yellow", point_size=16,
                render_points_as_spheres=True, label="target")
    pl.add_legend()
    files["search_ellipsoid.png"] = report_dir / "search_ellipsoid.png"
    _plot_pyvista_png(pl, files["search_ellipsoid.png"])

    # 5) 实测 vs 估值散点（LOOCV，全域拼接逐域折）
    loo_all = pd.concat([pd.read_parquet(cv_dir / f"cv_loocv_{d}.parquet")
                         for d in frame["estimation_domain_id"].unique()],
                        ignore_index=True)
    ok_rec = loo_all[loo_all["predicted"].notna()]
    fig, ax = plt.subplots(figsize=(8, 7))
    ax.scatter(ok_rec["actual"], ok_rec["predicted"], s=40, alpha=0.75,
               c="steelblue", edgecolors="k", linewidths=0.4)
    lims = [min(ok_rec["actual"].min(), ok_rec["predicted"].min()),
            max(ok_rec["actual"].max(), ok_rec["predicted"].max())]
    ax.plot(lims, lims, "r--", lw=1.2, label="1:1")
    slope, intercept = np.polyfit(ok_rec["actual"], ok_rec["predicted"], 1)
    ax.plot(lims, [slope * x + intercept for x in lims], "g-", lw=1.2,
            label=f"回归 y={slope:.2f}x+{intercept:.2f}")
    ax.set_xlabel("实测品位 (LOOCV)")
    ax.set_ylabel("估值品位")
    ax.set_title("实测 vs 估值散点（LOOCV，fixed-variogram）")
    ax.legend()
    fig.tight_layout()
    files["estimate_vs_actual_scatter.png"] = \
        cv_dir / "estimate_vs_actual_scatter.png"
    fig.savefig(files["estimate_vs_actual_scatter.png"], dpi=130)
    plt.close(fig)

    # 6) 误差直方图
    err = (ok_rec["predicted"] - ok_rec["actual"]).to_numpy()
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.hist(err, bins=12, color="steelblue", edgecolor="k", alpha=0.85)
    ax.axvline(err.mean(), color="r", lw=1.5,
               label=f"ME={err.mean():.3f}")
    ax.axvline(0, color="k", lw=0.8, ls=":")
    ax.set_xlabel("误差 (估值 - 实测)")
    ax.set_ylabel("频数")
    ax.set_title("LOOCV 误差直方图")
    ax.legend()
    fig.tight_layout()
    files["residual_histogram.png"] = cv_dir / "residual_histogram.png"
    fig.savefig(files["residual_histogram.png"], dpi=130)
    plt.close(fig)

    # 7) 标准化误差图
    std_err = (err / ok_rec["kriging_std"].to_numpy())
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.scatter(ok_rec["actual"], std_err, s=35, alpha=0.75, c="darkorange",
               edgecolors="k", linewidths=0.4)
    for z, label in ((1.645, "90% PI"), (1.96, "95% PI")):
        ax.axhline(z, color="r", ls="--", lw=1)
        ax.axhline(-z, color="r", ls="--", lw=1)
    ax.axhline(0, color="k", lw=0.8)
    ax.set_xlabel("实测品位")
    ax.set_ylabel("标准化误差")
    ax.set_title("标准化误差（虚线为 90%/95% 预测区间）")
    fig.tight_layout()
    files["standardized_errors.png"] = cv_dir / "standardized_errors.png"
    fig.savefig(files["standardized_errors.png"], dpi=130)
    plt.close(fig)

    # 8) 敏感性对比
    fig, ax = plt.subplots(figsize=(8, 5))
    names = [r["label"] for r in sens_rows]
    rmse = [r["rmse"] for r in sens_rows]
    mae = [r["mae"] for r in sens_rows]
    x = np.arange(len(names))
    w = 0.36
    ax.bar(x - w / 2, rmse, w, label="RMSE", color="steelblue")
    ax.bar(x + w / 2, mae, w, label="MAE", color="darkorange")
    ax.set_xticks(x, names)
    ax.set_xlabel("邻域配置（max_points）")
    ax.set_ylabel("误差")
    ax.set_title("不同搜索邻域敏感性（LOOCV，固定种子采样）")
    ax.legend()
    fig.tight_layout()
    files["sensitivity_neighborhood.png"] = cv_dir / "sensitivity_neighborhood.png"
    fig.savefig(files["sensitivity_neighborhood.png"], dpi=130)
    plt.close(fig)

    # 9) 留孔预测误差空间分布（合成多孔场）
    hole_parquet = cv_dir / "synth_cv_leave_one_hole_out.parquet"
    if hole_parquet.exists():
        hdf = pd.read_parquet(hole_parquet)
        hdf = hdf[hdf["rmse"].notna()]
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.bar(hdf["fold"].astype(str), hdf["rmse"], color="steelblue",
               edgecolor="k")
        ax.set_xlabel("留出钻孔")
        ax.set_ylabel("RMSE")
        ax.set_title("留孔交叉验证逐孔 RMSE（合成多孔场演示）")
        fig.tight_layout()
        files["loo_hole_rmse.png"] = cv_dir / "loo_hole_rmse.png"
        fig.savefig(files["loo_hole_rmse.png"], dpi=130)
        plt.close(fig)

    # 10) 预测区间覆盖对比
    cover = {k: [r[f"pi_{k}_coverage"] for r in sens_rows
                 if f"pi_{k}_coverage" in r] for k in (90, 95)}
    fig, ax = plt.subplots(figsize=(8, 5))
    x = np.arange(len(names))
    ax.bar(x - w / 2, cover[90], w, label="90% PI", color="steelblue")
    ax.bar(x + w / 2, cover[95], w, label="95% PI", color="darkorange")
    ax.axhline(0.90, color="b", ls=":", lw=1)
    ax.axhline(0.95, color="orange", ls=":", lw=1)
    ax.set_xticks(x, names)
    ax.set_ylim(0, 1.05)
    ax.set_xlabel("邻域配置")
    ax.set_ylabel("覆盖率")
    ax.set_title("90%/95% 预测区间覆盖率")
    ax.legend()
    fig.tight_layout()
    files["pi_coverage.png"] = cv_dir / "pi_coverage.png"
    fig.savefig(files["pi_coverage.png"], dpi=130)
    plt.close(fig)

    return {k: str(v) for k, v in files.items()}


# ---------------------------------------------------------------- 主流程
def main() -> dict:
    t_start = time.perf_counter()
    run_id = new_run_id("F2")
    out_k = OUT_KRIGING / run_id
    out_r = OUT_REPORT / run_id
    out_cv = OUT_CV / run_id
    for d in (out_k, out_r, out_cv):
        d.mkdir(parents=True, exist_ok=True)

    engine, frame = build_spatial_engine(run_id)
    domains = frame["estimation_domain_id"].value_counts()
    main_domain = str(domains.idxmax())

    # 点位估值
    est_summary = step_point_estimation(engine, frame, main_domain, out_k)
    grid_df = pd.read_parquet(out_k / "grid_predictions.parquet")
    pt_df = pd.read_parquet(out_k / "point_predictions.parquet")

    # 交叉验证（16 点空间样品）
    cv_spatial = step_cv_spatial(engine, frame, out_cv)

    # 合成多孔演示
    synth_engine, _ = build_synth_engine(
        run_id, {"min_points": 4, "max_points": 16, "max_samples_per_hole": 4})
    cv_synth = step_cv_synth(synth_engine, out_cv)

    # 敏感性
    sens = step_sensitivity(run_id, out_cv)

    # 可视化
    fig_files = plot_figures(engine, frame, main_domain, grid_df, pt_df,
                             sens["rows"], out_r, out_cv)

    # 运行元数据
    meta = KrigingRunMetadata(
        run_id=run_id,
        model_config=engine.kconfig.to_dict(),
        neighborhood_config=engine.neighborhood.config.to_dict(),
        input_sha256={
            "spatial_samples.parquet": _sha256(SPATIAL_IN),
            "fitted_parameters_synth_iso.csv": _sha256(FITTED_IN),
            "field_iso_spherical.csv": _sha256(FIELD_ISO),
        },
        software_versions=_versions(),
        n_targets=est_summary["n_grid_targets"] + est_summary["n_point_targets"],
        n_ok=est_summary["grid_status"]["ok"] + est_summary["point_status"]["ok"],
        n_insufficient=est_summary["grid_status"]["insufficient"]
        + est_summary["point_status"]["insufficient"],
        n_singular=est_summary["grid_status"]["singular"]
        + est_summary["point_status"]["singular"],
        n_failed=est_summary["grid_status"]["failed"]
        + est_summary["point_status"]["failed"],
        extra={
            "rng_seed": RNG_SEED,
            "main_domain": main_domain,
            "domain_counts": domains.to_dict(),
            "point_estimation": est_summary,
            "cv_spatial_notes": {
                "loocv": cv_spatial["loocv_by_domain"],
                "loo_hole": {d: v["notes"]
                             for d, v in cv_spatial["leave_one_hole_out"].items()},
            },
            "cv_synth_summary": cv_synth,
            "sensitivity": {r["label"]: r for r in sens["rows"]},
            "figures": fig_files,
            "elapsed_sec": round(time.perf_counter() - t_start, 2),
            "synth_holes": N_SYNTH_HOLES,
        })
    meta.save(out_r / "run_meta.json")
    out_files = sorted([p for d in (out_k, out_r, out_cv)
                        for p in d.rglob("*") if p.is_file()])
    manifest = file_manifest(out_files)
    (out_r / "file_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    print(json.dumps({"run_id": run_id, "elapsed_sec": meta.extra["elapsed_sec"],
                      "grid_ok": est_summary["grid_status"],
                      "point_ok": est_summary["point_status"],
                      "figures": len(fig_files),
                      "sens": {r["label"]: round(r["rmse"], 4)
                               for r in sens["rows"]}},
                     ensure_ascii=False, indent=2))
    return {"run_id": run_id, "meta": meta}


if __name__ == "__main__":
    main()
