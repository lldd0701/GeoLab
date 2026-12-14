"""GeoLab — Phase 3G-2 演示管线：离散化块体普通克里金。

数据来源（全部为人工合成数据，非真实矿床）：
- GemPy 合成地质模型（Phase 3C 倾斜界面 z=-100-0.3x，两个地质单元，
  1000×1000×500 m，类 1/2）→ 块体域占比（复用 3G-1 编码链）；
- 合成样品：5×5 钻孔 × 23 层 = 575 组合样（确定性规则布孔），
  品位取自 SyntheticGradeField（解析可积，块平均品位有精确解析解）；
- 合成块模型：50 m 父块 20×20×10=4000，混合父块 2×2×2 边界一级细分，
  active leaf 共 6800（3600 未细分父块 + 3200 子块）。

纪律：
- 只对 active leaf 块体估值（is_active & is_leaf），禁止父块与子块重复估值；
- 离散化块体 OK：计算样品点-块平均半变差 γ̄(p,V) 与块内平均半变差 γ̄(V,V)，
  Nugget 按 γ(0)=0 约定正确收敛，禁止把点位克里金平均冒充块体克里金；
- 多元素 Mo/Cu/Re/Au/Ag；混合域块体按各域有效体积分数合成、保留各域独立结果；
- 未估值属性保持 NULL（不预填 0）；邻域不足/奇异/失败记录状态；
- 每次运行独立 run_id（G2 前缀），禁止覆盖历史成果；
- 本阶段不开发正式资源量分类，不计算吨位/金属量。
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "src" / "run_engine"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

from block_model_engine import (
    BlockDomainFraction,
    BlockGridEngine,
    BlockKrigingEngine,
    BlockKrigingMetadata,
    BlockModelConfig,
    BlockModelMetadata,
    DomainBlockKrigingConfig,
    DomainCodingEngine,
    ElementFieldSpec,
    FractionConfig,
    SyntheticGradeField,
    SubBlockingEngine,
    VolumeFractionEngine,
    active_leaf_blocks,
    block_size_comparison,
    blocks_to_vtu,
    build_rotation_matrix,
    classify_by_regular_grid,
    convergence_summary,
    leaf_volume_audit,
    mark_leaf_activity,
    regression_metrics,
    save_block_kriging,
    save_parquet,
    validate_subblocks,
    variance_metrics,
)
from block_model_engine.visualization import render_scalar_scene
from data_engine.provenance import file_manifest, new_run_id
from neighborhood_engine.direction_convention import azplunge_to_gstools_angles
from neighborhood_engine.schemas import NeighborhoodConfig

try:
    from phase3g1_pipeline import build_synth_gempy_grid
except ImportError:  # pragma: no cover
    from run_engine.phase3g1_pipeline import build_synth_gempy_grid

CONFIG_PATH = (PROJECT_ROOT / "config" / "algorithm_profiles"
               / "block_kriging.yaml")
OUT_BLOCKS = PROJECT_ROOT / "data" / "processed" / "block_models"
OUT_REPORT = PROJECT_ROOT / "outputs" / "reports" / "block_model"

ANALYTES = ["Mo", "Cu", "Re", "Au", "Ag"]
RNG_SEED = 20261214

# 合成品位场参数（synthetic units，无实际吨位意义）
ELEMENT_SPECS = {
    "Mo": dict(m1=0.60, m2=1.00, ax=0.20, lx=800.0, ay=0.10, ly=1600.0,
               az=0.08, lz=400.0),
    "Cu": dict(m1=0.80, m2=1.40, ax=0.15, lx=600.0, ay=0.20, ly=1200.0,
               az=0.10, lz=300.0),
    "Re": dict(m1=1.20, m2=2.00, ax=0.30, lx=1000.0, ay=0.12, ly=2000.0,
               az=0.15, lz=500.0),
    "Au": dict(m1=0.50, m2=1.80, ax=0.25, lx=500.0, ay=0.18, ly=1000.0,
               az=0.12, lz=250.0),
    "Ag": dict(m1=20.0, m2=45.0, ax=6.0, lx=700.0, ay=8.0, ly=1400.0,
               az=4.0, lz=350.0),
}

EST_STATUS_CODES = {
    "OK": 0, "PARTIAL_DOMAINS": 1, "NO_VALID_DOMAIN": 2,
    "UNASSIGNED_BLOCK": 3, "INSUFFICIENT_NEIGHBORS": 4, "SINGULAR": 5,
    "FAILED": 6,
}


def load_config() -> dict:
    """算法配置（与 config/algorithm_profiles/block_kriging.yaml 一致）。

    本仓库不引入 PyYAML（零新增第三方依赖），YAML 文件作为参数规范文档；
    管线使用与之一致的显式字典。真实项目参数必须单独配置并记录来源。
    """
    return {
        "default": {
            "model_type": "spherical",
            "nugget": 0.015,
            "sill": 0.165,
            "major_range": 280.0,
            "semi_major_range": 160.0,
            "minor_range": 80.0,
            "major_azimuth_deg": 0.0,
            "major_plunge_deg": 0.0,
            "rotation_convention": "azplunge_clockwise_from_north",
            "variogram_model_id_prefix": "G2-SPH-SYNTH",
            "cond_err": 0.0,
            "pseudo_inv_tol": 1.0e-10,
            "cond_number_warn": 1.0e12,
            "variance_neg_tol": 1.0e-9,
        },
        "neighborhood": {
            "major_range": 280.0, "semi_major_range": 280.0,
            "minor_range": 80.0, "major_azimuth_deg": 0.0,
            "major_plunge_deg": 0.0, "min_points": 4, "max_points": 16,
            "max_samples_per_hole": 6, "min_sectors": 4,
            "max_per_sector": 6, "search_radius_factor": 1.0,
        },
        "discretization": {
            "default_resolution": 4,
            "convergence_resolutions": [2, 4, 8, 16],
            "convergence_n_blocks": 60,
            "cache": True,
        },
        "composition": {"frac_tol": 1.0e-6,
                        "composite_domain_id": "COMPOSITE"},
        "runtime": {"chunk_size": 50, "progress_every": 1000,
                    "max_blocks_warn": 20000},
    }


def _versions() -> dict:
    import gempy
    import gstools
    return {"python": sys.version.split()[0], "gempy": gempy.__version__,
            "gstools": gstools.__version__, "numpy": np.__version__,
            "pandas": pd.__version__}


def build_blocks(run_id: str):
    """合成块模型：50 m 父块 + 混合父块边界一级细分 + 域占比 + leaf 标记。"""
    cfg = BlockModelConfig(
        model_name="G2-DEMO",
        coordinate_crs="EPSG:32650",
        elevation_datum="synthetic-local-datum",
        unit="m",
        origin_x=0.0, origin_y=0.0, origin_z=-500.0,
        extent_x=1000.0, extent_y=1000.0, extent_z=500.0,
        # 轴对齐：az=90（az=0 主轴指北 +Y）；世界坐标 = 局部坐标
        rotation_azimuth=90.0,
        rotation_dip=0.0, rotation_roll=0.0,
        parent_block_size_x=50.0, parent_block_size_y=50.0,
        parent_block_size_z=50.0,
        subblocking_mode="boundary_one_level",
        min_subblock_size=5.0, max_subdivision_level=2,
        max_blocks=200_000, fraction_resolution=4)
    cfg.validate()
    parents = BlockGridEngine(cfg).generate_blocks("G2-DEMO-M1", run_id, "v1")

    # 域编码 + 体积占比（确定性 4×4×4 采样）
    grid, gempy_rep = build_synth_gempy_grid()
    fe = VolumeFractionEngine(
        lambda pts: (np.array([str(int(c)) for c in
                               classify_by_regular_grid(grid, pts)],
                              dtype=object),
                     np.zeros(len(pts), dtype=int)),
        config=FractionConfig(default_resolution=4))
    frac_res = fe.compute_blocks(parents, resolution=4, run_id=run_id)
    for b in parents:
        r = frac_res[b.block_id]
        b.dominant_domain_id = r.dominant_domain_id
        b.domain_status = r.domain_status

    subber = SubBlockingEngine(cfg)
    subs, refined_ids = subber.boundary_one_level(
        parents, {bid: r.fractions for bid, r in frac_res.items()}, run_id)
    sub_res = fe.compute_blocks(subs, resolution=4, run_id=run_id)
    for s in subs:
        r = sub_res[s.block_id]
        s.dominant_domain_id = r.dominant_domain_id
        s.domain_status = r.domain_status

    mark_leaf_activity(parents, subs)
    val_rep = validate_subblocks(parents, subs)
    vol_audit = leaf_volume_audit(parents, subs)
    leaves = active_leaf_blocks(parents + subs)
    fracs_by_block = {}
    for r in list(frac_res.values()) + list(sub_res.values()):
        fracs_by_block[r.block_id] = dict(r.fractions)
    return (parents, subs, leaves, refined_ids, fracs_by_block, val_rep,
            vol_audit, grid, gempy_rep)


def build_samples(grid, field: SyntheticGradeField):
    """合成样品：5×5 钻孔、每孔 23 层（z=-480..-40 步长 20），域按 GemPy 分类。"""
    xs = [100.0, 300.0, 500.0, 700.0, 900.0]
    zs = np.arange(-480.0, -39.0, 20.0)
    pts, holes, doms = [], [], []
    for hx, x in enumerate(xs):
        for hy, y in enumerate(xs):
            for z in zs:
                pts.append([x, y, z])
                holes.append(f"H{hx * 5 + hy:02d}")
    pts = np.asarray(pts, dtype=float)
    doms = np.array([str(int(c)) for c in classify_by_regular_grid(grid, pts)],
                    dtype=object)
    grades = {a: field.value(pts[:, 0], pts[:, 1], pts[:, 2], a)
              for a in ANALYTES}
    return pts, holes, doms, grades


def make_field(grid) -> SyntheticGradeField:
    """按 GemPy 分类探针确定上下域标签，构造与分类器一致的合成品位场。"""
    above = classify_by_regular_grid(grid, np.array([[100.0, 500.0, -50.0]]))
    below = classify_by_regular_grid(grid, np.array([[100.0, 500.0, -300.0]]))
    da, db = str(int(above[0])), str(int(below[0]))
    if da == db:  # 理论不发生；防御
        da, db = "1", "2"
    return SyntheticGradeField({a: ElementFieldSpec(**ELEMENT_SPECS[a])
                                for a in ANALYTES},
                               b=-100.0, a=-0.3, domain_above=da,
                               domain_below=db)


def make_domain_configs(cfg_yaml: dict) -> dict[str, DomainBlockKrigingConfig]:
    import gstools as gs
    d = cfg_yaml["default"]
    n = cfg_yaml["neighborhood"]
    model = gs.Spherical(dim=3, var=d["sill"] - d["nugget"],
                         len_scale=[d["major_range"], d["semi_major_range"],
                                    d["minor_range"]],
                         nugget=d["nugget"],
                         angles=azplunge_to_gstools_angles(
                             d["major_azimuth_deg"], d["major_plunge_deg"]))
    ncfg = NeighborhoodConfig(
        major_range=n["major_range"], semi_major_range=n["semi_major_range"],
        minor_range=n["minor_range"],
        major_azimuth_deg=n["major_azimuth_deg"],
        major_plunge_deg=n["major_plunge_deg"],
        min_points=n["min_points"], max_points=n["max_points"],
        max_samples_per_hole=n["max_samples_per_hole"],
        min_sectors=n["min_sectors"], max_per_sector=n["max_per_sector"],
        search_radius_factor=n.get("search_radius_factor", 1.0))
    prefix = d["variogram_model_id_prefix"]
    return {dom: DomainBlockKrigingConfig(
        dom, model, f"{prefix}-D{dom}", ncfg,
        cfg_yaml["discretization"]["default_resolution"])
        for dom in ("1", "2")}


def _model_az90(cfg_yaml: dict):
    import gstools as gs
    d = cfg_yaml["default"]
    return gs.Spherical(dim=3, var=d["sill"] - d["nugget"],
                        len_scale=[d["major_range"], d["semi_major_range"],
                                   d["minor_range"]],
                        nugget=d["nugget"],
                        angles=azplunge_to_gstools_angles(90.0, 0.0))


def _estimate_leaves(engine, leaves, fracs_by_block, analytes, n):
    ests, dom_records, stats = engine.estimate_many(
        leaves, fracs_by_block, analytes, n=n,
        chunk_size=50, progress_every=1000)
    return ests, dom_records, stats


def _flat_estimates(estimates: dict) -> list:
    return [estimates[k] for k in sorted(estimates)]


def render_figures(leaves, estimates, run_id, rep_dir: Path,
                   fracs_by_block) -> dict[str, Path]:
    figs: dict[str, Path] = {}
    for a in ANALYTES:
        vals = np.array([estimates[(b.block_id, a)].estimated_grade
                         if estimates[(b.block_id, a)].estimated_grade
                         is not None else np.nan for b in leaves],
                        dtype=float)
        figs[f"grade_{a}.png"] = render_scalar_scene(
            leaves, vals, rep_dir / f"grade_{a}.png", cmap="viridis",
            title=f"{a} block grade (synthetic units)", clim=(0.3, 2.4)
            if a != "Ag" else (10, 55))
    # 克里金方差（Mo）
    var_vals = np.array([estimates[(b.block_id, "Mo")].kriging_variance
                         if estimates[(b.block_id, "Mo")].kriging_variance
                         is not None else np.nan for b in leaves],
                        dtype=float)
    figs["kriging_variance_Mo.png"] = render_scalar_scene(
        leaves, var_vals, rep_dir / "kriging_variance_Mo.png", cmap="magma",
        title="Mo kriging variance")
    # 未估值块（Mo，OK 之外单独灰显）
    mo = np.array([estimates[(b.block_id, "Mo")].estimated_grade
                   if estimates[(b.block_id, "Mo")].estimated_grade is not None
                   else np.nan for b in leaves], dtype=float)
    not_ok = np.array([estimates[(b.block_id, "Mo")].estimation_status != "OK"
                       for b in leaves])
    mo_nan = mo.copy(); mo_nan[not_ok] = np.nan
    figs["unestimated_blocks.png"] = render_scalar_scene(
        leaves, mo_nan, rep_dir / "unestimated_blocks.png",
        title="Mo grade + unestimated blocks (grey)")
    # 混合域（合成）块
    comp = [b for b in leaves
            if estimates[(b.block_id, "Mo")].is_composite]
    if comp:
        comp_vals = np.array([estimates[(b.block_id, "Mo")].estimated_grade
                              for b in comp], dtype=float)
        figs["composite_blocks.png"] = render_scalar_scene(
            comp, comp_vals, rep_dir / "composite_blocks.png",
            title="MIXED-domain composite blocks (Mo)")
    # 切片与局部放大（Mo）
    figs["slice_z_m250.png"] = render_scalar_scene(
        leaves, mo, rep_dir / "slice_z_m250.png",
        clip_plane=((500.0, 500.0, -250.0), (0, 0, 1)),
        title="Horizontal slice z>-250 (Mo)")
    figs["slice_x_500.png"] = render_scalar_scene(
        leaves, mo, rep_dir / "slice_x_500.png",
        clip_plane=((500.0, 500.0, -250.0), (1, 0, 0)),
        title="Vertical slice x>500 (Mo)")
    figs["zoom_interface.png"] = render_scalar_scene(
        leaves, mo, rep_dir / "zoom_interface.png",
        clip_box=(250.0, 550.0, 250.0, 550.0, -450.0, -50.0),
        title="Zoom: interface zone (Mo)")
    return figs


def plot_directional_variogram(cfg_yaml: dict, rep_dir: Path) -> Path:
    from kriging_engine.ordinary import anisotropic_distances
    import gstools as gs
    d = cfg_yaml["default"]
    model = gs.Spherical(dim=3, var=d["sill"] - d["nugget"],
                         len_scale=[d["major_range"], d["semi_major_range"],
                                    d["minor_range"]],
                         nugget=d["nugget"],
                         angles=azplunge_to_gstools_angles(
                             d["major_azimuth_deg"], d["major_plunge_deg"]))
    fig, ax = plt.subplots(figsize=(7, 4.5))
    t = np.linspace(0.0, 400.0, 200)
    target = np.array([500.0, 500.0, -250.0])
    for name, vec in (("N-S (Y, major)", [0, 1, 0]),
                      ("E-W (X)", [1, 0, 0]),
                      ("Vertical (Z, minor)", [0, 0, 1])):
        pts = target + np.asarray(vec)[None, :] * t[:, None]
        dist = anisotropic_distances(model, pts, target)
        ax.plot(t, model.variogram(dist), label=name)
    ax.set_xlabel("lag (m)")
    ax.set_ylabel("semivariogram γ (synthetic units²)")
    ax.set_title("Anisotropic model directional semivariograms (synthetic)")
    ax.legend()
    fig.tight_layout()
    out = rep_dir / "directional_variogram.png"
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


def main() -> dict:
    t_start = time.perf_counter()
    cfg_yaml = load_config()
    run_id = new_run_id("G2")
    out_dir = OUT_BLOCKS / run_id
    rep_dir = OUT_REPORT / run_id
    for d in (out_dir, rep_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. 块体模型（几何 + 域占比 + leaf 标记）
    (parents, subs, leaves, refined_ids, fracs_by_block, val_rep,
     vol_audit, grid, gempy_rep) = build_blocks(run_id)
    n_mixed = sum(1 for b in leaves if b.domain_status == "MIXED_DOMAIN")

    # 2. 合成样品（域与品位一致）
    field = make_field(grid)
    pts, holes, doms, grades = build_samples(grid, field)
    domain_ids_used = sorted(set(doms))
    dcfg = make_domain_configs(cfg_yaml)
    rot = build_rotation_matrix(90.0, 0.0, 0.0)
    origin = np.array([0.0, 0.0, -500.0])

    # 3. 主估值：全部 active leaf × 5 元素 × n=4
    engine = BlockKrigingEngine(pts, holes, doms, grades, dcfg, rot, origin)
    t_est = time.perf_counter()
    estimates, dom_records, stats = _estimate_leaves(
        engine, leaves, fracs_by_block, ANALYTES, n=4)
    est_sec = time.perf_counter() - t_est

    # 4. 与真值对照（解析块平均）
    metrics, var_metrics, domain_metrics = {}, {}, {}
    for a in ANALYTES:
        truth, est, vv_ok = [], [], []
        for b in leaves:
            e = estimates[(b.block_id, a)]
            if e.estimation_status == "OK" and e.estimated_grade is not None:
                truth.append(field.exact_block_average(b, a))
                est.append(e.estimated_grade)
                vv_ok.append(e.kriging_variance)
        t = np.asarray(truth); e = np.asarray(est); vv = np.asarray(vv_ok)
        metrics[a] = regression_metrics(t, e)
        var_metrics[a] = variance_metrics(t, e, vv)
        dm = {}
        for dom in domain_ids_used:
            sel = [(b, a) for b in leaves if b.dominant_domain_id == dom]
            tt = np.array([field.exact_block_average(b, a) for b, _ in sel])
            ee = np.array([(estimates[(b.block_id, a)].estimated_grade
                            if estimates[(b.block_id, a)].estimated_grade
                            is not None else np.nan) for b, _ in sel],
                          dtype=float)
            ok = np.isfinite(tt) & np.isfinite(ee)
            if ok.sum():
                dm[dom] = regression_metrics(tt[ok], ee[ok])
        domain_metrics[a] = dm

    # 5. 离散分辨率收敛（2/4/8/16，Mo，确定性抽样 60 块）
    res_list = cfg_yaml["discretization"]["convergence_resolutions"]
    n_conv = cfg_yaml["discretization"]["convergence_n_blocks"]
    rng = np.random.default_rng(
        int(hashlib.sha256(run_id.encode()).hexdigest(), 16) % (2**32))
    conv_candidates = [b for b in leaves
                       if estimates[(b.block_id, "Mo")].estimation_status
                       == "OK"]
    rng.shuffle(conv_candidates)
    conv_blocks = conv_candidates[:n_conv]
    est_by_res, var_by_res = {}, {}
    for res in res_list:
        grade_map, var_list = {}, []
        for b in conv_blocks:
            est, _ = engine.estimate_block(b, fracs_by_block[b.block_id],
                                           "Mo", n=res)
            if est.estimation_status == "OK":
                grade_map[b.block_id] = est.estimated_grade
                var_list.append(est.kriging_variance)
        est_by_res[res] = grade_map
        var_by_res[res] = float(np.mean(var_list)) if var_list else np.nan
    conv = {
        "deltas": convergence_summary(est_by_res),
        "mean_kriging_variance": var_by_res,
        "n_blocks": {r: len(est_by_res[r]) for r in res_list},
        "rmse_vs_truth": {r: regression_metrics(
            np.array([field.exact_block_average(b, "Mo") for b in conv_blocks
                      if b.block_id in est_by_res[r]]),
            np.array([est_by_res[r][b.block_id] for b in conv_blocks
                      if b.block_id in est_by_res[r]])) for r in res_list},
    }

    # 6. 各向异性方向对照（az=0 vs az=90，Mo，全部 leaf）
    dcfg_az90 = {d: DomainBlockKrigingConfig(d, _model_az90(cfg_yaml),
                                             f"G2-SPH-SYNTH-AZ90-D{d}",
                                             c.neighborhood, c.discretization)
                 for d, c in dcfg.items()}
    eng_az90 = BlockKrigingEngine(pts, holes, doms, grades, dcfg_az90, rot,
                                  origin)
    est_az90, _, _ = _estimate_leaves(eng_az90, leaves, fracs_by_block,
                                      ["Mo"], n=4)
    t0 = np.array([field.exact_block_average(b, "Mo") for b in leaves])
    e0 = np.array([estimates[(b.block_id, "Mo")].estimated_grade
                   if estimates[(b.block_id, "Mo")].estimated_grade is not None
                   else np.nan for b in leaves])
    e90 = np.array([est_az90[(b.block_id, "Mo")].estimated_grade
                    if est_az90[(b.block_id, "Mo")].estimated_grade is not None
                    else np.nan for b in leaves])
    ok_az = np.isfinite(e0) & np.isfinite(e90)
    az_comp = {
        "az0": regression_metrics(t0, e0),
        "az90": regression_metrics(t0, e90),
        "estimate_corr": (float(np.corrcoef(e0[ok_az], e90[ok_az])[0, 1])
                          if ok_az.sum() > 1 else None),
        "note": ("估值层方向信号弱（16 邻域八分区配额稀释方向性）；"
                 "方向性已在协方差层由单元测试确定性断言，"
                 "本对照仅作记录，不追求强 RMSE 差异"),
    }

    # 7. 块尺寸效应（细分父块直接估值 vs 子块体积加权，Mo）
    parent_est_map, subs_by_parent, sub_est_map, sub_vol_map = {}, {}, {}, {}
    for p in parents:
        if p.block_id in refined_ids:
            est, _ = engine.estimate_block(p, fracs_by_block[p.block_id],
                                           "Mo", n=4)
            if est.estimation_status == "OK":
                parent_est_map[p.block_id] = est.estimated_grade
    for s in subs:
        e = estimates[(s.block_id, "Mo")]
        if e.estimation_status == "OK":
            subs_by_parent.setdefault(s.parent_block_id, []).append(s.block_id)
            sub_est_map[s.block_id] = e.estimated_grade
            sub_vol_map[s.block_id] = s.block_volume
    size_effect = block_size_comparison(parent_est_map, subs_by_parent,
                                        sub_est_map, sub_vol_map)

    # 8. 输出 Parquet + VTU
    leaf_ids = {b.block_id for b in leaves}
    frac_records = [BlockDomainFraction(
        block_id=bid, domain_id=d, volume_fraction=f,
        estimated_domain_volume=None, sampling_method="deterministic-grid",
        sampling_resolution=4, run_id=run_id)
        for bid, frs in fracs_by_block.items() if bid in leaf_ids
        for d, f in frs.items() if d not in ("UNASSIGNED", "DOMAIN_CONFLICT")]
    save_parquet(leaves, frac_records,
                 BlockModelMetadata(
                     block_model_id="G2-DEMO-M1", run_id=run_id,
                     config=cfg_yaml["default"], input_sha256={
                         "gempy_lith_block": grid.input_sha256},
                     software_versions=_versions(),
                     domain_version="synthetic-geo-model-v1",
                     gempy_version=gempy_rep.gempy_version,
                     n_parent_blocks=len(parents), n_sub_blocks=len(subs),
                     n_blocks_total=len(parents) + len(subs),
                     fraction_sampling_resolution=4, output_files=[],
                     elapsed_sec=0.0,
                     notes=["3G-2 合成演示；只含 active leaf 块体。",
                            "估值字段见 block_estimates.parquet。"]),
                 out_dir)
    save_block_kriging(_flat_estimates(estimates), dom_records, out_dir)
    extra = {}
    for a in ANALYTES:
        extra[f"grade_{a}"] = np.array(
            [estimates[(b.block_id, a)].estimated_grade for b in leaves],
            dtype=float)
        extra[f"krig_var_{a}"] = np.array(
            [estimates[(b.block_id, a)].kriging_variance for b in leaves],
            dtype=float)
        extra[f"krig_std_{a}"] = np.array(
            [estimates[(b.block_id, a)].kriging_std for b in leaves],
            dtype=float)
    extra["est_code_Mo"] = np.array(
        [EST_STATUS_CODES.get(estimates[(b.block_id, "Mo")].estimation_status,
                              99) for b in leaves], dtype=int)
    extra["is_composite_Mo"] = np.array(
        [int(estimates[(b.block_id, "Mo")].is_composite) for b in leaves],
        dtype=int)
    vtu_path = blocks_to_vtu(leaves, out_dir / "block_model_kriging.vtu",
                             extra_cell_arrays=extra)

    # VTU 重新读取一致性检查
    import pyvista as pv
    vtu_check = {}
    try:
        back = pv.read(vtu_path)
        vtu_check = {"n_cells": back.n_cells,
                     "cells_match": back.n_cells == len(leaves),
                     "arrays": sorted(back.cell_data.keys())}
    except Exception as exc:  # pragma: no cover
        vtu_check = {"error": str(exc)}

    # 9. 可视化（离屏 PyVista + matplotlib）
    figs = render_figures(leaves, estimates, run_id, rep_dir, fracs_by_block)
    figs["directional_variogram.png"] = plot_directional_variogram(
        cfg_yaml, rep_dir)

    # 10. 元数据与文件清单
    status_counts = {a: stats.status_counts.get(a, {}) for a in ANALYTES}
    meta = BlockKrigingMetadata(
        run_id=run_id, block_model_id="G2-DEMO-M1", analytes=ANALYTES,
        domain_models={d: {"model_type": cfg_yaml["default"]["model_type"],
                           "nugget": cfg_yaml["default"]["nugget"],
                           "sill": cfg_yaml["default"]["sill"],
                           "ranges": [cfg_yaml["default"]["major_range"],
                                      cfg_yaml["default"]["semi_major_range"],
                                      cfg_yaml["default"]["minor_range"]],
                           "azimuth_deg": cfg_yaml["default"][
                               "major_azimuth_deg"],
                           "plunge_deg": cfg_yaml["default"][
                               "major_plunge_deg"]}
                       for d in dcfg},
        neighborhood_configs={d: c.neighborhood.to_dict() for d, c in
                              dcfg.items()},
        discretization_resolutions=res_list,
        n_blocks_total=len(parents) + len(subs), n_active_leaves=len(leaves),
        status_counts=status_counts, elapsed_sec=round(
            time.perf_counter() - t_start, 2),
        notes=[
            "全部为合成数据（GemPy 倾斜界面 + 合成品位场 + 合成钻孔），"
            "非真实矿床；品位单位为 synthetic units。",
            "离散化块体普通克里金：点-块平均半变差 γ̄(p,V) 与块内平均半变差"
            "γ̄(V,V) 按 block_covariance 计算，Nugget 遵守 γ(0)=0 约定"
            "（块金按 nugget·(1−1/N) 收敛，不重复计入）。",
            "只对 active leaf 块体估值；已细分父块 inactive，禁止重复估值。",
            "混合域块体按各域有效体积分数合成（estimation_domain_id="
            "COMPOSITE），合成方差按各域误差独立近似 Σw²σ²_d。",
            "未估值属性保持 NULL；邻域不足/奇异/失败记录 estimation_status。",
            "体积占比为 4×4×4 确定性采样数值近似（3G-1），本阶段沿用。",
            "本阶段不开发正式资源量分类，不计算吨位/金属量。",
            f"体积守恒审计：{vol_audit}",
            f"各向异性方向对照：az0 RMSE={az_comp['az0'].get('rmse')}，"
            f"az90 RMSE={az_comp['az90'].get('rmse')}（估值层方向信号弱，"
            "协方差层已有确定性断言）。",
        ],
        extra={
            "rng_seed": RNG_SEED,
            "n_samples": len(pts), "n_holes": len(set(holes)),
            "n_mixed_leaves": n_mixed,
            "n_refined_parents": len(refined_ids),
            "subblock_validation": {
                "valid": val_rep.is_valid, "overlap": val_rep.overlap_pairs,
                "outside": val_rep.outside_parent,
                "volume_mismatch": val_rep.volume_mismatch,
                "zero_volume": val_rep.zero_or_negative_volume},
            "leaf_volume_audit": vol_audit,
            "est_sec": round(est_sec, 2),
            "metrics": metrics, "variance_metrics": var_metrics,
            "domain_metrics": domain_metrics,
            "convergence": conv,
            "anisotropy_comparison": az_comp,
            "block_size_effect": size_effect,
            "vtu_check": vtu_check,
            "figures": {k: str(v) for k, v in figs.items()},
            "config_path": str(CONFIG_PATH),
            "resource_warning": (
                f"active leaves={len(leaves)}（≤ "
                f"{cfg_yaml['runtime']['max_blocks_warn']} 无预警）"
                if len(leaves) <= cfg_yaml["runtime"]["max_blocks_warn"]
                else f"active leaves={len(leaves)} 超过阈值 "
                f"{cfg_yaml['runtime']['max_blocks_warn']}，高分辨率模型"
                "建议分块输出"),
        })
    meta.save(rep_dir / "block_kriging_metadata.json")
    out_files = sorted([p for d in (out_dir, rep_dir)
                        for p in d.rglob("*") if p.is_file()])
    manifest = file_manifest(out_files)
    (rep_dir / "file_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")

    summary = {
        "run_id": run_id,
        "n_samples": len(pts), "n_holes": len(set(holes)),
        "n_active_leaves": len(leaves),
        "n_refined": len(refined_ids),
        "status_counts_Mo": status_counts.get("Mo", {}),
        "rmse": {a: metrics[a]["rmse"] for a in ANALYTES},
        "bias": {a: metrics[a]["bias"] for a in ANALYTES},
        "corr": {a: metrics[a]["corr"] for a in ANALYTES},
        "conv_max_abs": conv["deltas"].get("8->16", {}).get("max_abs"),
        "est_sec": round(est_sec, 2),
        "total_sec": round(time.perf_counter() - t_start, 2),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return {"run_id": run_id, "meta": meta, "summary": summary}


if __name__ == "__main__":
    main()
