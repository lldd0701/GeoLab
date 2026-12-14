"""GeoLab — Phase 3G-1 演示管线：块体模型几何 + 地质域编码。

数据来源（全部为人工合成数据，非真实矿床）：
- GemPy 合成地质模型（Phase 3C 倾斜界面，两个地质单元，1000×1000×500 m）
  → GemPyAdapter → 规则分类网格 → 块体域编码与体积占比；
- 合成演示块模型（50 m 父块，20×20×10=4000 块，含 2×2×2 边界块细分）。

纪律：
- 本阶段不执行块体克里金、不计算吨位/金属量、不进行资源量分类；
- 品位/吨位/金属量字段不存在（未估值属性保持 NULL）；
- 体积占比为确定性采样数值近似（2/4/8 收敛性测试，注明方法与精度）；
- 每个运行独立 run_id，禁止覆盖历史成果。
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

from block_model_engine import (
    BlockGridEngine,
    BlockModelConfig,
    BlockModelMetadata,
    DomainCodingEngine,
    FractionConfig,
    GemPyAdapter,
    SubBlockingEngine,
    VolumeFractionEngine,
    blocks_to_vtu,
    save_parquet,
    validate_subblocks,
)
from block_model_engine.domain_coding import classify_by_regular_grid
from block_model_engine.visualization import render_block_scene
from data_engine.provenance import file_manifest, new_run_id, sha256_file

FIX = PROJECT_ROOT / "tests" / "fixtures"
OUT_BLOCKS = PROJECT_ROOT / "data" / "processed" / "block_models"
OUT_REPORT = PROJECT_ROOT / "outputs" / "reports" / "block_model"

RNG_SEED = 20261214


def _versions() -> dict:
    import gempy
    return {"python": sys.version.split()[0], "gempy": gempy.__version__,
            "numpy": np.__version__, "pandas": pd.__version__}


def build_synth_gempy_grid() -> tuple:
    """构建 Phase 3C 同款合成倾斜界面模型 → (GeoClassificationGrid, report)。"""
    import gempy as gp
    geo_model = gp.create_geomodel(
        project_name="GeoLab_Phase3G1_Demo",
        extent=[0, 1000, 0, 1000, -500, 0],
        resolution=[20, 20, 15], refinement=1,
        structural_frame=gp.data.StructuralFrame.initialize_default_structure())
    geo_model.update_transform(gp.data.GlobalAnisotropy.NONE)
    xs, ys, zs = [], [], []
    for x in (100.0, 300.0, 500.0, 700.0, 900.0):
        z = -100.0 - 0.3 * x
        for y in (250.0, 500.0, 750.0):
            xs.append(x); ys.append(y); zs.append(z)
    gp.add_surface_points(geo_model, x=xs, y=ys, z=zs,
                          elements_names="surface1")
    gp.add_orientations(geo_model, x=[500.0], y=[500.0], z=[-250.0],
                        elements_names="surface1",
                        pole_vector=[[0.2873, 0.0, 0.9578]])
    gp.map_stack_to_surfaces(gempy_model=geo_model,
                             mapping_object={"default_formations": ("surface1",)})
    sol = gp.compute_model(
        gempy_model=geo_model,
        engine_config=gp.data.GemPyEngineConfig(
            backend=gp.data.AvailableBackends.numpy))
    adapter = GemPyAdapter()
    grid, rep = adapter.extract_classification_grid(geo_model, sol)
    return grid, rep


def main() -> dict:
    t_start = time.perf_counter()
    run_id = new_run_id("G1")
    out_dir = OUT_BLOCKS / run_id
    rep_dir = OUT_REPORT / run_id
    for d in (out_dir, rep_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. 合成地质模型 → 分类网格
    grid, gempy_rep = build_synth_gempy_grid()

    # 2. 块模型配置（合成演示，与地质模型同一世界坐标系）
    cfg = BlockModelConfig(
        model_name="G1-DEMO",
        coordinate_crs="EPSG:32650",
        elevation_datum="synthetic-local-datum",
        unit="m",
        origin_x=0.0, origin_y=0.0, origin_z=-500.0,
        extent_x=1000.0, extent_y=1000.0, extent_z=500.0,
        rotation_azimuth=0.0, rotation_dip=0.0, rotation_roll=0.0,
        parent_block_size_x=50.0, parent_block_size_y=50.0,
        parent_block_size_z=50.0,
        subblocking_mode="boundary_one_level",
        min_subblock_size=5.0, max_subdivision_level=2,
        max_blocks=200_000, fraction_resolution=4)
    cfg.validate()
    engine = BlockGridEngine(cfg)
    t_geom = time.perf_counter()
    parents = engine.generate_blocks("G1-DEMO-M1", run_id, "v1")
    geom_sec = time.perf_counter() - t_geom

    # 3. 域编码 + 体积占比（确定性采样 4×4×4，默认分辨率）
    coding = DomainCodingEngine(grid=grid)
    fe = VolumeFractionEngine(
        lambda pts: (np.array([str(int(c)) for c in
                               classify_by_regular_grid(grid, pts)],
                              dtype=object),
                     np.zeros(len(pts), dtype=int)),
        config=FractionConfig(default_resolution=4))
    t_frac = time.perf_counter()
    fraction_results = fe.compute_blocks(parents, resolution=4, run_id=run_id)
    frac_sec = time.perf_counter() - t_frac
    for b in parents:
        r = fraction_results[b.block_id]
        b.dominant_domain_id = r.dominant_domain_id
        b.domain_status = r.domain_status

    # 4. 边界块一级细分（混合判定）
    fracs_by_block = {bid: r.fractions
                      for bid, r in fraction_results.items()}
    subber = SubBlockingEngine(cfg)
    subs, refined_ids = subber.boundary_one_level(parents, fracs_by_block,
                                                  run_id)
    # 子块编码（与父块同一分类器）
    sub_results = fe.compute_blocks(subs, resolution=4, run_id=run_id)
    for s in subs:
        r = sub_results[s.block_id]
        s.dominant_domain_id = r.dominant_domain_id
        s.domain_status = r.domain_status
    val_rep = validate_subblocks(parents, subs)

    # 5. 收敛性（界面穿越块典型样例，2/4/8）
    mixed_parents = [b for b in parents
                     if b.domain_status in ("MIXED_DOMAIN",)]
    conv = {}
    if mixed_parents:
        sample = mixed_parents[0]
        conv = fe.convergence_analysis(sample, run_id=run_id)

    # 6. 输出 Parquet + VTU
    all_blocks = parents + subs
    frac_records = []
    for bid, r in fraction_results.items():
        frac_records.extend(r.to_fraction_records(run_id))
    for bid, r in sub_results.items():
        frac_records.extend(r.to_fraction_records(run_id))
    paths = save_parquet(all_blocks, frac_records,
                         BlockModelMetadata(block_model_id="G1-DEMO-M1",
                                            run_id=run_id), out_dir)
    vtu_path = blocks_to_vtu(all_blocks, out_dir / "block_model.vtu")

    # 7. 可视化（离屏 PyVista）
    figs = {}
    figs["blocks_by_lithology.png"] = render_block_scene(
        parents, rep_dir / "blocks_by_lithology.png",
        title=f"Block model by lithology domain ({run_id})")
    figs["mixed_blocks_only.png"] = render_block_scene(
        [b for b in parents if b.domain_status == "MIXED_DOMAIN"],
        rep_dir / "mixed_blocks_only.png", title="MIXED_DOMAIN blocks")
    figs["unassigned_blocks.png"] = render_block_scene(
        [b for b in parents if b.domain_status == "UNASSIGNED"],
        rep_dir / "unassigned_blocks.png", title="UNASSIGNED blocks")
    figs["horizontal_slice.png"] = render_block_scene(
        parents, rep_dir / "horizontal_slice.png",
        clip_plane=((500.0, 500.0, -250.0), (0, 0, 1)),
        title="Horizontal slice z=-250")
    figs["vertical_slice.png"] = render_block_scene(
        parents, rep_dir / "vertical_slice.png",
        clip_plane=((500.0, 500.0, -250.0), (1, 0, 0)),
        title="Vertical slice x=500")
    figs["subblock_levels.png"] = render_block_scene(
        parents + subs, rep_dir / "subblock_levels.png",
        title="Parent blocks + boundary sub-blocks")
    # 收敛性图（matplotlib）
    if conv:
        fig, ax = plt.subplots(figsize=(7, 4.5))
        res = conv["by_resolution"]
        xs = sorted(res)
        for dom in ("1", "2"):
            ys = [res[r]["fractions"].get(dom, 0.0) for r in xs]
            ax.plot(xs, ys, "o-", label=f"domain {dom}")
        ax.set_xlabel("每维采样点数（确定性网格）")
        ax.set_ylabel("体积占比（数值近似）")
        ax.set_title("体积占比收敛性（界面穿越块）")
        ax.legend()
        fig.tight_layout()
        figs["fraction_convergence.png"] = rep_dir / "fraction_convergence.png"
        fig.savefig(figs["fraction_convergence.png"], dpi=130)
        plt.close(fig)

    # 8. 元数据与文件清单
    out_files = sorted([p for d in (out_dir, rep_dir)
                        for p in d.rglob("*") if p.is_file()])
    meta = BlockModelMetadata(
        block_model_id="G1-DEMO-M1", run_id=run_id,
        config=cfg.to_dict(),
        input_sha256={"gempy_lith_block": grid.input_sha256},
        software_versions=_versions(),
        domain_version="synthetic-geo-model-v1",
        gempy_version=gempy_rep.gempy_version,
        n_parent_blocks=len(parents), n_sub_blocks=len(subs),
        n_blocks_total=len(all_blocks),
        fraction_sampling_resolution=4,
        output_files=[str(p) for p in out_files],
        elapsed_sec=round(time.perf_counter() - t_start, 2),
        notes=[
            "全部为合成数据（GemPy 倾斜界面 + 合成块模型），非真实矿床。",
            "体积占比为确定性规则采样数值近似（4×4×4 默认，2/4/8 收敛性），"
            "精度受采样分辨率限制，未做精确几何求交。",
            "center_domain_id 未使用（未做仅中心点编码）；"
            "dominant_domain_id 由体积占比导出。",
            "本阶段不执行块体克里金，不计算吨位/金属量/资源量分类。",
            f"边界块细分：{len(refined_ids)} 个混合父块细分 2×2×2，"
            f"子块验证 {'通过' if val_rep.is_valid else '失败'}。",
        ],
        extra={
            "rng_seed": RNG_SEED,
            "geom_sec": round(geom_sec, 3),
            "fraction_sec": round(frac_sec, 3),
            "n_refined_parents": len(refined_ids),
            "subblock_validation": {
                "n_sub_blocks": val_rep.n_sub_blocks,
                "n_parents_with_subs": val_rep.n_parents_with_subs,
                "overlap": val_rep.overlap_pairs,
                "outside": val_rep.outside_parent,
                "volume_mismatch": val_rep.volume_mismatch,
                "duplicates": val_rep.duplicate_ids,
                "zero_volume": val_rep.zero_or_negative_volume,
            },
            "convergence": conv,
            "gempy_report": gempy_rep.to_dict(),
            "figures": {k: str(v) for k, v in figs.items()},
        })
    meta.save(rep_dir / "block_model_metadata.json")
    out_files = sorted([p for d in (out_dir, rep_dir)
                        for p in d.rglob("*") if p.is_file()])
    manifest = file_manifest(out_files)
    (rep_dir / "file_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")

    status_counts = {s: sum(1 for b in parents if b.domain_status == s)
                     for s in ("SINGLE_DOMAIN", "MIXED_DOMAIN",
                               "UNASSIGNED", "DOMAIN_CONFLICT")}
    print(json.dumps({
        "run_id": run_id,
        "n_parents": len(parents), "n_subs": len(subs),
        "n_refined": len(refined_ids),
        "domain_status": status_counts,
        "geom_sec": round(geom_sec, 2), "frac_sec": round(frac_sec, 2),
        "subblock_valid": val_rep.is_valid,
        "convergence": conv.get("max_fraction_delta") if conv else None,
        "figures": len(figs),
    }, ensure_ascii=False, indent=2))
    return {"run_id": run_id, "meta": meta}


if __name__ == "__main__":
    main()
