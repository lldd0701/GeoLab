"""Artifact Registry：自动扫描 GeoLab 已有运行记录与成果文件。

只做文件系统扫描与轻量元数据读取（不加载 Parquet 内容），
为各阶段成果建立统一登记表。扫描不到的数据在界面显示"未生成"，
绝不凭空创建数据。

阶段-成果映射：
- 3C   地质模型（GemPy 序列化模型 + lith_block VTI + 渲染图）
- 3D   钻孔数据（合成 fixtures + QA/QC 报告）
- 3E   组合样 / 矿化域 / 品位统计
- 3F-1 变异函数 / 空间统计 / 去丛集
- 3F-2 克里金预测 / 交叉验证
- 3G-1 块体模型（几何 + 域编码）
- 3G-2 块体克里金（估值 VTU + 估值表）
- 3H   资源评价（密度 / 吨位 / 金属量 / 边界品位 / 分类证据）
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PHASE_LABELS = {
    "3C": "Phase 3C 地质建模",
    "3D": "Phase 3D 钻孔数据与 QA/QC",
    "3E": "Phase 3E 组合样与矿化域",
    "3F-1": "Phase 3F-1 空间统计与变异函数",
    "3F-2": "Phase 3F-2 普通克里金与验证",
    "3G-1": "Phase 3G-1 块体模型几何",
    "3G-2": "Phase 3G-2 块体克里金",
    "3H": "Phase 3H 资源评价",
    "E01": "Phase 5 数据集验收 (Orebit 01-Emas)",
}


@dataclass
class Artifact:
    """一个已登记的成果文件。"""

    phase: str                 # "3C" .. "3H"
    kind: str                  # geological_model / block_model / ...
    name: str                  # 人类可读名称
    path: str                  # 绝对路径（纯字符串，便于序列化）
    fmt: str                   # 文件格式（parquet/vtu/vti/gempy/json/csv/png/md）
    run_id: str | None = None  # 所属运行（无则 None）
    size: int = 0              # 字节数
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "kind": self.kind,
            "name": self.name,
            "path": self.path,
            "format": self.fmt,
            "run_id": self.run_id,
            "size": self.size,
            "summary": self.summary,
        }


def _run_id_from_path(path: Path) -> str | None:
    """从目录名提取 run_id（形如 G2-20261214-170320-5a69f8）。"""
    for part in path.parts:
        if "-" in part and part[0].isalpha():
            seg = part.split("-")
            if len(seg) >= 3 and seg[1].isdigit() and len(seg[1]) == 8:
                return part
    return None


def _small_json_summary(path: Path, keys: list[str], limit: int = 12
                        ) -> dict[str, Any]:
    """读取 JSON 的一小部分键作为摘要（文件缺失/损坏时返回空 dict）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in keys if k in data and not isinstance(data[k], (list, dict)) or (k in data and len(str(data[k])) < 200)}


class ArtifactRegistry:
    """项目成果登记表：scan() 一次扫描，按 phase 分组查询。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.artifacts: list[Artifact] = []
        self.by_phase: dict[str, list[Artifact]] = {}
        self.scan_errors: list[str] = []

    # ------------------------------------------------------------------ scan
    def scan(self) -> "ArtifactRegistry":
        self.artifacts = []
        self.by_phase = {}
        self.scan_errors = []
        self._scan_3c()
        self._scan_3d()
        self._scan_3e()
        self._scan_3f1()
        self._scan_3f2()
        self._scan_3g()
        self._scan_3h()
        self._scan_orebit01()
        self._scan_reports()
        for a in self.artifacts:
            self.by_phase.setdefault(a.phase, []).append(a)
        for lst in self.by_phase.values():
            lst.sort(key=lambda a: (a.kind, a.path))
        return self

    def _add(self, phase: str, kind: str, name: str, path: Path, fmt: str,
             run_id: str | None = None, summary: dict[str, Any] | None = None
             ) -> None:
        if not path.exists():
            return
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        self.artifacts.append(Artifact(
            phase=phase, kind=kind, name=name, path=str(path), fmt=fmt,
            run_id=run_id or _run_id_from_path(path), size=size,
            summary=summary or {}))

    # ------------------------------------------------------------- 3C 地质
    def _scan_3c(self) -> None:
        d = self.root / "outputs" / "models" / "phase3c_demo"
        for f, kind, name in [
            ("phase3c_demo.gempy", "geological_model", "GemPy 序列化模型"),
            ("lith_block.vti", "geological_grid", "岩性块网格 (VTI)"),
        ]:
            self._add("3C", kind, name, d / f, f.rsplit(".", 1)[-1],
                      run_id="phase3c_demo")
        for png in (self.root / "outputs" / "renders").glob("phase3c_*.png"):
            self._add("3C", "render", png.stem, png, "png",
                      run_id="phase3c_demo")

    # ------------------------------------------------------------- 3D 钻孔
    def _scan_3d(self) -> None:
        fx = self.root / "tests" / "fixtures"
        for f, name in [
            ("collar_good.csv", "孔口表（合成夹具）"),
            ("survey_good.csv", "测斜表（合成夹具）"),
            ("assay_good.csv", "化验表（合成夹具）"),
            ("assay_multielement.csv", "多元素化验表（合成夹具）"),
            ("lithology_good.csv", "岩性编录（合成夹具）"),
        ]:
            self._add("3D", "drillholes", name, fx / f, "csv",
                      run_id="fixtures", summary={"synthetic": True})
        for qc in (self.root / "outputs" / "reports" / "qaqc").glob(
                str(Path("*") / "qaqc_results.json")):
            self._add("3D", "qaqc_report", "QA/QC 报告", qc, "json",
                      summary=_small_json_summary(qc, ["run_id", "summary"]))
        for png in (self.root / "outputs" / "renders").glob("phase3d_*.png"):
            self._add("3D", "render", png.stem, png, "png")

    # ------------------------------------------------------- 3E 组合样/域
    def _scan_3e(self) -> None:
        for c in (self.root / "data" / "processed" / "composites").glob(
                str(Path("*") / "composites.parquet")):
            self._add("3E", "composites", "组合样表", c, "parquet")
        for d in (self.root / "data" / "processed" / "domains").glob(
                str(Path("*") / "*.json")):
            self._add("3E", "domains", d.stem, d, "json")
        for s in (self.root / "outputs" / "reports" / "grade_statistics").glob(
                str(Path("*") / "statistics.json")):
            self._add("3E", "grade_statistics", "品位统计", s, "json",
                      summary=_small_json_summary(s, ["run_id"]))

    # ------------------------------------------------------------- 3F-1
    def _scan_3f1(self) -> None:
        for p in (self.root / "outputs" / "models" / "variograms").rglob("*"):
            if p.is_file() and p.suffix in (".csv", ".parquet", ".json"):
                self._add("3F-1", "variograms", p.stem, p, p.suffix.lstrip("."))
        for s in (self.root / "outputs" / "reports" / "geostatistics").glob(
                str(Path("*") / "spatial_statistics.json")):
            self._add("3F-1", "spatial_statistics", "空间统计", s, "json")
        for s in (self.root / "outputs" / "reports" / "declustering").glob(
                str(Path("*") / "declustering_report.json")):
            self._add("3F-1", "declustering", "去丛集报告", s, "json")

    # ------------------------------------------------------------- 3F-2
    def _scan_3f2(self) -> None:
        for p in (self.root / "outputs" / "models" / "kriging").glob(
                str(Path("*") / "*.parquet")):
            self._add("3F-2", "kriging", p.stem, p, "parquet")
        for s in (self.root / "outputs" / "reports" / "cross_validation").glob(
                str(Path("*") / "cv_summary.json")):
            self._add("3F-2", "cross_validation", "交叉验证汇总", s, "json")

    # ------------------------------------------------------------- 3G 块体
    def _scan_3g(self) -> None:
        bm = self.root / "data" / "processed" / "block_models"
        for run_dir in sorted(bm.glob("*")):
            if not run_dir.is_dir():
                continue
            has_krig = (run_dir / "block_model_kriging.vtu").exists()
            phase = "3G-2" if has_krig else "3G-1"
            vtu = run_dir / ("block_model_kriging.vtu" if has_krig
                             else "block_model.vtu")
            self._add(phase, "block_model", "块体网格 (VTU)", vtu, "vtu")
            for f in ("blocks.parquet", "block_domain_fractions.parquet",
                      "block_estimates.parquet",
                      "block_domain_estimates.parquet",
                      "block_model_metadata.parquet"):
                p = run_dir / f
                if p.exists():
                    self._add(phase, "block_tables", f.removesuffix(".parquet"),
                              p, "parquet")
        for m in (self.root / "outputs" / "reports" / "block_model").glob(
                str(Path("*") / "block_kriging_metadata.json")):
            self._add("3G-2", "block_metadata", "块体克里金元数据", m, "json")
        for m in (self.root / "outputs" / "reports" / "block_model").glob(
                str(Path("*") / "block_model_metadata.json")):
            self._add("3G-1", "block_metadata", "块体模型元数据", m, "json")

    # ------------------------------------------------------------- 3H 资源
    def _scan_3h(self) -> None:
        re_dir = self.root / "data" / "processed" / "resource_evaluation"
        for p in re_dir.glob(str(Path("*") / "*.parquet")):
            self._add("3H", "resource_evaluation", p.stem, p, "parquet")
        for p in re_dir.glob(str(Path("*") / "classification_evidence.json")):
            self._add("3H", "classification_evidence", "资源分类证据", p, "json")
        for p in (self.root / "data" / "processed" / "density").glob(
                str(Path("*") / "density_samples.parquet")):
            self._add("3H", "density_samples", "密度样品表", p, "parquet")
        for m in (self.root / "outputs" / "reports" / "resource_evaluation").glob(
                str(Path("*") / "resource_evaluation_metadata.json")):
            self._add("3H", "resource_metadata", "资源评价元数据", m, "json")
        for png in (self.root / "outputs" / "reports" / "resource_evaluation").glob(
                str(Path("*") / "cutoff_curves_*.png")):
            self._add("3H", "cutoff_curves", png.stem, png, "png")

    # ------------------------------------------- Orebit 01-Emas 验收
    def _scan_orebit01(self) -> None:
        """Phase 5 数据集验收成果（outputs/models|reports|renders/orebit01/）。"""
        base = self.root / "outputs"
        files = {
            "orebit01_grid_classes.vti": ("orebit_grid",
                                          "验收网格 (岩性/蚀变 VTI)"),
            "vein_centerline_surface.vtp": ("orebit_vein_surface",
                                            "矿脉中线面 (VTP)"),
            "vein_grid_estimate_Au.parquet": ("orebit_grade_estimate",
                                              "矿脉 Au 品位估值"),
            "vein_grid_estimate_Ag.parquet": ("orebit_grade_estimate",
                                              "矿脉 Ag 品位估值"),
            "vein_composites_Au.parquet": ("orebit_composites",
                                           "矿脉组合样 Au"),
            "vein_composites_Ag.parquet": ("orebit_composites",
                                           "矿脉组合样 Ag"),
            "cv_loocv_au_records.parquet": ("orebit_cv_records",
                                            "留一交叉验证记录"),
            "cv_loho_au_records.parquet": ("orebit_cv_records",
                                           "留孔交叉验证记录"),
        }
        for run_dir in sorted((base / "models" / "orebit01").glob("*")):
            if not run_dir.is_dir():
                continue
            for f, (kind, name) in files.items():
                self._add("E01", kind, name, run_dir / f,
                          f.rsplit(".", 1)[-1])
        for png in sorted((base / "renders" / "orebit01").glob(
                str(Path("*") / "*.png"))):
            self._add("E01", "render", png.stem, png, "png")
        for md in sorted((base / "reports" / "orebit01").glob(
                str(Path("*") / "acceptance_report.md"))):
            self._add("E01", "orebit_acceptance_report", "验收报告", md, "md")
        for m in sorted((base / "reports" / "orebit01").glob(
                str(Path("*") / "run_meta.json"))):
            self._add("E01", "orebit_run_meta", "运行元数据", m, "json")

    # ------------------------------------------------------------- 报告
    def _scan_reports(self) -> None:
        for md in (self.root / "outputs" / "reports").glob("phase3*_report*.md"):
            self._add(md.stem.split("_")[0].upper().replace("PHASE3", "3"),
                      "report", md.stem, md, "md")

    # ------------------------------------------------------------- 查询
    def of_phase(self, phase: str) -> list[Artifact]:
        return self.by_phase.get(phase, [])

    def of_kind(self, kind: str) -> list[Artifact]:
        return [a for a in self.artifacts if a.kind == kind]

    def runs_of(self, kind: str) -> list[str]:
        """某类成果的全部 run_id（去重、保持扫描顺序）。"""
        seen: list[str] = []
        for a in self.artifacts:
            if a.kind == kind and a.run_id and a.run_id not in seen:
                seen.append(a.run_id)
        return seen

    def latest(self, kind: str) -> Artifact | None:
        arts = self.of_kind(kind)
        return arts[-1] if arts else None

    def summary_table(self) -> list[dict[str, Any]]:
        """Dashboard 用：每阶段有多少成果。"""
        rows = []
        for phase in PHASE_LABELS:
            arts = self.of_phase(phase)
            kinds = sorted({a.kind for a in arts})
            rows.append({
                "phase": phase,
                "label": PHASE_LABELS[phase],
                "n_artifacts": len(arts),
                "kinds": ", ".join(kinds),
                "available": len(arts) > 0,
            })
        return rows
