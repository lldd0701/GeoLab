"""GeoLab — 三维离散化块体普通克里金（Phase 3G-2）。

流程（每个活跃末级块体 × 估值域 × 元素）：
1. 邻域搜索（复用 Phase 3F-2 Neighborhood Engine：椭球 + 域隔离 +
   每孔配额 + 八分区；禁止跨估值域取样品）；
2. 块体离散化（2/4/8/16 测试分辨率）；
3. OK 系统：K·λ = k₀，K 为样品间半变差（γ(0)=0 约定），
   k₀ = [γ̄(pᵢ,V), 1]，γ̄(pᵢ,V) = (1/N)Σ γ(pᵢ,uⱼ)；
4. 求解（与 Phase 3F-2 求解器一致：条件数诊断、伪逆回退、负方差容差）；
5. 块体克里金方差 σ² = λ·k₀ + μ − γ̄(V,V)，
   γ̄(V,V) = (1/N²)ΣΣ γ(uᵢ,uⱼ)（对角 γ=0，块金收敛 nugget·(1−1/N)）；
6. 混合域块体：各域独立估值后按有效体积分数合成（保留各域独立结果）。

纪律：
- 只估值 active leaf 块体，禁止父块与子块重复估值；
- Nugget 经 block_covariance 的正确公式处理，禁止把离散点对角项重复
  计入连续块体协方差；
- 未估值的属性保持 None（不预填 0）；邻域不足/奇异/失败记录状态；
- 点位克里金平均不得冒充块体克里金（本模块计算点-块与块-块平均协方差）；
- 本阶段不开发正式资源量分类。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

import numpy as np

from kriging_engine.ordinary import pairwise_anisotropic_distances
from neighborhood_engine.schemas import NeighborhoodConfig
from neighborhood_engine.search import NeighborhoodSearch
from .block_covariance import (block_self_average_variogram,
                               points_to_block_average_variogram)
from .block_support import BlockDiscretizer, SUPPORTED_RESOLUTIONS
from .schemas import (BLOCK_NO_DOMAIN, BLOCK_NOT_ESTIMATED,
                      BLOCK_PARTIAL_DOMAINS, BLOCK_UNASSIGNED, COMPOSITE_DOMAIN,
                      EST_FAILED, EST_INSUFFICIENT, EST_OK, EST_SINGULAR,
                      BlockDomainEstimate, BlockEstimate, BlockRecord)


@dataclass
class DomainBlockKrigingConfig:
    """估值域块克里金配置（已审核变异函数 + 邻域参数，禁止自动重拟合）。"""
    domain_id: str
    model: Any                              # GSTools CovModel（已审核）
    model_id: str                           # 变异函数模型 ID（全链路追溯）
    neighborhood: NeighborhoodConfig = field(
        default_factory=NeighborhoodConfig)
    discretization: int = 4                 # 该域离散分辨率（2/4/8/16 测试分辨率）


@dataclass
class BlockKrigingStats:
    n_leaves: int = 0
    n_excluded_inactive: int = 0
    n_domain_estimates: int = 0
    status_counts: dict = field(default_factory=dict)
    elapsed_sec: float = 0.0
    per_analyte: dict = field(default_factory=dict)


class BlockKrigingEngine:
    """离散化块体普通克里金引擎（多域 × 多元素）。"""

    def __init__(self, points: np.ndarray, hole_ids: Sequence[str],
                 domain_ids: Sequence[str],
                 grades_by_analyte: dict[str, np.ndarray],
                 domain_configs: dict[str, DomainBlockKrigingConfig],
                 rot: np.ndarray, origin: np.ndarray, *,
                 cond_err: float = 0.0, pseudo_inv_tol: float = 1e-10,
                 cond_number_warn: float = 1e12,
                 variance_neg_tol: float = 1e-9):
        self.points = np.asarray(points, dtype=float)
        n = self.points.shape[0]
        if self.points.ndim != 2 or self.points.shape[1] != 3:
            raise ValueError("points 须为 (N,3)")
        self.hole_ids = np.asarray(hole_ids, dtype=object)
        self.domain_ids = np.asarray(domain_ids, dtype=object)
        if len(self.hole_ids) != n or len(self.domain_ids) != n:
            raise ValueError("hole_ids/domain_ids 长度须与 points 一致")
        self.grades = {a: np.asarray(g, dtype=float)
                       for a, g in grades_by_analyte.items()}
        for a, g in self.grades.items():
            if g.shape != (n,):
                raise ValueError(f"analyte {a} 品位数组形状须为 ({n},)")
        self.domain_configs = domain_configs
        self.discretizer = BlockDiscretizer(rot, origin)
        self.cond_err = cond_err
        self.pseudo_inv_tol = pseudo_inv_tol
        self.cond_number_warn = cond_number_warn
        self.variance_neg_tol = variance_neg_tol
        # 单一邻域搜索引擎（全量样品，域隔离由搜索内部的按域 cKDTree 保证；
        # 返回索引为全量数组索引，与 Phase 3F-2 KrigingEngine 语义一致）。
        self._searcher: Optional[NeighborhoodSearch] = None
        if n > 0:
            self._searcher = NeighborhoodSearch(self.points, self.hole_ids,
                                                self.domain_ids,
                                                self._merged_neighborhood())

    def _merged_neighborhood(self) -> NeighborhoodConfig:
        """合并各域邻域配置（第一版：要求全部域配置一致，否则取保守最小）。"""
        cfgs = [c.neighborhood for c in self.domain_configs.values()]
        if not cfgs:
            return NeighborhoodConfig()
        for c in cfgs[1:]:
            if c.to_dict() != cfgs[0].to_dict():
                raise ValueError(
                    "各域邻域配置不一致：当前版本要求全部域使用同一邻域参数")
        return cfgs[0]

    # ------------------------------------------------------------ 邻域
    def search_domain(self, domain: str, centroid: np.ndarray):
        """域隔离邻域搜索（返回 NeighborhoodResult 或 None=无该域样品）。"""
        if self._searcher is None:
            return None
        res = self._searcher.search(np.asarray(centroid, dtype=float), domain)
        if res.status != "OK" or not res.indices:
            return res
        return res

    # ------------------------------------------------------------ 单域块估值
    def estimate_block_domain(self, block: BlockRecord, domain: str,
                              analyte: str, n: Optional[int] = None,
                              volume_fraction: Optional[float] = None
                              ) -> BlockDomainEstimate:
        """单个块体 × 域 × 元素的独立块克里金估值。"""
        cfg = self.domain_configs.get(domain)
        if cfg is None:
            raise KeyError(f"估值域 {domain} 无变异函数配置")
        res = n if n is not None else cfg.discretization
        if res not in SUPPORTED_RESOLUTIONS:
            raise ValueError(f"离散分辨率 {res} 不支持（{SUPPORTED_RESOLUTIONS}）")
        run_id = block.run_id or ""
        base = BlockDomainEstimate(
            block_id=block.block_id, analyte=analyte,
            estimation_domain_id=domain,
            domain_volume_fraction=(float(volume_fraction)
                                    if volume_fraction is not None else np.nan),
            discretization_resolution=res,
            estimated_grade=None, kriging_variance=None, kriging_std=None,
            neighbor_count=0, distinct_hole_count=0,
            estimation_status=EST_INSUFFICIENT,
            variogram_model_id=cfg.model_id, run_id=run_id)
        neigh = self.search_domain(domain, np.array(
            [block.centroid_x, block.centroid_y, block.centroid_z]))
        if neigh is None or neigh.status != "OK" or len(neigh.indices) < 2:
            if neigh is not None:
                base.neighbor_count = len(neigh.indices)
                base.distinct_hole_count = len(set(neigh.hole_ids))
            return base
        idx = np.asarray(neigh.indices, dtype=int)
        g = self.grades[analyte][idx]
        if not np.all(np.isfinite(g)):
            base.estimation_status = EST_FAILED
            return base
        try:
            est, var, pinv_used, cond, n_ok = self._solve_block_ok(
                cfg, neigh, idx, g, block, res)
        except np.linalg.LinAlgError:
            base.estimation_status = EST_SINGULAR
            return base
        if not np.isfinite(est) or not np.isfinite(var):
            base.estimation_status = EST_FAILED
            return base
        base.estimated_grade = est
        base.kriging_variance = var
        base.kriging_std = float(np.sqrt(max(var, 0.0)))
        base.neighbor_count = n_ok
        base.distinct_hole_count = len(set(neigh.hole_ids))
        base.estimation_status = EST_OK
        return base

    def _solve_block_ok(self, cfg, neigh, idx, g, block, res
                        ) -> tuple[float, float, bool, float, int]:
        """块 OK 系统组装与求解（内部）。

        返回 (estimate, variance, pseudo_inv_used, condition_number, n)。
        """
        model = cfg.model
        pts_world = self.discretizer.points(block, res)
        P = self.points[idx]
        d = pairwise_anisotropic_distances(model, P)
        gamma = model.variogram(d)
        np.fill_diagonal(gamma, 0.0)          # γ(0)=0 约定（与 3F-2 一致）
        n = P.shape[0]
        K = np.zeros((n + 1, n + 1))
        K[:n, :n] = gamma
        K[:n, n] = 1.0
        K[n, :n] = 1.0
        K[n, n] = 0.0
        if self.cond_err > 0:
            np.fill_diagonal(K[:n, :n],
                             np.diag(K[:n, :n]) + self.cond_err)
        # 点-块平均半变差（块金按重合点正确加权）
        k0 = np.concatenate([points_to_block_average_variogram(model, P,
                                                               pts_world),
                             [1.0]])
        cond = float(np.linalg.cond(K))
        used_pinv = False
        if cond > self.cond_number_warn or not np.isfinite(cond):
            lam = np.linalg.pinv(K, rcond=self.pseudo_inv_tol) @ k0
            used_pinv = True
        else:
            lam = np.linalg.solve(K, k0)
        w = lam[:n]
        mu = lam[n]
        estimate = float(w @ g)
        # 块克里金方差：σ² = λ·k₀ + μ − γ̄(V,V)（+ σe²·‖λ‖² 若含测量误差）
        gamma_vv = block_self_average_variogram(model, pts_world)
        variance = float(w @ k0[:n] + mu - gamma_vv)
        if self.cond_err > 0:
            variance += float(self.cond_err * (w @ w))
        if variance < 0:
            sill = float(model.var + model.nugget)
            if -variance <= self.variance_neg_tol * sill:
                variance = 0.0
            else:
                raise np.linalg.LinAlgError(
                    f"块克里金方差明显为负 ({variance:.3e})")
        return estimate, variance, used_pinv, cond, n

    # ------------------------------------------------------------ 块体合成估值
    def estimate_block(self, block: BlockRecord, fractions: dict[str, float],
                       analyte: str, n: Optional[int] = None,
                       frac_tol: float = 1e-6
                       ) -> tuple[BlockEstimate, list[BlockDomainEstimate]]:
        """单块体合成估值（混合域按有效体积分数合成，保留各域独立结果）。"""
        run_id = block.run_id or ""
        dom_records: list[BlockDomainEstimate] = []
        real = {d: v for d, v in (fractions or {}).items()
                if d not in ("UNASSIGNED", "DOMAIN_CONFLICT") and v > frac_tol}
        if not real:
            unassigned = (fractions or {}).get("UNASSIGNED", 0.0)
            status = BLOCK_UNASSIGNED if unassigned > frac_tol \
                else BLOCK_NO_DOMAIN
            est = BlockEstimate(
                block_id=block.block_id, analyte=analyte,
                estimated_grade=None, kriging_variance=None,
                kriging_std=None, neighbor_count=0, distinct_hole_count=0,
                estimation_status=status, variogram_model_id=None,
                estimation_domain_id=None, domain_fraction_used=None,
                is_composite=False, composition_note="", run_id=run_id)
            return est, dom_records
        for d in sorted(real):
            if d in self.domain_configs:
                dom_records.append(self.estimate_block_domain(
                    block, d, analyte, n=n, volume_fraction=real[d]))
            else:
                dom_records.append(BlockDomainEstimate(
                    block_id=block.block_id, analyte=analyte,
                    estimation_domain_id=d, domain_volume_fraction=real[d],
                    discretization_resolution=n or 4,
                    estimated_grade=None, kriging_variance=None,
                    kriging_std=None, neighbor_count=0,
                    distinct_hole_count=0, estimation_status="NO_MODEL",
                    variogram_model_id=None, run_id=run_id))
        ok = [r for r in dom_records if r.estimation_status == EST_OK]
        if not ok:
            first = dom_records[0].estimation_status
            est = BlockEstimate(
                block_id=block.block_id, analyte=analyte,
                estimated_grade=None, kriging_variance=None,
                kriging_std=None, neighbor_count=0, distinct_hole_count=0,
                estimation_status=(EST_INSUFFICIENT
                                   if first == EST_INSUFFICIENT
                                   else first),
                variogram_model_id=None, estimation_domain_id=None,
                domain_fraction_used=None, is_composite=False,
                composition_note="", run_id=run_id)
            return est, dom_records
        total_frac = sum(r.domain_volume_fraction for r in ok)
        w = np.array([r.domain_volume_fraction / total_frac for r in ok])
        grade = float(np.dot(w, [r.estimated_grade for r in ok]))
        # 各域估值误差近似独立：合成方差 = Σ w²·σ²_d（报告中注明近似性质）
        var = float(np.dot(w ** 2, [r.kriging_variance for r in ok]))
        composite = len(ok) > 1
        all_ok = len(ok) == len(dom_records)
        est = BlockEstimate(
            block_id=block.block_id, analyte=analyte,
            estimated_grade=grade, kriging_variance=var,
            kriging_std=float(np.sqrt(max(var, 0.0))),
            neighbor_count=sum(r.neighbor_count for r in ok),
            distinct_hole_count=sum(r.distinct_hole_count for r in ok),
            estimation_status=EST_OK if all_ok else BLOCK_PARTIAL_DOMAINS,
            variogram_model_id=(",".join(r.variogram_model_id for r in ok)
                                if composite
                                else ok[0].variogram_model_id),
            estimation_domain_id=(COMPOSITE_DOMAIN if composite
                                  else ok[0].estimation_domain_id),
            domain_fraction_used=float(total_frac),
            is_composite=composite,
            composition_note=(
                "混合域合成：按各域有效体积分数加权；合成方差按各域估值"
                "误差相互独立近似 Σw²σ²_d" if composite else "单域估值"),
            run_id=run_id)
        return est, dom_records

    # ------------------------------------------------------------ 批量估值
    def estimate_many(self, blocks: Sequence[BlockRecord],
                      fractions_by_block: dict[str, dict[str, float]],
                      analytes: Sequence[str], n: int = 4,
                      chunk_size: int = 50,
                      progress_every: Optional[int] = 500
                      ) -> tuple[dict[tuple[str, str], BlockEstimate],
                                 list[BlockDomainEstimate], BlockKrigingStats]:
        """批量估值：只处理 active leaf 块体（禁止父块与子块重复估值）。"""
        stats = BlockKrigingStats()
        leaves = [b for b in blocks if b.is_active and b.is_leaf]
        stats.n_excluded_inactive = len(blocks) - len(leaves)
        stats.n_leaves = len(leaves)
        estimates: dict[tuple[str, str], BlockEstimate] = {}
        dom_records: list[BlockDomainEstimate] = []
        t0 = time.perf_counter()
        done = 0
        for start in range(0, len(leaves), chunk_size):
            chunk = leaves[start:start + chunk_size]
            for b in chunk:
                fracs = fractions_by_block.get(b.block_id, {})
                for a in analytes:
                    est, recs = self.estimate_block(b, fracs, a, n=n)
                    estimates[(b.block_id, a)] = est
                    dom_records.extend(recs)
                    key = (a, est.estimation_status)
                    stats.per_analyte.setdefault(a, {}).setdefault(
                        est.estimation_status, 0)
                    stats.per_analyte[a][est.estimation_status] += 1
                done += 1
                if progress_every and done % progress_every == 0:
                    print(f"[block-kriging] {done}/{len(leaves)} leaves ...")
        stats.n_domain_estimates = len(dom_records)
        for a in analytes:
            stats.status_counts[a] = stats.per_analyte.get(a, {})
        stats.elapsed_sec = round(time.perf_counter() - t0, 3)
        return estimates, dom_records, stats


def attach_estimate_to_block(block: BlockRecord, est: BlockEstimate) -> None:
    """把合成估值写回块记录（供 VTU/可视化，坐标字段不受影响）。"""
    block.analyte = est.analyte
    block.estimated_grade = est.estimated_grade
    block.kriging_variance = est.kriging_variance
    block.kriging_std = est.kriging_std
    block.neighbor_count = est.neighbor_count
    block.distinct_hole_count = est.distinct_hole_count
    block.estimation_status = est.estimation_status
    block.variogram_model_id = est.variogram_model_id
    block.estimation_domain_id = est.estimation_domain_id
