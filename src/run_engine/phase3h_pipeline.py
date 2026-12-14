"""GeoLab — Phase 3H 演示管线：资源评价（吨位 / 品位 / 金属量 / 边界品位 /
资源分类证据）。

数据来源（全部为人工合成数据，非真实矿床）：
- Phase 3G-2 块体克里金输出（blocks / block_domain_fractions /
  block_estimates / block_domain_estimates Parquet，run G2-…-5a69f8）；
- 合成密度样品（5×5 孔 × 23 层，界面 z=-100-0.3x 两域，干体积密度
  2.65 / 2.85 g/cm³ + 噪声；非真实测定值）。

纪律：
- 吨位/金属量只计 active leaf 块体（禁止父块与子块重复计量）；
- 混合域块体按域体积占比分域计算，各域结果单独保留；
- 密度缺失域 → NULL（不自动假设）；经审核域平均密度显式标记；
- 品位百分数 → Metal=Tonnes×Grade/100；g/t → /1,000,000；
- cutoff 为测试参数，不构成经济边界结论；
- 资源分类只记录证据（状态 PENDING_QP_REVIEW），不自动分类；
- 本阶段不计算储量；每次运行独立 run_id，禁止覆盖历史成果。
"""

from __future__ import annotations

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

from resource_engine import (
    ClassificationEvidence, ResourceEvaluationMetadata, SCOPE_BLOCK,
    SCOPE_DOMAIN, aggregate_domain_summaries, assign_domain_densities,
    compute_domain_metals, compute_domain_resources, cutoff_analysis,
    cutoff_results_to_frame, density_frame_stats, density_map,
    flag_density_outliers, records_to_frame, resources_to_frame,
    metals_to_frame, save_evidence, stats_to_frame, summaries_to_frame,
    total_summary,
)
from resource_engine.schemas import (DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
                                     DENSITY_METHOD_DOMAIN_MEAN_SAMPLES,
                                     DensityConfig)
from block_model_engine.visualization import render_scalar_scene
from data_engine.provenance import file_manifest, new_run_id
from spatial_statistics_engine.stats import domain_density, hole_spacing

CONFIG_PATH = (PROJECT_ROOT / "config" / "algorithm_profiles"
               / "resource_evaluation.yaml")
OUT_DATA = PROJECT_ROOT / "data" / "processed" / "resource_evaluation"
OUT_DENSITY = PROJECT_ROOT / "data" / "processed" / "density"
OUT_REPORT = PROJECT_ROOT / "outputs" / "reports" / "resource_evaluation"

ANALYTES = ["Mo", "Cu", "Re", "Au", "Ag"]
RNG_SEED = 20261214


def load_config() -> dict:
    """算法配置（与 config/algorithm_profiles/resource_evaluation.yaml 一致；
    本仓库不引入 PyYAML，YAML 为参数规范文档）。"""
    return {
        "default": {
            "input_run_id": "G2-20261214-170320-5a69f8",
            "block_model_id": "G2-DEMO-M1",
        },
        "density": {
            "method": DENSITY_METHOD_AUDITED_DOMAIN_MEAN,
            "density_basis": "DRY_BULK_DENSITY",
            "density_unit": "t/m3",
            "physical_bounds": [1.0, 4.5],
            "outlier_k": 3.0,
            "audited_domain_densities": {"1": 2.65, "2": 2.85},
            "reviewer": "SYNTH-QP-DEMO",
            "audited_note": "合成演示参数：按域平均密度，非真实矿区测定值",
        },
        "grade_units": {"Mo": "percent", "Cu": "percent", "Re": "g/t",
                        "Au": "g/t", "Ag": "g/t"},
        "cutoffs": {
            "percent_elements": [0.03, 0.05, 0.08, 0.10, 0.15, 0.20],
            "gt_elements": [0.5, 1.0, 2.0, 3.0, 5.0],
            "scope": "BLOCK",
        },
        "classification": {"status": "PENDING_QP_REVIEW",
                           "cv_scheme": "leave_one_hole_out",
                           "cv_analyte": "Mo"},
        "runtime": {"volume_tol": 1.0e-6},
    }


def _versions() -> dict:
    import numpy as np
    return {"python": sys.version.split()[0], "numpy": np.__version__,
            "pandas": pd.__version__}


def build_density_samples(run_id: str, rng: np.random.Generator
                          ) -> pd.DataFrame:
    """合成密度样品：与 3G-2 合成钻孔同位置（界面 z=-100-0.3x 分域）。"""
    xs = [100.0, 300.0, 500.0, 700.0, 900.0]
    zs = np.arange(-480.0, -39.0, 20.0)
    rows = []
    for hx, x in enumerate(xs):
        for hy, y in enumerate(xs):
            for z in zs:
                dom = "1" if z >= -100.0 - 0.3 * x else "2"
                mu = 2.65 if dom == "1" else 2.85
                rows.append({
                    "hole_id": f"H{hx * 5 + hy:02d}",
                    "sample_id": f"D{hx * 5 + hy:02d}-{int(z)}",
                    "from_depth": float(-z - 10.0),
                    "to_depth": float(-z + 10.0),
                    "x": x, "y": y, "z": float(z),
                    "density": float(mu + rng.normal(0.0, 0.04)),
                    "density_unit": "g/cm3",
                    "density_basis": "DRY_BULK_DENSITY",
                    "measurement_method": "synthetic-archimedes",
                    "estimation_domain_id": dom,
                    "run_id": run_id,
                })
    return pd.DataFrame(rows)


def build_block_frames(input_dir: Path):
    """读 3G-2 输出并组装块级/域级帧。"""
    blocks = pd.read_parquet(input_dir / "blocks.parquet")
    fracs = pd.read_parquet(input_dir / "block_domain_fractions.parquet")
    best = pd.read_parquet(input_dir / "block_estimates.parquet")
    dest = pd.read_parquet(input_dir / "block_domain_estimates.parquet")
    return blocks, fracs, best, dest


def blocks_to_records(blocks: pd.DataFrame):
    """Parquet 块表 → BlockRecord 列表（供 PyVista 渲染，只读坐标）。"""
    from dataclasses import fields
    from block_model_engine.schemas import BlockRecord
    names = {f.name for f in fields(BlockRecord)}
    keep = [c for c in blocks.columns if c in names]
    recs = []
    for _, row in blocks[keep].iterrows():
        d = {k: (None if (isinstance(v, float) and np.isnan(v)) else v)
             for k, v in row.items()}
        recs.append(BlockRecord(**d))
    return recs


def plot_cutoff_curves(results_by_analyte: dict[str, pd.DataFrame],
                       rep_dir: Path) -> dict[str, Path]:
    """每元素一张图：吨位 / 平均品位 / 金属量 vs cutoff（3 行子图）。"""
    out = {}
    for a, df in results_by_analyte.items():
        df = df[df["scope"] == SCOPE_BLOCK].sort_values("cutoff")
        if df.empty:
            continue
        fig, axes = plt.subplots(3, 1, figsize=(7, 9), sharex=True)
        c = df["cutoff"].to_numpy()
        axes[0].plot(c, df["ore_tonnage"], "o-", color="#1f6f8b")
        axes[0].set_ylabel("ore tonnage (t)")
        axes[0].grid(alpha=0.3)
        axes[1].plot(c, df["average_grade"], "s-", color="#b85c38")
        axes[1].set_ylabel("avg grade (tonnage-weighted)")
        axes[1].grid(alpha=0.3)
        axes[2].plot(c, df["metal_tonnes"], "^-", color="#5a8f4c")
        axes[2].set_ylabel("metal (t)")
        axes[2].set_xlabel(f"cut-off ({df['grade_unit'].iloc[0]})")
        axes[2].grid(alpha=0.3)
        fig.suptitle(f"{a}: cut-off curves (synthetic test parameters, "
                     "not economic cut-off)")
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        p = rep_dir / f"cutoff_curves_{a}.png"
        fig.savefig(p, dpi=130)
        plt.close(fig)
        out[a] = p
    return out


def build_evidence(cfg: dict, blocks: pd.DataFrame, fracs: pd.DataFrame,
                   best: pd.DataFrame, dest: pd.DataFrame,
                   density_stats: pd.DataFrame, density_flagged,
                   points: np.ndarray, hole_ids: list, dom_ids: list,
                   run_id: str) -> ClassificationEvidence:
    """组装资源分类证据（只记录，不自动分类）。"""
    spacing = hole_spacing(points, hole_ids)
    spacing_summary = {
        "n_holes": int(spacing["hole_id"].nunique()),
        "nearest_distance_mean": float(spacing["nearest_distance"].mean()),
        "nearest_distance_median": float(spacing["nearest_distance"].median()),
        "nearest_distance_min": float(spacing["nearest_distance"].min()),
        "nearest_distance_max": float(spacing["nearest_distance"].max()),
    }
    sample_density = {d["estimation_domain_id"]: d
                      for d in domain_density(points, dom_ids)}
    dom_vol = {}
    n_mixed = 0
    mixed_vol = 0.0
    total_vol = float(blocks["block_volume"].sum())
    for bid, sub in fracs.groupby("block_id"):
        bvol = float(blocks.loc[blocks["block_id"] == bid,
                               "block_volume"].iloc[0])
        frac = float(sub["volume_fraction"].sum())
        if sub["domain_id"].nunique() > 1:
            n_mixed += 1
            mixed_vol += bvol
        for _, f in sub.iterrows():
            d = str(f["domain_id"])
            if d not in ("UNASSIGNED", "DOMAIN_CONFLICT"):
                dom_vol[d] = dom_vol.get(d, 0.0) + float(
                    f["volume_fraction"] * bvol)
    domain_continuity = {
        "domain_volume_fraction": {d: v / total_vol for d, v in dom_vol.items()},
        "n_mixed_blocks": n_mixed,
        "mixed_volume_fraction": mixed_vol / total_vol,
    }
    ok = best[best["estimation_status"] == "OK"]
    kriging_variance = {}
    search_neighborhood = {"mean_neighbor_count": float(
        ok["neighbor_count"].mean()),
        "median_neighbor_count": float(ok["neighbor_count"].median()),
        "mean_distinct_hole_count": float(ok["distinct_hole_count"].mean())}
    for dom, sub in dest[dest["estimation_status"] == "OK"].groupby(
            "estimation_domain_id"):
        v = sub["kriging_variance"].dropna()
        kriging_variance[str(dom)] = {
            "n": int(v.size), "mean": float(v.mean()),
            "median": float(v.median()), "p90": float(v.quantile(0.9)),
            "max": float(v.max())}
    dens_quality = {}
    for _, r in density_stats.iterrows():
        dom = str(r["domain_id"])
        flag = (density_flagged[1].get(dom, {})
                if density_flagged is not None else {})
        dens_quality[dom] = {
            "n_samples": int(r["n"]), "mean": float(r["mean"]),
            "std": float(r["std"]),
            "n_outliers": int(flag.get("n_statistical_outliers", 0)
                              + flag.get("n_physical_outliers", 0))}
    # 留孔交叉验证（fixed-variogram，Mo，分域，复用 3F-2 引擎；
    # 变异函数与 3G-2 演示一致：Spherical nugget 0.015/sill 0.165/
    # 变程 [280,160,80]，az=0 主轴 +Y）
    import gstools as gs
    from kriging_engine.batch import KrigingEngine
    from kriging_engine.schemas import KrigingInput, KrigingModelConfig
    from neighborhood_engine.direction_convention import (
        azplunge_to_gstools_angles)
    from neighborhood_engine.schemas import NeighborhoodConfig
    from validation.cross_validation import leave_one_hole_out
    model = gs.Spherical(dim=3, var=0.165 - 0.015, nugget=0.015,
                         len_scale=[280.0, 160.0, 80.0],
                         angles=azplunge_to_gstools_angles(0.0, 0.0))
    ncfg = NeighborhoodConfig(major_range=280.0, semi_major_range=280.0,
                              minor_range=80.0, major_azimuth_deg=0.0,
                              major_plunge_deg=0.0, min_points=4,
                              max_points=16, max_samples_per_hole=6,
                              min_sectors=4, max_per_sector=6)
    cv_analyte = cfg["classification"]["cv_analyte"]
    cv = {}
    for dom in sorted(set(dom_ids)):
        mask = np.array([d == dom for d in dom_ids])
        ki = KrigingInput(
            composite_ids=[f"S{i}" for i in np.flatnonzero(mask)],
            points=points[mask], grades=mo_grades[mask],
            hole_ids=[hole_ids[i] for i in np.flatnonzero(mask)],
            domain_ids=[dom] * int(mask.sum()), analyte=cv_analyte,
            unit="synthetic", run_id=run_id)
        engine = KrigingEngine(model, f"G2-SPH-SYNTH-D{dom}", ki, ncfg,
                               KrigingModelConfig())
        res = leave_one_hole_out(engine, dom)
        folds = [f for f in res.fold_records if f.get("n")]
        fin = [f for f in folds if np.isfinite(f.get("rmse", np.nan))]
        cv[str(dom)] = {
            "scheme": res.scheme, "n_folds": len(folds),
            "n_failed_predictions": int(sum(f.get("n_failed", 0)
                                           for f in res.fold_records)),
            "rmse_mean": (float(np.mean([f["rmse"] for f in fin]))
                          if fin else None),
            "mae_mean": (float(np.mean([f["mae"] for f in fin]))
                         if fin else None),
            "me_mean": (float(np.mean([f["me"] for f in fin]))
                        if fin else None),
            "notes": res.notes}
    return ClassificationEvidence(
        run_id=run_id, block_model_id=cfg["default"]["block_model_id"],
        drillhole_spacing=spacing_summary, sample_density=sample_density,
        domain_continuity=domain_continuity,
        variogram_and_estimation_params={
            "model_type": "spherical", "nugget": 0.015, "sill": 0.165,
            "ranges": [280.0, 160.0, 80.0],
            "major_azimuth_deg": 0.0, "major_plunge_deg": 0.0,
            "discretization_resolution": 4,
            "neighborhood": ncfg.to_dict(),
            "variogram_model_id": "G2-SPH-SYNTH-D{1,2}",
            "source": "Phase 3F-1 拟合纪律 + 3G-2 演示参数（合成）"},
        kriging_variance=kriging_variance,
        search_neighborhood=search_neighborhood, leave_hole_cv=cv,
        geological_confidence=("合成演示模型：倾斜界面 z=-100-0.3x，"
                               "由 15 个面点 + 1 组产状约束（Phase 3C 方法），"
                               "非真实地质解释"),
        density_data_quality=dens_quality,
        notes=["全部为合成数据，非真实矿床；证据仅作工作流演示。",
               "分类状态：PENDING_QP_REVIEW——禁止自动分类，"
               "不构成任何资源量结论。"])


mo_grades: np.ndarray = np.array([])  # 在 main 中填充（供 evidence CV 使用）


def main() -> dict:
    global mo_grades
    t_start = time.perf_counter()
    cfg = load_config()
    run_id = new_run_id("H")
    out_dir = OUT_DATA / run_id
    dens_dir = OUT_DENSITY / run_id
    rep_dir = OUT_REPORT / run_id
    for d in (out_dir, dens_dir, rep_dir):
        d.mkdir(parents=True, exist_ok=True)
    input_dir = (PROJECT_ROOT / "data" / "processed" / "block_models"
                 / cfg["default"]["input_run_id"])

    # 1. 读 3G-2 输出
    blocks, fracs, best, dest = build_block_frames(input_dir)

    # 2. 合成密度样品 + 统计 + 赋值
    rng = np.random.default_rng(RNG_SEED)
    dens = build_density_samples(run_id, rng)
    dens.to_parquet(dens_dir / "density_samples.parquet", index=False)
    dcfg = DensityConfig(**cfg["density"])
    stats = density_frame_stats(dens, "estimation_domain_id")
    dens_flagged, flag_summary = flag_density_outliers(
        dens, "estimation_domain_id", dcfg)
    # 把异常标记同步回统计记录（避免统计表内默认 0 与标记结果不一致）
    for s in stats:
        fl = flag_summary.get(s.domain_id, {})
        if hasattr(s, "n_statistical_outliers"):
            s.n_statistical_outliers = int(fl.get("n_statistical_outliers", 0))
            s.n_physical_outliers = int(fl.get("n_physical_outliers", 0))
    records = assign_domain_densities(stats, dcfg, run_id=run_id)
    dmap = density_map(records)
    stats_to_frame(stats).to_parquet(out_dir / "density_domain_stats.parquet",
                                     index=False)
    records_to_frame(records).to_parquet(
        out_dir / "density_assignment.parquet", index=False)

    # 3. 吨位（块×域）
    res_records, audit = compute_domain_resources(
        blocks, fracs, dmap, dcfg.density_basis, dcfg.method, run_id,
        volume_tol=cfg["runtime"]["volume_tol"])
    resources_to_frame(res_records).to_parquet(
        out_dir / "block_domain_resource.parquet", index=False)

    # 4. 金属量（块×域×元素，品位取域级估值）
    metal_records = compute_domain_metals(res_records, dest,
                                          cfg["grade_units"], run_id)
    metals_to_frame(metal_records).to_parquet(
        out_dir / "block_domain_metal.parquet", index=False)

    # 5. 域汇总 + 全域汇总
    summaries = aggregate_domain_summaries(res_records, metal_records, run_id)
    summaries_to_frame(summaries).to_parquet(
        out_dir / "domain_resource_summary.parquet", index=False)
    totals = total_summary(summaries)

    # 6. 边界品位分析（BLOCK 口径各元素 + DOMAIN 口径 Mo 分域）
    block_tonnage = {}
    for r in res_records:
        if r.domain_id in ("UNASSIGNED", "DOMAIN_CONFLICT"):
            continue
        if r.tonnage is not None:
            block_tonnage[r.block_id] = block_tonnage.get(r.block_id, 0.0) \
                + r.tonnage
    cutoff_rows = []
    results_by_analyte: dict[str, pd.DataFrame] = {}
    for a in ANALYTES:
        est = best[(best["analyte"] == a)
                   & (best["estimation_status"] == "OK")]
        brec = pd.DataFrame({"block_id": list(block_tonnage.keys())})
        brec["tonnage"] = [block_tonnage_ok(b, block_tonnage)
                           for b in brec["block_id"]]
        gmap = dict(zip(est["block_id"], est["estimated_grade"]))
        brec["grade"] = brec["block_id"].map(gmap)
        brec = brec.dropna(subset=["grade"])
        cut = (cfg["cutoffs"]["percent_elements"]
               if cfg["grade_units"][a] == "percent"
               else cfg["cutoffs"]["gt_elements"])
        res = cutoff_analysis(brec, resources_to_frame(res_records),
                              metals_to_frame(metal_records), a,
                              cfg["grade_units"][a], cut, scope=SCOPE_BLOCK,
                              run_id=run_id)
        cutoff_rows.extend(res)
        results_by_analyte[a] = cutoff_results_to_frame(res)
    # Mo 分域 DOMAIN 口径
    mo_res = cutoff_analysis(
        pd.DataFrame(), resources_to_frame(res_records),
        metals_to_frame(metal_records), "Mo", "percent",
        cfg["cutoffs"]["percent_elements"], scope=SCOPE_DOMAIN,
        run_id=run_id)
    mo_res_d1 = cutoff_analysis(
        pd.DataFrame(), resources_to_frame(res_records),
        metals_to_frame(metal_records), "Mo", "percent",
        cfg["cutoffs"]["percent_elements"], scope=SCOPE_DOMAIN,
        domain_filter="1", run_id=run_id)
    mo_res_d2 = cutoff_analysis(
        pd.DataFrame(), resources_to_frame(res_records),
        metals_to_frame(metal_records), "Mo", "percent",
        cfg["cutoffs"]["percent_elements"], scope=SCOPE_DOMAIN,
        domain_filter="2", run_id=run_id)
    cutoff_rows.extend(mo_res + mo_res_d1 + mo_res_d2)
    pd.DataFrame([r.__dict__ for r in cutoff_rows]).to_parquet(
        out_dir / "cutoff_results.parquet", index=False)

    # 7. 曲线
    curve_pngs = plot_cutoff_curves(results_by_analyte, rep_dir)

    # 8. 资源分类证据（留孔 CV 用 Mo 品位）
    xs = [100.0, 300.0, 500.0, 700.0, 900.0]
    zs = np.arange(-480.0, -39.0, 20.0)
    pts, holes, doms, gs = [], [], [], []
    for hx, x in enumerate(xs):
        for hy, y in enumerate(xs):
            for z in zs:
                pts.append([x, y, z])
                holes.append(f"H{hx * 5 + hy:02d}")
                doms.append("1" if z >= -100.0 - 0.3 * x else "2")
                m1 = 0.60 if doms[-1] == "1" else 1.00
                gs.append(m1 + 0.20 * np.sin(2 * np.pi * x / 800.0)
                          + 0.10 * np.sin(2 * np.pi * y / 1600.0)
                          + 0.08 * np.sin(2 * np.pi * z / 400.0))
    pts_arr = np.asarray(pts, dtype=float)
    mo_grades = np.asarray(gs, dtype=float)
    evidence = build_evidence(cfg, blocks, fracs, best, dest,
                              stats_to_frame(stats),
                              (dens_flagged, flag_summary),
                              pts_arr, holes, doms, run_id)
    save_evidence(evidence, out_dir / "classification_evidence.json")
    # 不执行人工确认：本演示保持 PENDING_QP_REVIEW（不自动分类）

    # 9. PyVista 渲染（块品位/密度/吨位/金属量，只读块体坐标）
    b_recs = blocks_to_records(blocks)
    figs: dict[str, Path] = {}
    # 密度（块级：按主域密度着色，无密度域灰显）
    dom_of = dict(zip(blocks["block_id"], blocks["dominant_domain_id"]))
    dens_vals = np.array([dmap.get(str(dom_of[b]), np.nan) for b in
                          blocks["block_id"]], dtype=float)
    figs["block_density.png"] = render_scalar_scene(
        b_recs, dens_vals, rep_dir / "block_density.png", cmap="YlOrBr",
        title="Block density (t/m3, audited domain mean)",
        clim=(2.5, 3.0))
    # 吨位
    ton_vals = np.array([block_tonnage.get(str(b), np.nan)
                         for b in blocks["block_id"]], dtype=float)
    figs["block_tonnage.png"] = render_scalar_scene(
        b_recs, ton_vals, rep_dir / "block_tonnage.png", cmap="viridis",
        title="Block tonnage (t)")
    # Mo 品位与金属量
    mo_best = best[(best["analyte"] == "Mo")
                   & (best["estimation_status"] == "OK")]
    gmap = dict(zip(mo_best["block_id"], mo_best["estimated_grade"]))
    mo_vals = np.array([gmap.get(str(b), np.nan) for b in
                        blocks["block_id"]], dtype=float)
    figs["block_grade_Mo.png"] = render_scalar_scene(
        b_recs, mo_vals, rep_dir / "block_grade_Mo.png", cmap="viridis",
        title="Mo block grade (synthetic units)")
    mdf = metals_to_frame(metal_records)
    mdf_mo = mdf[mdf["analyte"] == "Mo"]
    metal_by_block = mdf_mo.groupby("block_id")["metal_tonnes"].sum()
    metal_vals = np.array([metal_by_block.get(str(b), np.nan)
                           for b in blocks["block_id"]], dtype=float)
    figs["block_metal_Mo.png"] = render_scalar_scene(
        b_recs, metal_vals, rep_dir / "block_metal_Mo.png", cmap="magma",
        title="Mo metal per block (t)")

    # 10. 元数据与文件清单
    meta = ResourceEvaluationMetadata(
        run_id=run_id, block_model_id=cfg["default"]["block_model_id"],
        input_run_id=cfg["default"]["input_run_id"],
        density_config={**cfg["density"], "method_detail": dcfg.method},
        grade_units=cfg["grade_units"], cutoffs=cfg["cutoffs"],
        totals=totals, elapsed_sec=round(time.perf_counter() - t_start, 2),
        notes=[
            "全部为合成数据（3G-2 合成估值 + 合成密度样品），非真实矿床；"
            "吨位/品位/金属量数值无实际意义。",
            "吨位/金属量只计 active leaf 块体；混合域按体积占比分域计算，"
            "各域结果单独保留。",
            "密度：经审核域平均密度（audited 参数，合成演示），"
            "无真实密度数据的域保持 NULL。",
            "cutoff 为测试参数，不构成经济边界结论。",
            "资源分类证据已记录，状态 PENDING_QP_REVIEW；不自动分类。",
            "本阶段不计算储量、不生成经济可采结论。",
        ],
        extra={
            "rng_seed": RNG_SEED,
            "volume_conservation_audit": audit,
            "density_outlier_flags": flag_summary,
            "domain_summary": [s.__dict__ for s in summaries],
            "classification_status": cfg["classification"]["status"],
            "classification_evidence_file":
                str(out_dir / "classification_evidence.json"),
            "cutoff_mo_block_scope": results_by_analyte["Mo"].to_dict(
                "records"),
            "figures": {k: str(v) for k, v in
                        {**figs, **{f"curve_{a}": str(p)
                                    for a, p in curve_pngs.items()}}.items()},
        })
    (rep_dir / "resource_evaluation_metadata.json").write_text(
        json.dumps(meta.__dict__, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    out_files = sorted([p for d in (out_dir, dens_dir, rep_dir)
                        for p in d.rglob("*") if p.is_file()])
    manifest = file_manifest(out_files)
    (rep_dir / "file_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")

    summary = {
        "run_id": run_id,
        "n_active_leaves": audit["n_active_leaves"],
        "volume_conserved": audit["conserved"],
        "total_tonnage_t": totals["total_tonnage_t"],
        "total_volume_m3": totals["total_volume_m3"],
        "average_grade": totals["average_grade"],
        "metal_tonnes": totals["metal_tonnes"],
        "classification_status": cfg["classification"]["status"],
        "elapsed_sec": meta.elapsed_sec,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return {"run_id": run_id, "meta": meta, "summary": summary}


def block_tonnage_ok(bid: str, block_tonnage: dict) -> float:
    return block_tonnage.get(bid, np.nan)


if __name__ == "__main__":
    main()
