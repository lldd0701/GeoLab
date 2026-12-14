"""GeoLab — GemPy 适配器（Phase 3G-1）。

把 GemPy 2026 模型输出适配为块模型可用的规则地质分类网格
（GeoClassificationGrid），并生成适配质量报告。

输入：
- GemPy GeoModel 对象 + 计算后的 solutions；
- 模型空间范围、地质类别、地质网格坐标、坐标变换信息（自动提取）。

纪律：
- 优先使用已验证公开 API（raw_arrays.lith_block + grid.regular_grid）；
- GemPy save_model 仍有开发中提示，不得作为唯一模型数据来源；
- 保留原始输出数组、类别编码、网格变换参数、模型版本、输入哈希；
- 不得修改 Phase 3C 历史模型。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .domain_coding import GeoClassificationGrid


@dataclass
class GemPyAdapterReport:
    source: str = "gempy"
    gempy_version: str = ""
    model_name: str = ""
    extent: Optional[list[float]] = None
    resolution: Optional[list[int]] = None
    spacing: Optional[list[float]] = None
    n_cells: int = 0
    class_counts: dict = field(default_factory=dict)
    class_encoding: dict = field(default_factory=dict)
    lith_block_sha256: str = ""
    warnings: list[str] = field(default_factory=list)
    grid_shape: Optional[tuple[int, int, int]] = None

    def to_dict(self) -> dict:
        return {
            "source": self.source, "gempy_version": self.gempy_version,
            "model_name": self.model_name, "extent": self.extent,
            "resolution": self.resolution, "spacing": self.spacing,
            "n_cells": self.n_cells,
            "class_counts": {str(k): int(v) for k, v in self.class_counts.items()},
            "class_encoding": self.class_encoding,
            "lith_block_sha256": self.lith_block_sha256,
            "warnings": self.warnings,
            "grid_shape": list(self.grid_shape) if self.grid_shape else None,
        }


class GemPyAdapter:
    """GemPy 模型 → GeoClassificationGrid 标准适配接口。"""

    def extract_classification_grid(self, geo_model, solutions
                                    ) -> tuple[GeoClassificationGrid,
                                               GemPyAdapterReport]:
        """从 GemPy 模型提取规则地质分类网格。

        lith_block 展平顺序实测为 C-order (i,j,k)，k 变化最快；
        regular_grid.extent 为 [xmin,xmax,ymin,ymax,zmin,zmax]；
        dx = extent_span / (resolution-1)（节点间距，实测 20 分辨率 → dx=50）。
        """
        import gempy as gp

        rep = GemPyAdapterReport()
        rep.gempy_version = getattr(gp, "__version__", "unknown")
        rep.model_name = getattr(geo_model, "meta", None)
        rep.model_name = (rep.model_name.project_name
                          if hasattr(rep.model_name, "project_name")
                          else str(getattr(rep.model_name, "name",
                                           "gempy-model")))
        rgg = geo_model.grid.regular_grid
        extent = [float(v) for v in rgg.extent]
        resolution = [int(v) for v in rgg.resolution]
        rep.extent = extent
        rep.resolution = resolution
        # 节点间距（GemPy regular grid 用 resolution 节点/单元，dx 已实测）
        if hasattr(rgg, "dx") and rgg.dx is not None:
            dx = float(np.asarray(rgg.dx).ravel()[0]
                       if hasattr(np.asarray(rgg.dx), "ravel")
                       else rgg.dx)
        else:
            dx = extent[1] - extent[0]
            dx = dx / (resolution[0] - 1) if resolution[0] > 1 else dx
        spacing = [dx] * 3
        if hasattr(rgg, "dx_dy_dz") and rgg.dx_dy_dz is not None:
            d = np.asarray(rgg.dx_dy_dz, dtype=float).ravel()
            if d.size == 3:
                spacing = [float(v) for v in d]
        rep.spacing = spacing

        lith = np.asarray(solutions.raw_arrays.lith_block)
        n_cells = int(np.prod(resolution))
        if lith.size != n_cells:
            raise ValueError(
                f"lith_block 长度 {lith.size} 与 resolution 积 {n_cells} 不一致")
        class_array = lith.reshape(resolution[0], resolution[1], resolution[2])
        rep.grid_shape = tuple(class_array.shape)
        rep.n_cells = int(class_array.size)

        unique, counts = np.unique(class_array, return_counts=True)
        rep.class_counts = {str(int(u)): int(c)
                            for u, c in zip(unique, counts)}

        # 类别编码：类别整数 → 名称（默认按 surface 顺序映射，
        # 调用方可传入自定义映射覆盖）
        rep.class_encoding = {str(int(u)): f"unit-{int(u)}"
                              for u in unique}
        if geo_model.structural_frame is not None:
            # 尝试用 stack 名称补充编码
            try:
                elements = geo_model.structural_frame.structural_elements_dict
                units = getattr(elements, "elements", None) or {}
                # 仅当可枚举时映射；否则保留默认
                if isinstance(units, dict):
                    names = list(units.keys())
                    # GemPy 类别 1..n 对应 units 顺序（经验映射，文档注明）
                    for code in unique:
                        idx = int(code)
                        if 1 <= idx <= len(names):
                            rep.class_encoding[str(int(code))] = names[idx - 1]
            except Exception:
                rep.warnings.append("类别名称映射不可用，使用默认 unit-N 编码")

        grid = GeoClassificationGrid(
            class_array=class_array,
            origin=(extent[0], extent[2], extent[4]),
            spacing=tuple(spacing),
            class_encoding=rep.class_encoding,
            source=f"gempy:{rep.model_name}",
            source_version=rep.gempy_version,
            input_sha256=hashlib.sha256(lith.tobytes()).hexdigest(),
            notes=["GemPy regular grid 节点间距按 extent/(resolution-1)；"
                   "类别 0=未知/基底（保留），类别编码见 class_encoding"],
        )
        rep.lith_block_sha256 = grid.input_sha256
        rep.warnings.append(
            "GemPy save_model 有开发中提示，未作为唯一数据来源；"
            "原始 lith_block 数组已哈希保留。")
        return grid, rep

    def classify(self, grid: GeoClassificationGrid, points: np.ndarray
                 ) -> np.ndarray:
        """规则网格分类（最近单元）。"""
        from .domain_coding import classify_by_regular_grid
        return classify_by_regular_grid(grid, points)
