"""GeoLab — Phase 3C：GemPy 2026.0.3 首个地质模型（Synthetic Demo）。

模型内容：
- 三维规则计算区域：X 0-1000 m，Y 0-1000 m，Z -500-0 m
- 分辨率 20 x 20 x 15（低分辨率，适配 16GB 内存）
- 一个倾斜地质界面（走向 Y，倾向 +X，倾角约 16.7°），划分两个地质单元
- 15 个界面点 + 1 个产状数据

所有数据均为合成演示数据（Synthetic Demo），不代表真实矿床。
"""

import time
from pathlib import Path

import gempy as gp

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "outputs" / "models" / "phase3c_demo"

EXTENT = [0, 1000, 0, 1000, -500, 0]
RESOLUTION = [20, 20, 15]
INTERFACE_SLOPE = 0.3  # dz/dx，界面沿 +X 每米下降 0.3 m


def interface_points():
    """倾斜界面上规则分布的界面点：5 个 X 剖面 x 3 条 Y 线 = 15 个点。"""
    xs, ys, zs = [], [], []
    for x in (100.0, 300.0, 500.0, 700.0, 900.0):
        z = -100.0 - INTERFACE_SLOPE * x
        for y in (250.0, 500.0, 750.0):
            xs.append(x)
            ys.append(y)
            zs.append(z)
    return xs, ys, zs


def build_demo_model():
    """创建并计算 Phase 3C 演示模型，返回 (geo_model, solutions)。"""
    geo_model = gp.create_geomodel(
        project_name="GeoLab_Phase3C_Demo",
        extent=EXTENT,
        resolution=RESOLUTION,
        refinement=1,
        structural_frame=gp.data.StructuralFrame.initialize_default_structure(),
    )
    geo_model.update_transform(gp.data.GlobalAnisotropy.NONE)

    xs, ys, zs = interface_points()
    gp.add_surface_points(geo_model, x=xs, y=ys, z=zs, elements_names="surface1")

    # 倾斜界面法向（指向上方）：normalize(0.3, 0, 1)
    gp.add_orientations(
        geo_model,
        x=[500.0], y=[500.0], z=[-250.0],
        elements_names="surface1",
        pole_vector=[[0.2873, 0.0, 0.9578]],
    )

    gp.map_stack_to_surfaces(
        gempy_model=geo_model,
        mapping_object={"default_formations": ("surface1",)},
    )

    sol = gp.compute_model(
        gempy_model=geo_model,
        engine_config=gp.data.GemPyEngineConfig(
            backend=gp.data.AvailableBackends.numpy,
        ),
    )
    return geo_model, sol


def main():
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    geo_model, sol = build_demo_model()
    dt = time.perf_counter() - t0

    ra = sol.raw_arrays
    lith = ra.lith_block
    unique, counts = np_unique_counts(lith)
    print("== GeoLab Phase 3C Demo Model ==")
    print(f"gempy version : {gp.__version__}")
    print(f"backend       : numpy (torch installed: {_torch_installed()})")
    print(f"extent        : {EXTENT}")
    print(f"resolution    : {RESOLUTION}")
    print(f"n cells       : {len(lith)}")
    print(f"lith units    : {dict(zip(unique.tolist(), counts.tolist()))}")
    print(f"compute time  : {dt:.3f} s")
    print(f"scalar field  : min {ra.scalar_field_matrix.min():.3f}, max {ra.scalar_field_matrix.max():.3f}")
    print(f"mask          : {int(ra.mask_matrix.sum())}/{ra.mask_matrix.size} True")

    model_path = MODEL_DIR / "phase3c_demo.gempy"
    gp.save_model(geo_model, path=str(model_path))
    print(f"saved model   : {model_path}")
    return 0


def np_unique_counts(a):
    import numpy as np
    u, c = np.unique(a, return_counts=True)
    return u, c


def _torch_installed():
    import importlib.util
    return importlib.util.find_spec("torch") is not None


if __name__ == "__main__":
    raise SystemExit(main())
