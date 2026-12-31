"""Project Service：基于 Artifact Registry 的惰性数据访问层。

- 只读：绝不修改任何历史成果文件；
- 惰性：Parquet 帧按需加载并缓存；
- 缺数据：返回 None / 空集合，由界面显示"未生成"状态。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from web_app.artifact_registry import ArtifactRegistry

ANALYTES = ["Mo", "Cu", "Re", "Au", "Ag"]


class ProjectService:
    """GeoLab 项目数据服务。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.registry = ArtifactRegistry(self.root).scan()
        self._frames: dict[str, pd.DataFrame] = {}

    # ------------------------------------------------------------- 通用
    def path_of(self, kind: str, run_id: str | None = None) -> Path | None:
        arts = self.registry.of_kind(kind)
        if not arts:
            return None
        if run_id is not None:
            for a in arts:
                if a.run_id == run_id:
                    return Path(a.path)
            return None
        return Path(arts[-1].path)

    def latest_run(self, kind: str) -> str | None:
        runs = self.registry.runs_of(kind)
        return runs[-1] if runs else None

    def has(self, phase: str) -> bool:
        return bool(self.registry.of_phase(phase))

    # ------------------------------------------------------------- 块体
    def block_runs(self) -> list[str]:
        return self.registry.runs_of("block_tables")

    def latest_block_run(self, require_mesh: bool = True) -> str | None:
        """最新的可用块体模型版本。

        模型更新若被中断（服务被关闭等），会留下只有 parquet、
        没有 block_model*.vtu 的半成品 run；把它当默认版本会让
        三维视图显示"未生成"。因此默认跳过这类不完整版本。
        """
        runs = self.block_runs()
        if not runs:
            return None
        if require_mesh:
            for rid in reversed(runs):
                if self.block_vtu_path(rid):
                    return rid
        return runs[-1]

    def blocks_frame(self, run_id: str | None = None) -> pd.DataFrame | None:
        run_id = run_id or self.latest_run("block_tables")
        if run_id is None:
            return None
        key = f"blocks:{run_id}"
        if key not in self._frames:
            p = self.path_of("block_tables", run_id)
            if p is None:
                # 找不到精确匹配则按 run 目录定位
                p = (self.root / "data" / "processed" / "block_models"
                     / run_id / "blocks.parquet")
            self._frames[key] = pd.read_parquet(p) if p.exists() else None
        return self._frames[key]

    def fractions_frame(self, run_id: str | None = None
                        ) -> pd.DataFrame | None:
        run_id = run_id or self.latest_run("block_tables")
        if run_id is None:
            return None
        p = (self.root / "data" / "processed" / "block_models" / run_id
             / "block_domain_fractions.parquet")
        key = f"fracs:{run_id}"
        if key not in self._frames:
            self._frames[key] = pd.read_parquet(p) if p.exists() else None
        return self._frames[key]

    def block_vtu_path(self, run_id: str | None = None) -> Path | None:
        # 未指定版本时优先取“最新且含 VTU 网格”的完整版本，避免半成品 run 覆盖默认版本
        if not run_id:
            run_id = self.latest_block_run(require_mesh=True)
        if run_id is None:
            return None
        d = self.root / "data" / "processed" / "block_models" / run_id
        for name in ("block_model_kriging.vtu", "block_model.vtu"):
            if (d / name).exists():
                return d / name
        return None

    def block_estimates_frame(self, run_id: str | None = None
                              ) -> pd.DataFrame | None:
        run_id = run_id or self.latest_run("block_tables")
        if run_id is None:
            return None
        d = self.root / "data" / "processed" / "block_models" / run_id
        p = d / "block_estimates.parquet"
        if not p.exists():
            p = d / "block_domain_estimates.parquet"
        key = f"best:{run_id}"
        if key not in self._frames:
            self._frames[key] = pd.read_parquet(p) if p.exists() else None
        return self._frames[key]

    # ------------------------------------------------------------- 3H
    def resource_runs(self) -> list[str]:
        return self.registry.runs_of("resource_evaluation")

    def resource_frame(self, name: str, run_id: str | None = None
                       ) -> pd.DataFrame | None:
        run_id = run_id or self.latest_run("resource_evaluation")
        if run_id is None:
            return None
        d = self.root / "data" / "processed" / "resource_evaluation" / run_id
        p = d / f"{name}.parquet"
        key = f"{name}:{run_id}"
        if key not in self._frames:
            self._frames[key] = pd.read_parquet(p) if p.exists() else None
        return self._frames[key]

    def classification_evidence(self, run_id: str | None = None
                                ) -> dict[str, Any] | None:
        run_id = run_id or self.latest_run("resource_evaluation")
        if run_id is None:
            return None
        p = (self.root / "data" / "processed" / "resource_evaluation"
             / run_id / "classification_evidence.json")
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None
        return None

    def resource_curves_dir(self, run_id: str | None = None) -> Path | None:
        run_id = run_id or self.latest_run("resource_evaluation")
        if run_id is None:
            return None
        d = self.root / "outputs" / "reports" / "resource_evaluation" / run_id
        return d if d.exists() else None

    # ------------------------------------------------------------- 3E
    def composites_frame(self) -> pd.DataFrame | None:
        p = self.path_of("composites")
        if p is None:
            return None
        if "composites" not in self._frames:
            self._frames["composites"] = pd.read_parquet(p)
        return self._frames["composites"]

    def spatial_samples_frame(self) -> pd.DataFrame | None:
        p = (self.root / "data" / "processed" / "spatial_samples")
        parqs = sorted(p.glob(str(Path("*") / "spatial_samples.parquet")))
        if not parqs:
            return None
        key = "spatial"
        if key not in self._frames:
            self._frames[key] = pd.read_parquet(parqs[-1])
        return self._frames[key]

    # ------------------------------------------------------------- 3D
    def qaqc_summary(self) -> dict[str, Any] | None:
        arts = self.registry.of_kind("qaqc_report")
        if not arts:
            return None
        p = Path(arts[-1].path)
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def drillhole_fixtures(self) -> dict[str, Path]:
        out: dict[str, Path] = {}
        for a in self.registry.of_kind("drillholes"):
            out[Path(a.path).stem] = Path(a.path)
        return out

    # ------------------------------------------------------------- 3C
    def geological_model_path(self) -> Path | None:
        p = self.path_of("geological_model")
        return Path(p) if p else None

    def geological_grid_path(self) -> Path | None:
        p = self.path_of("geological_grid")
        return Path(p) if p else None

    # --------------------------------------------- Orebit 01-Emas 验收
    def orebit_grid_path(self) -> Path | None:
        p = self.path_of("orebit_grid")
        return Path(p) if p else None

    def orebit_vein_surface_path(self) -> Path | None:
        p = self.path_of("orebit_vein_surface")
        return Path(p) if p else None

    def orebit_grade_frame(self, analyte: str) -> pd.DataFrame | None:
        """矿脉网格品位估值帧（Au/Ag），按分析元素取最新 run。"""
        key = f"orebit_grade:{analyte}"
        if key in self._frames:
            return self._frames[key]
        for a in reversed(self.registry.of_kind("orebit_grade_estimate")):
            if analyte in a.name:
                try:
                    frame = pd.read_parquet(Path(a.path))
                except Exception:
                    continue
                self._frames[key] = frame
                return frame
        return None

    def drill_version_assay_frame(self,
                                  version: str | None = None) -> pd.DataFrame | None:
        """指定/最新数据版本的原始化验长表（无组合样钻孔的回退数据源）。"""
        base = self.root / "data" / "processed" / "drillholes"
        if version:
            p = base / version / "assay.csv"
            if p.exists():
                return pd.read_csv(p)
            return None
        cands = [d / "assay.csv" for d in sorted(base.glob("*"))
                 if d.is_dir() and (d / "assay.csv").exists()]
        if not cands:
            return None
        return pd.read_csv(cands[-1])  # 最新数据版本

    # ------------------------------------------------------------- 汇总
    def project_overview(self) -> dict[str, Any]:
        """Dashboard 概览：全部真实存在的成果统计。"""
        blocks = self.blocks_frame()
        n_holes = n_samples = 0
        comp = self.composites_frame()
        if comp is not None:
            if "hole_id" in comp.columns:
                n_holes = int(comp["hole_id"].nunique())
            n_samples = int(len(comp))
        else:
            sp = self.spatial_samples_frame()
            if sp is not None:
                if "hole_id" in sp.columns:
                    n_holes = int(sp["hole_id"].nunique())
                n_samples = int(len(sp))
        est = self.block_estimates_frame()
        n_estimated_blocks = 0
        if est is not None and blocks is not None and len(blocks):
            if "estimation_status" in est.columns:
                ok = est[est["estimation_status"] == "OK"]
                if "block_id" in ok.columns:
                    n_estimated_blocks = int(ok["block_id"].nunique())
        total_tonnage = None
        res = self.resource_frame("domain_resource_summary")
        if res is not None and "total_tonnage" in res.columns:
            total_tonnage = float(res["total_tonnage"].sum())
        return {
            "project": "GeoLab",
            "phases": self.registry.summary_table(),
            "n_holes": n_holes,
            "n_samples": n_samples,
            "n_blocks": int(len(blocks)) if blocks is not None else 0,
            "n_estimated_blocks": n_estimated_blocks,
            "total_tonnage_t": total_tonnage,
            "block_runs": self.block_runs(),
            "resource_runs": self.resource_runs(),
            "variogram_artifacts": len(self.registry.of_kind("variograms")),
            "kriging_runs": self.registry.runs_of("kriging"),
            "has_geological_model": self.has("3C"),
            "has_qaqc": self.has("3D"),
        }

    def recent_runs(self, limit: int = 12) -> list[dict[str, Any]]:
        """最近运行记录（按 run_id 时间戳倒序）。"""
        rows: list[dict[str, Any]] = []
        for a in self.registry.artifacts:
            if a.run_id:
                rows.append({"run_id": a.run_id, "phase": a.phase,
                             "kind": a.kind, "name": a.name,
                             "path": a.path, "size": a.size})
        seen = set()
        uniq = []
        for r in sorted(rows, key=lambda r: r["run_id"], reverse=True):
            key = (r["run_id"], r["phase"], r["kind"])
            if key not in seen:
                seen.add(key)
                uniq.append(r)
        return uniq[:limit]
