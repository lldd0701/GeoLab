"""GeoLab — 共享 GSTools CovModel 构建器（Phase 3F-2）。

从 KrigingModelConfig 重建已审核的理论变异函数模型：
- Spherical / Exponential / Gaussian；
- nugget / sill / 三轴变程；
- 方位/倾伏 → GSTools Tait-Bryan angles（azplunge_clockwise_from_north）；
- variogram_model_id 生成与校验（估值禁止自动重拟合）。

纪律：
- 禁止估值时自动重新拟合变异函数；
- semi_major != minor 时要求显式 gstools_angles（不猜测）；
- 模型 ID 用于全链路追溯（估值结果 → 变异函数审核记录）。
"""

from __future__ import annotations

import hashlib
import json

import numpy as np

from neighborhood_engine.direction_convention import azplunge_to_gstools_angles

_MODEL_CLASSES = {
    "spherical": "Spherical",
    "exponential": "Exponential",
    "gaussian": "Gaussian",
}


def build_covmodel(config):
    """从 KrigingModelConfig 构建 GSTools CovModel（dim=3）。

    返回 (model, variogram_model_id)。
    """
    import gstools as gs
    config.validate()
    cls = getattr(gs, _MODEL_CLASSES[config.model_type])
    var = config.sill - config.nugget
    if config.rotation_convention == "gstools_angles_explicit":
        angles = None  # 由调用方显式覆盖（config 无 angles 字段时禁止）
        raise NotImplementedError(
            "gstools_angles_explicit 需要 KrigingModelConfig 提供 gstools_angles 字段")
    else:
        angles = azplunge_to_gstools_angles(config.major_azimuth_deg,
                                            config.major_plunge_deg)
    model = cls(dim=3, var=var, len_scale=[config.major_range,
                                           config.semi_major_range,
                                           config.minor_range],
                nugget=config.nugget, angles=angles)
    mid = _model_id(config)
    return model, mid


def _model_id(config) -> str:
    payload = json.dumps(config.to_dict(), sort_keys=True)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
    return f"{config.model_type}-{config.nugget:g}-{config.sill:g}-{digest}"


def model_summary(model, model_id: str) -> dict:
    """输出模型可追溯摘要（含角度约定与来源）。"""
    import gstools as gs
    return {
        "variogram_model_id": model_id,
        "model_class": type(model).__name__,
        "dim": model.dim,
        "nugget": float(model.nugget),
        "sill": float(model.var + model.nugget),
        "len_scale": [float(x) for x in np.atleast_1d(model.len_scale)],
        "angles_deg": [float(np.rad2deg(a)) for a in model.angles],
        "rotation_order": "Tait-Bryan z,y,x",
        "source": "已审核理论变异函数参数（Phase 3F-1 拟合输出），非自动重拟合",
    }
