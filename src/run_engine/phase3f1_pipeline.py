"""GeoLab — Phase 3F-1 演示管线：空间定位 → 空间统计 → 去丛集 → 变异函数 → 理论拟合。

数据来源（全部为人工合成数据，非真实矿床）：
- Phase 3E 组合样（合成钻孔 DH-001/DH-002）→ 空间样品定位、空间统计、Downhole；
- tests/fixtures 合成空间场（Cholesky 精确协方差）→ 3D 变异函数演示、
  方向对比、理论拟合、去丛集敏感性演示。

纪律：
- 不执行块体模型 / 克里金 / 资源量；
- 去丛集权重仅诊断参考，不自动替代算术平均、不自动选 cell size；
- 不跨估值域混算变异函数；主方向由参数显式指定；
- 不自动特高品位截顶；合成数据不得冒充真实矿床成果。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from data_engine.provenance import file_manifest, new_run_id, sha256_file
from data_engine.readers import read_collar_csv, read_survey_csv
from declustering_engine import (CellDeclusteringConfig, cell_declustering,
                                 save_declustering, sensitivity_analysis)
from spatial_statistics_engine import (domain_density, hole_spacing,
                                       locate_composites, nn_statistics,
                                       pair_distance_stats,
                                       save_spatial_samples,
                                       search_distance_pair_counts,
                                       xyz_summary)
from variogram_engine import (VariogramConfig, aggregate_downhole,
                              compute_all_directions,
                              compute_experimental_variogram,
                              downhole_variogram, fit_models, save_fits,
                              save_experimental)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

FIX = PROJECT_ROOT / "tests" / "fixtures"
COMPOSITES_IN = (PROJECT_ROOT / "data" / "processed" / "composites"
                 / "E3-20261214-134245-a737fc" / "composites.parquet")
COLLAR_IN = FIX / "collar_good.csv"
SURVEY_IN = FIX / "survey_good.csv"
FIELD_ISO = FIX / "field_iso_spherical.csv"
FIELD_ANI = FIX / "field_anisotropic.csv"
FIELD_CLU = FIX / "field_clustered.csv"

OUT_SPATIAL = PROJECT_ROOT / "data" / "processed" / "spatial_samples"
OUT_DECL = PROJECT_ROOT / "outputs" / "reports" / "declustering"
OUT_EXP = PROJECT_ROOT / "outputs" / "models" / "variograms" / "experimental"
OUT_FIT = PROJECT_ROOT / "outputs" / "models" / "variograms" / "fitted"
OUT_GEO = PROJECT_ROOT / "outputs" / "reports" / "geostatistics"

SOFTWARE_VERSIONS = {
    "python": sys.version.split()[0],
    "gstools": None, "numpy": None, "pandas": None, "scipy": None,
    "pyvista": None, "matplotlib": None,
}


def _versions() -> dict:
    import gstools
    SOFTWARE_VERSIONS["gstools"] = gstools.__version__
    SOFTWARE_VERSIONS["numpy"] = np.__version__
    SOFTWARE_VERSIONS["pandas"] = pd.__version__
    import scipy
    SOFTWARE_VERSIONS["scipy"] = scipy.__version__
    import matplotlib as mpl
    SOFTWARE_VERSIONS["matplotlib"] = mpl.__version__
    try:
        import pyvista
        SOFTWARE_VERSIONS["pyvista"] = pyvista.__version__
    except Exception:
        SOFTWARE_VERSIONS["pyvista"] = "unavailable"
    return SOFTWARE_VERSIONS


def _plot_pyvista_png(plotter, path: Path) -> None:
    import pyvista as pv
    pv.OFF_SCREEN = True
    path.parent.mkdir(parents=True, exist_ok=True)
    plotter.show(screenshot=str(path))
    plotter.close()


# ---------------------------------------------------------------- 空间定位
def step_spatial(run_id: str) -> dict:
    comp = pd.read_parquet(COMPOSITES_IN)
    collars, ce = read_collar_csv(COLLAR_IN)
    surveys, se = read_survey_csv(SURVEY_IN)
    res = locate_composites(comp, collars, surveys, run_id, analyte="Mo")
    paths = save_spatial_samples(res, OUT_SPATIAL)
    return {"paths": {k: str(v) for k, v in paths.items()},
            "n_located": len(res.frame), "n_excluded": len(res.excluded),
            "unit_errors": res.unit_errors,
            "collar_errors": len(ce), "survey_errors": len(se)}


# ---------------------------------------------------------------- 空间统计
def step_statistics(frame: pd.DataFrame, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    pts = frame[["x", "y", "z"]].to_numpy()
    stats = {
        "xyz": xyz_summary(pts),
        "nearest_neighbour": nn_statistics(pts),
        "pair_distance": pair_distance_stats(pts, max_distance=150.0),
        "search_distance_pair_counts": search_distance_pair_counts(
            pts, [10.0, 20.0, 50.0, 100.0, 200.0]),
    }
    stats["hole_spacing"] = hole_spacing(
        pts, frame["hole_id"].tolist()).to_dict(orient="records")
    stats["domain_density"] = domain_density(
        pts, frame["estimation_domain_id"].tolist())
    (out_dir / "spatial_statistics.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return stats


# ---------------------------------------------------------------- 去丛集
def step_declustering(frame: pd.DataFrame, run_id: str, out_dir: Path) -> dict:
    # 1) 合成钻孔空间样品（Mo）——正式输出
    pts = frame[["x", "y", "z"]].to_numpy()
    vals = frame["grade"].to_numpy()
    doms = frame["estimation_domain_id"].tolist()
    cell = (25.0, 25.0, 25.0)
    res = cell_declustering(pts, vals,
                            CellDeclusteringConfig(cell_size=cell),
                            domain_ids=doms)
    paths = save_declustering(res, out_dir, run_id)
    sens = sensitivity_analysis(pts, vals,
                                [(10, 10, 10), (25, 25, 25),
                                 (50, 50, 50), (100, 100, 100)],
                                domain_ids=doms)
    # 2) 聚类合成场演示（800 点，两个采样簇）——标注合成
    clu = pd.read_csv(FIELD_CLU)
    p2 = clu[["x", "y", "z"]].to_numpy()
    v2 = clu["value"].to_numpy()
    res2 = cell_declustering(p2, v2,
                             CellDeclusteringConfig(cell_size=(8, 8, 8)))
    sens2 = sensitivity_analysis(p2, v2,
                                 [(4, 4, 4), (8, 8, 8), (16, 16, 16),
                                  (32, 32, 32)])
    (out_dir / run_id / "declustering_sensitivity_synthetic_field.json") \
        .write_text(json.dumps(sens2, ensure_ascii=False, indent=2,
                               default=str), encoding="utf-8")
    return {"paths": {k: str(v) for k, v in paths.items()},
            "sensitivity": sens, "diagnostics": res.diagnostics,
            "synthetic_field": {"diagnostics": res2.diagnostics,
                                "sensitivity": sens2,
                                "frame": res2.frame}}


# ---------------------------------------------------------------- 变异函数
def step_variograms(frame: pd.DataFrame, run_id: str) -> dict:
    iso = pd.read_csv(FIELD_ISO)
    ani = pd.read_csv(FIELD_ANI)
    pts_iso = iso[["x", "y", "z"]].to_numpy()
    val_iso = iso["value"].to_numpy()
    pts_ani = ani[["x", "y", "z"]].to_numpy()
    val_ani = ani["value"].to_numpy()

    cfg = VariogramConfig(lag_distance=5.0, max_lag=60.0)
    frames = [compute_experimental_variogram(
        pts_iso, val_iso, cfg, domain_id="SYNTH-ISO", analyte="demo")]
    cress = VariogramConfig(lag_distance=5.0, max_lag=60.0,
                            estimator="cressie")
    frames.append(compute_experimental_variogram(
        pts_iso, val_iso, cress, domain_id="SYNTH-ISO", analyte="demo"))
    # 三方向（Matheron）：方位 0°(北)/90°(东)/竖直向下
    frames.append(compute_all_directions(
        pts_iso, val_iso, cfg,
        [(0.0, 0.0, "az000"), (90.0, 0.0, "az090"),
         (90.0, 90.0, "vertical")],
        domain_id="SYNTH-ISO", analyte="demo"))
    # 各向异性场：X（方位 90°）vs Y（方位 0°），带宽 10 限制短轴混入
    ani_cfg = VariogramConfig(lag_distance=5.0, max_lag=60.0, bandwidth=10.0)
    frames.append(compute_all_directions(
        pts_ani, val_ani, ani_cfg,
        [(90.0, 0.0, "ani_X_az090"), (0.0, 0.0, "ani_Y_az000")],
        domain_id="SYNTH-ANI", analyte="demo"))
    exp = pd.concat(frames, ignore_index=True)
    paths_exp = save_experimental(exp, OUT_EXP, run_id)

    # Downhole：合成钻孔空间样品（同孔同域配对）
    dh = downhole_variogram(frame, lag_distance=10.0, max_lag=120.0,
                            estimator="matheron")
    dh_agg = aggregate_downhole(dh, estimator="matheron")
    (OUT_EXP / run_id / "downhole_variogram.csv").parent.mkdir(
        parents=True, exist_ok=True)
    dh_agg.to_csv(OUT_EXP / run_id / "downhole_variogram.csv",
                  index=False, encoding="utf-8-sig")

    return {"paths": {k: str(v) for k, v in paths_exp.items()},
            "experimental": exp, "downhole": dh_agg}


# ---------------------------------------------------------------- 理论拟合
def step_fitting(exp: pd.DataFrame, run_id: str) -> dict:
    sub = exp[(exp["direction"] == "omnidirectional")
              & (exp["estimator"] == "matheron")
              & (exp["pair_count"] > 10)]
    lags = sub["lag_center"].to_numpy()
    gamma = sub["semivariance"].to_numpy()
    fits = fit_models(lags, gamma, max_lag=60.0)
    paths = save_fits(fits, OUT_FIT, run_id, tag="_synth_iso")
    summary = pd.DataFrame([{"model": f.model_name, "nugget": f.nugget,
                             "sill": f.sill, "range": f.range_,
                             "r2": f.r2, "residual_rms": f.residual_rms,
                             "manual": f.manual} for f in fits])
    (OUT_FIT / run_id / "fitted_parameters_synth_iso.csv").parent.mkdir(
        parents=True, exist_ok=True)
    summary.to_csv(OUT_FIT / run_id / "fitted_parameters_synth_iso.csv",
                   index=False, encoding="utf-8-sig")
    return {"paths": {k: str(v) for k, v in paths.items()},
            "summary": summary.to_dict(orient="records"),
            "fits": fits}


# ---------------------------------------------------------------- 可视化
def step_visualization(frame: pd.DataFrame, decl: dict, exp: pd.DataFrame,
                       fits: list, run_id: str, out_dir: Path) -> list[str]:
    out = out_dir / run_id
    out.mkdir(parents=True, exist_ok=True)
    produced: list[str] = []

    import pyvista as pv
    pv.OFF_SCREEN = True
    pts = frame[["x", "y", "z"]].to_numpy()

    # 1) 组合样三维空间分布
    pl = pv.Plotter(window_size=(1400, 900))
    cloud = pv.PolyData(pts)
    cloud["grade"] = frame["grade"].to_numpy()
    pl.add_mesh(cloud, scalars="grade", cmap="viridis",
                point_size=18, render_points_as_spheres=True)
    pl.add_axes()
    pl.show_grid()
    p1 = out / "spatial_samples_3d.png"
    pl.show(screenshot=str(p1)); pl.close()
    produced.append(str(p1))

    # 2) 各估值域空间分布
    doms = frame["estimation_domain_id"].unique()
    cmap = plt.get_cmap("tab10")
    pl = pv.Plotter(window_size=(1400, 900))
    for i, d in enumerate(sorted(doms)):
        sub = frame[frame["estimation_domain_id"] == d]
        p = pv.PolyData(sub[["x", "y", "z"]].to_numpy())
        pl.add_mesh(p, color=cmap(i % 10), point_size=18,
                    render_points_as_spheres=True, label=str(d))
    pl.add_legend()
    pl.add_axes()
    p2 = out / "spatial_samples_by_domain.png"
    pl.show(screenshot=str(p2)); pl.close()
    produced.append(str(p2))

    # 3) 去丛集权重空间分布（聚类合成场）
    cframe = decl["synthetic_field"]["frame"]
    pl = pv.Plotter(window_size=(1400, 900))
    p = pv.PolyData(cframe[["x", "y", "z"]].to_numpy())
    p["weight"] = cframe["declustering_weight"].to_numpy()
    pl.add_mesh(p, scalars="weight", cmap="plasma", point_size=14,
                render_points_as_spheres=True)
    pl.add_axes()
    p3 = out / "declustering_weights_3d.png"
    pl.show(screenshot=str(p3)); pl.close()
    produced.append(str(p3))

    # 4) 原始与加权品位分布
    fig, ax = plt.subplots(figsize=(9, 5))
    v = cframe["grade"].to_numpy()
    w = cframe["declustering_weight"].to_numpy()
    ax.hist(v, bins=40, density=True, alpha=0.6, label="原始分布（等权）",
            color="tab:blue")
    ax.hist(v, bins=40, density=True, alpha=0.6, weights=w,
            label="去丛集加权分布", color="tab:orange")
    ax.set_xlabel("品位（合成值）")
    ax.set_ylabel("频率密度")
    ax.set_title("合成聚类场：原始 vs 去丛集加权品位分布")
    ax.legend()
    fig.tight_layout()
    p4 = out / "grade_distribution_weighted.png"
    fig.savefig(p4, dpi=150); plt.close(fig)
    produced.append(str(p4))

    # 5) 全向实验变异函数（Matheron vs Cressie）
    iso = exp[(exp["direction"] == "omnidirectional")]
    fig, ax = plt.subplots(figsize=(9, 5))
    for est, c in (("matheron", "tab:blue"), ("cressie", "tab:orange")):
        s = iso[iso["estimator"] == est]
        ax.plot(s["lag_center"], s["semivariance"], marker="o", ls="--",
                color=c, label=f"{est}")
    ax.set_xlabel("滞后距 (m)")
    ax.set_ylabel("半方差 γ")
    ax.set_title("合成各向同性场：全向实验变异函数")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p5 = out / "experimental_omni.png"
    fig.savefig(p5, dpi=150); plt.close(fig)
    produced.append(str(p5))

    # 6) 三方向对比
    dirs = exp[exp["direction"].isin(["az000", "az090", "vertical"])]
    fig, ax = plt.subplots(figsize=(9, 5))
    for d, c in (("az000", "tab:blue"), ("az090", "tab:orange"),
                 ("vertical", "tab:green")):
        s = dirs[dirs["direction"] == d]
        ax.plot(s["lag_center"], s["semivariance"], marker="o", ls="--",
                color=c, label=d)
    ax.set_xlabel("滞后距 (m)")
    ax.set_ylabel("半方差 γ")
    ax.set_title("合成各向同性场：三方向实验变异函数对比")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p6 = out / "experimental_directional.png"
    fig.savefig(p6, dpi=150); plt.close(fig)
    produced.append(str(p6))

    # 7) 各向异性场方向对比
    ani = exp[exp["direction"].isin(["ani_X_az090", "ani_Y_az000"])]
    fig, ax = plt.subplots(figsize=(9, 5))
    for d, c in (("ani_X_az090", "tab:blue"), ("ani_Y_az000", "tab:orange")):
        s = ani[ani["direction"] == d]
        ax.plot(s["lag_center"], s["semivariance"], marker="o", ls="--",
                color=c, label=d)
    ax.set_xlabel("滞后距 (m)")
    ax.set_ylabel("半方差 γ")
    ax.set_title("合成各向异性场（X 变程 80 / Y 15）：方向对比")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p7 = out / "experimental_anisotropy.png"
    fig.savefig(p7, dpi=150); plt.close(fig)
    produced.append(str(p7))

    # 8) Downhole 变异函数
    dh = pd.read_csv(OUT_EXP / run_id / "downhole_variogram.csv")
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.plot(dh["lag_center"], dh["semivariance"], marker="s", color="tab:red")
    ax.set_xlabel("孔内测深滞后距 (m)")
    ax.set_ylabel("半方差 γ")
    ax.set_title("合成钻孔组合样：Downhole 变异函数（同孔同域配对）")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p8 = out / "downhole_variogram.png"
    fig.savefig(p8, dpi=150); plt.close(fig)
    produced.append(str(p8))

    # 9) 理论拟合
    fig, ax = plt.subplots(figsize=(9, 5))
    sub = exp[(exp["direction"] == "omnidirectional")
              & (exp["estimator"] == "matheron") & (exp["pair_count"] > 10)]
    ax.plot(sub["lag_center"], sub["semivariance"], "ko", label="实验点")
    styles = {"spherical": ("tab:blue", "-"), "exponential": ("tab:orange", "--"),
              "gaussian": ("tab:green", "-.")}
    for f in fits:
        c, ls = styles[f.model_name]
        ax.plot(f.fitted_curve["lag"], f.fitted_curve["gamma_fitted"],
                color=c, ls=ls,
                label=f"{f.model_name} (r²={f.r2:.3f}, a={f.range_:.1f})")
    ax.set_xlabel("滞后距 (m)")
    ax.set_ylabel("半方差 γ")
    ax.set_title("合成各向同性场：理论模型拟合（Matheron）")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    p9 = out / "fitted_models.png"
    fig.savefig(p9, dpi=150); plt.close(fig)
    produced.append(str(p9))

    # 10) 拟合参数对照表
    fig, ax = plt.subplots(figsize=(8, 2.6))
    ax.axis("off")
    rows = [[f.model_name, f"{f.nugget:.4f}", f"{f.sill:.4f}",
             f"{f.range_:.2f}", f"{f.r2:.4f}", f"{f.residual_rms:.4f}"]
            for f in fits]
    tab = ax.table(cellText=rows,
                   colLabels=["模型", "块金", "基台", "变程(m)", "R²", "RMS"],
                   loc="center", cellLoc="center")
    tab.auto_set_font_size(False)
    tab.set_fontsize(11)
    tab.scale(1, 2.2)
    fig.tight_layout()
    p10 = out / "fitted_parameters_table.png"
    fig.savefig(p10, dpi=150); plt.close(fig)
    produced.append(str(p10))
    return produced


def main() -> dict:
    run_id = new_run_id("F1")
    print(f"[Phase3F1] run_id = {run_id}")
    versions = _versions()
    inputs = [COMPOSITES_IN, COLLAR_IN, SURVEY_IN, FIELD_ISO, FIELD_ANI,
              FIELD_CLU]
    manifest = file_manifest(inputs)
    # 输入文件 SHA-256
    input_sha = {str(p): sha256_file(str(p)) for p in inputs}

    sp = step_spatial(run_id)
    frame = pd.read_parquet(sp["paths"]["parquet"])

    stats = step_statistics(frame, OUT_GEO / run_id)
    decl = step_declustering(frame, run_id, OUT_DECL)
    var = step_variograms(frame, run_id)
    fit = step_fitting(var["experimental"], run_id)
    figures = step_visualization(frame, decl, var["experimental"],
                                 fit["fits"], run_id, OUT_GEO)

    meta = {
        "phase": "3F-1",
        "run_id": run_id,
        "software_versions": versions,
        "input_files": manifest,
        "input_sha256": input_sha,
        "synthetic_data_notice": (
            "全部输入为人工合成演示数据（tests/fixtures 与 Phase 3E 合成钻孔），"
            "未使用真实矿区数据，结果不得作为矿床地质统计结论。"),
        "spatial": sp,
        "statistics": {"files": [str(OUT_GEO / run_id
                                     / "spatial_statistics.json")]},
        "declustering": {"paths": decl["paths"],
                         "sensitivity": decl["sensitivity"]},
        "variograms": {"paths": var["paths"],
                       "downhole_csv": str(OUT_EXP / run_id
                                           / "downhole_variogram.csv")},
        "fitting": fit["paths"],
        "figures": figures,
    }
    meta_path = OUT_GEO / run_id / "run_meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2,
                                    default=str), encoding="utf-8")
    print(f"[Phase3F1] spatial samples = {sp['n_located']}")
    print(f"[Phase3F1] figures = {len(figures)}")
    print(f"[Phase3F1] meta = {meta_path}")
    return meta


if __name__ == "__main__":
    main()
