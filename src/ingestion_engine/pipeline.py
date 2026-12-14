"""GeoLab — 数据接入管线（Phase 4.2）。

文件进入 data/incoming（上传或文件夹监控）后的自动处理链：
    1. 文件识别（detection.detect_file_type）
    2. 字段标准化（data_engine.readers + 列映射）
    3. QA/QC（复用 qaqc_engine.run_qaqc，不重写规则）
    4. 钻孔轨迹重建（复用 drillhole_engine.build_trajectory）
    5. 新旧数据差异比较（与当前项目数据版本逐孔对比）
    6. 生成导入报告（Markdown + JSON，outputs/reports/ingestion/<batch>）

人工审核通过后才合并进项目数据版本：
    data/processed/drillholes/<batch_id>/（每张表一个标准化 CSV +
    version_meta.json），历史版本不覆盖。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pandas as pd  # noqa: E402

from data_engine.provenance import file_manifest, new_run_id  # noqa: E402
from data_engine.readers import (  # noqa: E402
    read_assay_csv,
    read_collar_csv,
    read_density_csv,
    read_lithology_csv,
    read_structure_csv,
    read_survey_csv,
)
from qaqc_engine.runner import run_qaqc  # noqa: E402

from .detection import detect  # noqa: E402
from .registry import IngestionRegistry  # noqa: E402
from .schemas import BatchRecord, FileRecord, now_iso  # noqa: E402

READERS = {
    "collar": read_collar_csv,
    "survey": read_survey_csv,
    "lithology": read_lithology_csv,
    "assay": read_assay_csv,
    "structure": read_structure_csv,
    "density": read_density_csv,
}

# 数据版本存储用的标准列（不含 raw 原始字典）
STD_COLUMNS: dict[str, list[str]] = {
    "collar": ["hole_id", "x", "y", "z", "total_depth", "coordinate_crs",
               "elevation_datum"],
    "survey": ["hole_id", "md", "azimuth", "inclination",
               "inclination_convention", "azimuth_reference"],
    "lithology": ["hole_id", "from_depth", "to_depth", "lithology_code",
                  "lithology_description"],
    "assay": ["hole_id", "sample_id", "from_depth", "to_depth", "analyte",
              "value", "unit", "detection_limit", "below_detection",
              "laboratory", "batch_id"],
    "structure": ["hole_id", "md", "structure_type", "dip", "dip_direction",
                  "measurement_method"],
    "density": ["hole_id", "sample_id", "from_depth", "to_depth", "density",
                "density_unit", "measurement_method"],
}

BASELINE_VERSION = "BASELINE-FIXTURES"


# --------------------------------------------------------------- 读取解析
def read_table(path: str | Path, file_type: str
               ) -> tuple[list[Any], list[dict[str, Any]], dict[str, str]]:
    """按识别出的类型读取并标准化一个 CSV。

    返回 (标准行列表, 解析失败记录, colmap)。
    """
    ftype, colmap, _header = detect(path)
    ftype = ftype or file_type
    reader = READERS[ftype]
    rows, errs = reader(path, colmap=colmap)
    return rows, errs, colmap


def rows_to_frame(rows: list[Any], file_type: str) -> pd.DataFrame:
    cols = STD_COLUMNS[file_type]
    return pd.DataFrame([{c: getattr(r, c) for c in cols} for r in rows],
                        columns=cols)


# --------------------------------------------------------------- 基线数据
def baseline_tables(root: str | Path) -> dict[str, pd.DataFrame]:
    """当前项目已有数据（导入前的基线）：tests/fixtures 合成钻孔。

    结构表与密度表在基线中不存在（空表）；fixtures 缺失时返回空表
    （临时项目 / 测试场景）。
    """
    fix = Path(root) / "tests" / "fixtures"
    out: dict[str, pd.DataFrame] = {}
    sources = [
        ("collar", fix / "collar_good.csv", read_collar_csv),
        ("survey", fix / "survey_good.csv", read_survey_csv),
        ("lithology", fix / "lithology_good.csv", read_lithology_csv),
        ("assay", fix / "assay_multielement.csv", read_assay_csv),
    ]
    for ftype, p, reader in sources:
        if p.exists():
            rows, _errs = reader(p)
            out[ftype] = rows_to_frame(rows, ftype)
        else:
            out[ftype] = pd.DataFrame(columns=STD_COLUMNS[ftype])
    for ftype in ("structure", "density"):
        out[ftype] = pd.DataFrame(columns=STD_COLUMNS[ftype])
    return out


def load_version_tables(root: str | Path,
                        version_run_id: str) -> dict[str, pd.DataFrame]:
    """读取某一数据版本的标准化表；BASELINE 时返回 fixtures 基线。"""
    if version_run_id in (BASELINE_VERSION, ""):
        return baseline_tables(root)
    base = Path(root) / "data" / "processed" / "drillholes" / version_run_id
    out: dict[str, pd.DataFrame] = {}
    for ftype, cols in STD_COLUMNS.items():
        p = base / f"{ftype}.csv"
        if p.exists():
            try:
                out[ftype] = pd.read_csv(p, dtype={"hole_id": str})
            except pd.errors.EmptyDataError:
                # 0 字节文件（历史空表）按空表处理
                out[ftype] = pd.DataFrame(columns=cols)
        else:
            out[ftype] = pd.DataFrame(columns=cols)
    return out


# --------------------------------------------------------------- 差异比较
def compute_diff(root: str | Path,
                 new_tables: dict[str, pd.DataFrame],
                 version_run_id: Optional[str] = None
                 ) -> dict[str, Any]:
    """新数据与当前项目数据版本逐孔比较。"""
    prev = load_version_tables(root, version_run_id or BASELINE_VERSION)
    new_holes: set[str] = set()
    for t in new_tables.values():
        if len(t) and "hole_id" in t.columns:
            new_holes |= set(t["hole_id"].astype(str))
    prev_holes: set[str] = set()
    for t in prev.values():
        if len(t) and "hole_id" in t.columns:
            prev_holes |= set(t["hole_id"].astype(str))

    added = sorted(new_holes - prev_holes)
    unchanged = sorted(new_holes & prev_holes)
    changed: list[str] = []
    for h in sorted(new_holes & prev_holes):
        is_changed = False
        if "collar" in new_tables and len(new_tables["collar"]):
            nc = new_tables["collar"]
            nc = nc[nc["hole_id"].astype(str) == h]
            if len(nc):
                pc = prev["collar"][prev["collar"].astype(str)["hole_id"] == h]
                if len(pc):
                    a = nc.iloc[0][["x", "y", "z", "total_depth"]]
                    b = pc.iloc[0][["x", "y", "z", "total_depth"]]
                    if not all(abs(float(a[k]) - float(b[k])) < 1e-6
                               for k in a.index):
                        is_changed = True
        for ftype in ("survey", "lithology", "assay", "structure", "density"):
            n = new_tables[ftype]
            p = prev[ftype]
            if not len(n) or "hole_id" not in n.columns:
                continue
            n_rows = int((n["hole_id"].astype(str) == h).sum())
            p_rows = int((p["hole_id"].astype(str) == h).sum()) if len(p) else 0
            if n_rows != p_rows:
                is_changed = True
        if is_changed:
            changed.append(h)
        else:
            unchanged.append(h)

    per_table: dict[str, dict[str, Any]] = {}
    for ftype in STD_COLUMNS:
        n = new_tables[ftype]
        per_table[ftype] = {
            "n_rows": int(len(n)),
            "n_holes": int(n["hole_id"].nunique()) if len(n) else 0,
        }
    return {
        "compared_against": version_run_id or BASELINE_VERSION,
        "new_holes": added,
        "updated_holes": changed,
        "unchanged_holes": unchanged,
        "n_prev_holes": len(prev_holes),
        "n_new_total_holes": len(prev_holes | new_holes),
        "per_table": per_table,
    }


# --------------------------------------------------------------- 导入报告
def _report_markdown(batch: BatchRecord) -> str:
    lines = [
        "# GeoLab — 数据导入报告",
        "",
        f"- 批次: `{batch.batch_id}`",
        f"- 时间: {batch.created_at}",
        f"- 状态: **{batch.status}**",
        f"- 文件数: {len(batch.files)} / 钻孔数: "
        f"{len({h for f in batch.files for h in f.holes})}",
        "",
        "## 文件清单（SHA-256）",
        "",
        "| 文件 | 类型 | 钻孔 | 行数 | 解析失败 | SHA-256 |",
        "|---|---|---|---|---|---|",
    ]
    for f in batch.files:
        lines.append(
            f"| {f.file_name} | {f.file_type or '未识别'} | "
            f"{','.join(f.holes) or '-'} | "
            f"{sum(f.row_counts.values())} | {f.parse_errors} | "
            f"`{f.sha256[:12]}…` |")
    lines += ["", "## QA/QC 结论", ""]
    q = batch.qaqc or {}
    if q:
        c = q.get("counts", {})
        lines.append(f"- ERROR {c.get('ERROR', 0)} / WARNING "
                     f"{c.get('WARNING', 0)} / INFO {c.get('INFO', 0)}"
                     f"（阻断: {q.get('blocked')}）")
        for f in (q.get("findings") or [])[:30]:
            lines.append(f"- [{f['severity']}] {f['rule_id']} "
                         f"{f.get('hole_id', '')}: {f['message'][:120]}")
    else:
        lines.append("（无）")
    lines += ["", "## 新旧数据差异（对比 "
              f"`{batch.diff.get('compared_against', '')}`）", ""]
    d = batch.diff or {}
    lines.append(f"- 新增钻孔: {', '.join(d.get('new_holes', [])) or '无'}")
    lines.append(f"- 数据变更钻孔: {', '.join(d.get('updated_holes', [])) or '无'}")
    lines.append(f"- 未变化钻孔: "
                 f"{len(d.get('unchanged_holes', []))} 个")
    lines.append(f"- 对比后项目钻孔总数: {d.get('n_new_total_holes', '?')}")
    lines += ["", "## 说明", "",
              "数据来源为人工构造的合成钻孔数据，仅用于工作流演示，",
              "不得作为真实矿床数据使用。", ""]
    return "\n".join(lines)


def write_report(root: str | Path, batch: BatchRecord) -> str:
    out = Path(root) / "outputs" / "reports" / "ingestion" / batch.batch_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "import_report.md").write_text(_report_markdown(batch),
                                          encoding="utf-8")
    (out / "batch_state.json").write_text(
        json.dumps(batch.to_dict(), ensure_ascii=False, indent=2,
                   default=str), encoding="utf-8")
    return str(out / "import_report.md")


# --------------------------------------------------------------- 批次处理
def process_batch(root: str | Path, files: list[Path],
                  registry: IngestionRegistry) -> Optional[BatchRecord]:
    """处理一批新文件：识别 → 标准化 → QA/QC → 差异 → 报告。

    返回批次记录（已持久化）；无新文件时返回 None。
    单个文件失败不阻断整批：记录为 FAILED，其余继续。
    """
    files = [Path(f) for f in files if Path(f).suffix.lower() == ".csv"]
    if not files:
        return None

    root = Path(root)
    batch = BatchRecord(
        batch_id=new_run_id("ING"),
        status="VALIDATING",
        created_at=now_iso(),
        updated_at=now_iso(),
    )

    parsed_dir = (root / "data" / "processed" / "ingestion"
                  / batch.batch_id / "parsed")
    parsed_dir.mkdir(parents=True, exist_ok=True)
    batch.parsed_dir = str(parsed_dir)

    merged: dict[str, list[Any]] = {t: [] for t in READERS}
    parse_errors: list[dict[str, Any]] = []
    manifest: list[dict[str, Any]] = []

    for p in sorted(files, key=lambda x: x.name):
        sha = ""
        try:
            sha = _sha256(p)
        except OSError:
            pass
        rec = FileRecord(
            batch_id=batch.batch_id, file_name=p.name, path=str(p),
            sha256=sha, size_bytes=p.stat().st_size if p.exists() else 0,
            status="VALIDATING",
        )
        batch.files.append(rec)

        # SHA-256 去重
        if sha and registry.seen_sha(sha):
            prev = registry.seen_sha(sha)
            rec.status = "DETECTED"
            rec.duplicate_of = prev.get("file_name", "")
            rec.note = f"重复文件（与 {rec.duplicate_of} 内容一致），跳过导入"
            continue

        # 文件识别
        ftype, colmap, _header = detect(p)
        if not ftype:
            rec.status = "FAILED"
            rec.note = "无法识别文件类型（必填字段缺失或列名不匹配）"
            continue
        rec.file_type = ftype

        # 字段标准化 + 读取
        try:
            rows, errs = READERS[ftype](p, colmap=colmap)
        except Exception as exc:  # noqa: BLE001
            rec.status = "FAILED"
            rec.note = f"解析异常: {type(exc).__name__}: {exc}"
            continue
        rec.row_counts = {ftype: len(rows)}
        rec.parse_errors = len(errs)
        rec.holes = sorted({str(r.hole_id) for r in rows if getattr(r, "hole_id", "")})
        if not rows:
            rec.status = "FAILED"
            rec.note = "无有效数据行"
            continue
        merged[ftype].extend(rows)
        parse_errors.extend(errs)
        manifest.append({"path": str(p), "sha256": sha,
                         "size_bytes": rec.size_bytes})

    # QA/QC（复用 3D 阶段规则）
    qaqc = run_qaqc(
        collars=merged["collar"], surveys=merged["survey"],
        lithologies=merged["lithology"], assays=merged["assay"],
        structures=merged["structure"], densities=merged["density"],
        assay_parse_errors=parse_errors,
        source_manifest=manifest,
        parameters={"batch_id": batch.batch_id,
                    "files": [f.file_name for f in batch.files]},
        run_id=new_run_id("QC"),
    )
    batch.qaqc = qaqc.to_dict()

    # 标准化表落盘（供审核与入库复用）
    tables: dict[str, pd.DataFrame] = {}
    for ftype in READERS:
        tables[ftype] = rows_to_frame(merged[ftype], ftype)
        if len(tables[ftype]):
            tables[ftype].to_csv(parsed_dir / f"{ftype}.csv", index=False,
                                 encoding="utf-8-sig")

    # 差异比较（对当前项目数据版本）
    current = registry.current_version()
    batch.diff = compute_diff(root, tables,
                              current["run_id"] if current else None)

    # 状态判定
    any_failed = any(f.status == "FAILED" for f in batch.files)
    all_dup = bool(batch.files) and all(
        f.duplicate_of for f in batch.files)
    if all_dup:
        # 纯去重命中：没有可审核的新数据，批次停留在 DETECTED 并归档
        batch.status = "DETECTED"
    elif any_failed and all(f.status in ("FAILED", "DETECTED")
                            for f in batch.files):
        batch.status = "FAILED"
    elif qaqc.blocked:
        batch.status = "FAILED"
    else:
        batch.status = "REVIEW_REQUIRED"
    batch.updated_at = now_iso()
    batch.report_path = write_report(root, batch)

    # 只有进入审核队列的批次才登记 SHA-256：失败批次的数据从未进入
    # 项目版本，修正后重交（部分文件未变）不应被去重拦截。
    if batch.status == "REVIEW_REQUIRED":
        for f in batch.files:
            if f.sha256 and f.duplicate_of is None and f.status != "FAILED":
                registry.mark_sha(f.sha256, batch.batch_id, f.file_name)
    registry.add_batch(batch)

    # 文件立即归档（原始文件入 incoming/processed|failed/<batch>/），
    # 解析后的标准化表保留在 parsed/ 供审核与入库使用，
    # 避免监控器对同一文件重复生成批次。
    if batch.status == "FAILED" or all_dup:
        _archive_files(root, batch, "processed" if all_dup else "failed")
    elif batch.status == "REVIEW_REQUIRED":
        _archive_files(root, batch, "processed")
    return batch


def _sha256(path: Path) -> str:
    from data_engine.provenance import sha256_file
    return sha256_file(path)


# --------------------------------------------------------------- 审核入库
def _merge_version(root: Path, prev: dict[str, pd.DataFrame],
                   new_tables: dict[str, pd.DataFrame],
                   new_holes: set[str]) -> dict[str, pd.DataFrame]:
    """合并数据版本：新批次的钻孔替换旧数据，其余钻孔原样保留。"""
    out: dict[str, pd.DataFrame] = {}
    for ftype, cols in STD_COLUMNS.items():
        parts = []
        if len(prev[ftype]):
            kept = prev[ftype][~prev[ftype]["hole_id"].astype(str)
                               .isin(new_holes)]
            parts.append(kept)
        if len(new_tables[ftype]):
            parts.append(new_tables[ftype])
        if parts:
            out[ftype] = pd.concat(parts, ignore_index=True)
        else:
            out[ftype] = pd.DataFrame(columns=cols)
    return out


def approve_batch(root: str | Path, registry: IngestionRegistry,
                  batch_id: str, reviewer: str = "web-user",
                  note: str = "") -> dict[str, Any]:
    """人工审核通过 → 合并进新数据版本并标记 COMPLETED。"""
    batch = registry.get_batch(batch_id)
    if batch is None:
        return {"status": "error", "error": f"批次不存在: {batch_id}"}
    if batch.status != "REVIEW_REQUIRED":
        return {"status": "error",
                "error": f"批次 {batch_id} 状态为 {batch.status}，"
                         f"仅 REVIEW_REQUIRED 可审核通过"}
    root = Path(root)
    tables: dict[str, pd.DataFrame] = {}
    parsed = Path(batch.parsed_dir)
    for ftype in READERS:
        p = parsed / f"{ftype}.csv"
        tables[ftype] = (pd.read_csv(p, dtype={"hole_id": str})
                         if p.exists()
                         else pd.DataFrame(columns=STD_COLUMNS[ftype]))
    new_holes: set[str] = set()
    for t in tables.values():
        if len(t) and "hole_id" in t.columns:
            new_holes |= set(t["hole_id"].astype(str))

    current = registry.current_version()
    prev = load_version_tables(root,
                               current["run_id"] if current else BASELINE_VERSION)
    merged = _merge_version(root, prev, tables, new_holes)

    version_dir = root / "data" / "processed" / "drillholes" / batch_id
    version_dir.mkdir(parents=True, exist_ok=True)
    for ftype in READERS:
        if len(merged[ftype]):
            merged[ftype].to_csv(version_dir / f"{ftype}.csv", index=False,
                                 encoding="utf-8-sig")
    meta = {
        "run_id": batch_id,
        "parent_version": current["run_id"] if current else BASELINE_VERSION,
        "batch_id": batch_id,
        "created_at": now_iso(),
        "reviewer": reviewer,
        "review_note": note,
        "n_holes": len(new_holes | {h for t in prev.values()
                                    if len(t) and "hole_id" in t.columns
                                    for h in t["hole_id"].astype(str)}),
        "new_holes": sorted(new_holes - {h for t in prev.values()
                                         if len(t) and "hole_id" in t.columns
                                         for h in t["hole_id"].astype(str)}),
        "tables": {t: int(len(merged[t])) for t in READERS},
        "synthetic": True,
    }
    (version_dir / "version_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    registry.register_version(meta)

    batch.status = "COMPLETED"
    batch.data_version = batch_id
    batch.reviewer = reviewer
    batch.review_note = note
    batch.approved_at = now_iso()
    batch.updated_at = now_iso()
    batch.report_path = write_report(root, batch)
    registry.update_batch(batch)
    _archive_files(root, batch, "processed")
    return {"status": "ok", "batch_id": batch_id, "data_version": batch_id,
            "meta": meta}


def reject_batch(root: str | Path, registry: IngestionRegistry,
                 batch_id: str, reason: str = "") -> dict[str, Any]:
    """人工审核驳回 → REJECTED，原文件归档到 rejected/。"""
    batch = registry.get_batch(batch_id)
    if batch is None:
        return {"status": "error", "error": f"批次不存在: {batch_id}"}
    if batch.status != "REVIEW_REQUIRED":
        return {"status": "error",
                "error": f"批次 {batch_id} 状态为 {batch.status}"}
    batch.status = "REJECTED"
    batch.reviewer = "web-user"
    batch.review_note = reason or "人工驳回"
    batch.updated_at = now_iso()
    batch.report_path = write_report(root, batch)
    registry.update_batch(batch)
    _archive_files(root, batch, "rejected")
    return {"status": "ok", "batch_id": batch_id, "state": "REJECTED"}


def _archive_files(root: Path, batch: BatchRecord, sub: str,
                   only: Optional[list[FileRecord]] = None) -> None:
    """把批次原始文件从 data/incoming 移到归档目录，避免重复触发。"""
    incoming = root / "data" / "incoming"
    dest = incoming / sub / batch.batch_id
    dest.mkdir(parents=True, exist_ok=True)
    targets = only if only is not None else batch.files
    for f in targets:
        src = Path(f.path)
        if src.exists() and src.parent == incoming:
            try:
                src.rename(dest / src.name)
                f.path = str(dest / src.name)
            except OSError:
                pass
