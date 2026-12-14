"""GeoLab — 规则块体网格引擎（Phase 3G-1）。

- 三维规则块体网格生成（ceil 截断的边界块处理，不生成范围外块体）；
- 旋转（azimuth/dip/roll）与世界-局部坐标双向变换；
- 按空间范围查询、按 block_id 查询；
- 分块生成（chunk）与最大块数限制，不构造无上限三维数组。

坐标系约定详见 BlockModelConfig docstring（schemas.py）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional

import numpy as np

from .schemas import (BlockModelConfig, BlockRecord, GEO_FULL, GEO_TRUNCATED)


def build_rotation_matrix(azimuth_deg: float, dip_deg: float,
                          roll_deg: float) -> np.ndarray:
    """全局→局部正交旋转矩阵 R（3×3）。

    R = R_y(roll) · R_x(dip) · R_az(azimuth)
    - R_az：方位，自北（+Y）顺时针为正：
      [[sin az, cos az, 0], [-cos az, sin az, 0], [0, 0, 1]]
    - R_x(dip)：绕旋转后 X' 轴，倾伏向下为正（右手系）
    - R_y(roll)：绕旋转后 Y'' 轴，逆时针为正（右手系）
    局部→全局用 Rᵀ。
    """
    az = math.radians(azimuth_deg)
    dip = math.radians(dip_deg)
    roll = math.radians(roll_deg)
    r_az = np.array([[math.sin(az), math.cos(az), 0.0],
                     [-math.cos(az), math.sin(az), 0.0],
                     [0.0, 0.0, 1.0]])
    c, s = math.cos(dip), math.sin(dip)
    r_dip = np.array([[1.0, 0.0, 0.0],
                      [0.0, c, -s],
                      [0.0, s, c]])
    c, s = math.cos(roll), math.sin(roll)
    r_roll = np.array([[c, 0.0, s],
                       [0.0, 1.0, 0.0],
                       [-s, 0.0, c]])
    return r_roll @ r_dip @ r_az


def global_to_local(points: np.ndarray, origin: np.ndarray,
                    rot: np.ndarray) -> np.ndarray:
    """世界坐标 → 局部坐标：q = R·(p − origin)。"""
    p = np.asarray(points, dtype=float)
    o = np.asarray(origin, dtype=float)
    return (p - o) @ rot.T


def local_to_global(points: np.ndarray, origin: np.ndarray,
                    rot: np.ndarray) -> np.ndarray:
    """局部坐标 → 世界坐标：p = Rᵀ·q + origin。"""
    q = np.asarray(points, dtype=float)
    o = np.asarray(origin, dtype=float)
    return q @ rot + o


@dataclass
class BlockGridEngine:
    """三维规则父块网格。

    - 网格原点 = 模型局部最小角点（min corner）；
    - nx,ny,nz = ceil(extent/size)，边界块截断；
    - block_id = f"{model_name}-P{i:05d}-{j:05d}-{k:05d}"（稳定可复现）。
    """
    config: BlockModelConfig

    def __post_init__(self) -> None:
        self.config.validate()
        self.rot = build_rotation_matrix(self.config.rotation_azimuth,
                                         self.config.rotation_dip,
                                         self.config.rotation_roll)
        self.origin = np.array([self.config.origin_x, self.config.origin_y,
                                self.config.origin_z], dtype=float)
        self.nx = math.ceil(self.config.extent_x / self.config.parent_block_size_x)
        self.ny = math.ceil(self.config.extent_y / self.config.parent_block_size_y)
        self.nz = math.ceil(self.config.extent_z / self.config.parent_block_size_z)
        n_total = self.nx * self.ny * self.nz
        if n_total > self.config.max_blocks:
            raise ValueError(
                f"块体数量 {n_total} 超过 max_blocks={self.config.max_blocks}，"
                f"请调整块尺寸或上限（内存估算 ~{n_total * 800 / 1e6:.0f} MB）")

    # ------------------------------------------------------------ 几何
    def block_local_min(self, i: int, j: int, k: int) -> np.ndarray:
        """块 (i,j,k) 的局部最小角坐标。"""
        return np.array([i * self.config.parent_block_size_x,
                         j * self.config.parent_block_size_y,
                         k * self.config.parent_block_size_z])

    def block_size(self, i: int, j: int, k: int) -> tuple[float, float, float]:
        """块真实尺寸（边界块截断）。"""
        sx = self._edge_size(i, self.config.parent_block_size_x,
                             self.config.extent_x)
        sy = self._edge_size(j, self.config.parent_block_size_y,
                             self.config.extent_y)
        sz = self._edge_size(k, self.config.parent_block_size_z,
                             self.config.extent_z)
        return sx, sy, sz

    @staticmethod
    def _edge_size(idx: int, block_size: float, extent: float) -> float:
        lo = idx * block_size
        return min(block_size, extent - lo)

    def block_centroid(self, i: int, j: int, k: int) -> np.ndarray:
        """块中心的世界坐标。"""
        local_min = self.block_local_min(i, j, k)
        size = np.array(self.block_size(i, j, k))
        local_c = local_min + size / 2.0
        return local_to_global(local_c[None, :], self.origin, self.rot)[0]

    def block_id(self, i: int, j: int, k: int) -> str:
        return f"{self.config.model_name}-P{i:05d}-{j:05d}-{k:05d}"

    def geometry_status(self, i: int, j: int, k: int) -> str:
        sx, sy, sz = self.block_size(i, j, k)
        full = (math.isclose(sx, self.config.parent_block_size_x) and
                math.isclose(sy, self.config.parent_block_size_y) and
                math.isclose(sz, self.config.parent_block_size_z))
        return GEO_FULL if full else GEO_TRUNCATED

    # ------------------------------------------------------------ 生成
    def generate_blocks(self, block_model_id: str, run_id: str,
                        model_version: str,
                        chunk_ijk: tuple[int, int, int] = (64, 64, 64)
                        ) -> list[BlockRecord]:
        """分块（chunk）生成全部父块，返回 BlockRecord 列表。

        内存估算：单块记录 ~800 B；分块避免一次性构造无上限数组。
        """
        records: list[BlockRecord] = []
        for i0 in range(0, self.nx, chunk_ijk[0]):
            for j0 in range(0, self.ny, chunk_ijk[1]):
                for k0 in range(0, self.nz, chunk_ijk[2]):
                    records.extend(self._generate_chunk(
                        i0, j0, k0, chunk_ijk, block_model_id, run_id,
                        model_version))
        return records

    def _generate_chunk(self, i0, j0, k0, chunk_ijk, block_model_id, run_id,
                        model_version) -> list[BlockRecord]:
        out = []
        i1 = min(i0 + chunk_ijk[0], self.nx)
        j1 = min(j0 + chunk_ijk[1], self.ny)
        k1 = min(k0 + chunk_ijk[2], self.nz)
        for i in range(i0, i1):
            for j in range(j0, j1):
                for k in range(k0, k1):
                    lm = self.block_local_min(i, j, k)
                    sx, sy, sz = self.block_size(i, j, k)
                    c = self.block_centroid(i, j, k)
                    out.append(BlockRecord(
                        block_id=self.block_id(i, j, k),
                        parent_block_id=None,
                        block_model_id=block_model_id,
                        level=0, i=i, j=j, k=k,
                        local_x=float(lm[0]), local_y=float(lm[1]),
                        local_z=float(lm[2]),
                        centroid_x=float(c[0]), centroid_y=float(c[1]),
                        centroid_z=float(c[2]),
                        size_x=sx, size_y=sy, size_z=sz,
                        block_volume=sx * sy * sz,
                        center_domain_id=None, dominant_domain_id=None,
                        domain_status="UNASSIGNED",
                        geometry_status=self.geometry_status(i, j, k),
                        run_id=run_id, model_version=model_version))
        return out

    # ------------------------------------------------------------ 查询
    def query_bbox(self, blocks: Iterable[BlockRecord],
                   xmin: float, xmax: float, ymin: float, ymax: float,
                   zmin: float, zmax: float) -> list[BlockRecord]:
        """按世界坐标包围盒查询块体（中心点落在盒内）。"""
        out = []
        for b in blocks:
            if (xmin <= b.centroid_x <= xmax and ymin <= b.centroid_y <= ymax
                    and zmin <= b.centroid_z <= zmax):
                out.append(b)
        return out

    def query_block(self, blocks: Iterable[BlockRecord],
                    block_id: str) -> Optional[BlockRecord]:
        """按 block_id 查询几何信息。"""
        for b in blocks:
            if b.block_id == block_id:
                return b
        return None

    def grid_summary(self) -> dict:
        return {
            "nx": self.nx, "ny": self.ny, "nz": self.nz,
            "n_parent_blocks": self.nx * self.ny * self.nz,
            "origin_world": self.origin.tolist(),
            "extent": [self.config.extent_x, self.config.extent_y,
                       self.config.extent_z],
            "rotation": [self.config.rotation_azimuth,
                         self.config.rotation_dip, self.config.rotation_roll],
            "memory_estimate_bytes": self.config.estimate_memory_bytes(),
        }
