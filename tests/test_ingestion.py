"""GeoLab — Phase 4.2 数据接入测试。

覆盖：文件类型识别与字段映射、SHA-256 去重、批次状态机
（DETECTED→VALIDATING→REVIEW_REQUIRED→APPROVED→COMPLETED / REJECTED /
FAILED）、数据版本合并与历史保留、轨迹重建、监控防抖。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ingestion_engine.detection import (  # noqa: E402
    detect,
    detect_file_type,
    map_columns,
)
from ingestion_engine.monitor import _Handler  # noqa: E402
from ingestion_engine.pipeline import (  # noqa: E402
    approve_batch,
    baseline_tables,
    compute_diff,
    load_version_tables,
    process_batch,
    reject_batch,
)
from ingestion_engine.registry import IngestionRegistry  # noqa: E402
from ingestion_engine.trajectories import (  # noqa: E402
    rebuild_trajectories,
)


# --------------------------------------------------------------- 合成文件
def _write_csv(tmp: Path, name: str, header: list[str], rows: list[list]
               ) -> Path:
    p = tmp / name
    lines = [",".join(header)] + [",".join(str(v) for v in r) for r in rows]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _make_new_hole_files(tmp: Path, hole: str = "DH-101", x: float = 5300.0,
                         collar_depth: float = 250.0) -> list[Path]:
    """一组干净的合成钻孔文件（含全部六类表，多孔共用模板）。"""
    out = []
    out.append(_write_csv(
        tmp, f"collar_{hole}.csv",
        ["hole_id", "east", "north", "elev", "total_depth"],
        [[hole, x, 5300.0, 500.0, collar_depth]]))
    out.append(_write_csv(
        tmp, f"survey_{hole}.csv",
        ["hole_id", "md", "azimuth", "inclination"],
        [[hole, 0.0, 45.0, 5.0], [hole, 100.0, 45.0, 5.0],
         [hole, collar_depth, 45.0, 5.0]]))
    out.append(_write_csv(
        tmp, f"lithology_{hole}.csv",
        ["hole_id", "from_depth", "to_depth", "lithology_code",
         "lithology_description"],
        [[hole, 0.0, 80.0, "OVB", "Overburden"],
         [hole, 80.0, collar_depth, "SKN", "Skarn"]]))
    assay_rows = []
    sid = 1
    for a, u in (("Mo", "%"), ("Cu", "%"), ("Au", "g/t")):
        for frm, to in [(0, 10), (10, 20), (20, 30)]:
            assay_rows.append([hole, f"S{sid:02d}", frm, to, a, 0.10, u])
            sid += 1
    out.append(_write_csv(
        tmp, f"assay_{hole}.csv",
        ["hole_id", "sample_id", "from_depth", "to_depth", "analyte",
         "value", "unit"],
        assay_rows))
    out.append(_write_csv(
        tmp, f"structure_{hole}.csv",
        ["hole_id", "md", "structure_type", "dip", "dip_direction"],
        [[hole, 50.0, "joint", 60.0, 120.0]]))
    out.append(_write_csv(
        tmp, f"density_{hole}.csv",
        ["hole_id", "sample_id", "from_depth", "to_depth", "density"],
        [[hole, "D01", 10.0, 20.0, 2.70]]))
    return out


# --------------------------------------------------------------- 识别与映射
def test_detect_file_type_synonym_columns():
    ftype, colmap, missing = detect_file_type(
        ["hole_id", "east", "north", "elev", "total_depth", "crs"],
        "collar_demo.csv")
    assert ftype == "collar" and not missing
    assert colmap["x"] == "east" and colmap["z"] == "elev"


def test_detect_assay_with_unit_column_priority():
    """unit 列必须映射到 unit 而不是 lithology_code 的同义词。"""
    ftype, colmap, missing = detect_file_type(
        ["hole", "sample", "from_depth", "to_depth", "element", "grade",
         "unit"], "assay.csv")
    assert ftype == "assay" and not missing
    assert colmap["unit"] == "unit"
    assert "lithology_code" not in colmap


def test_detect_unknown_file():
    ftype, colmap, missing = detect_file_type(["a", "b", "c"], "x.csv")
    assert ftype == ""


def test_detect_structure_density_types():
    assert detect_file_type(
        ["hole_id", "md", "structure_type", "dip", "dip_direction"],
        "struct.csv")[0] == "structure"
    assert detect_file_type(
        ["hole_id", "sample_id", "from_depth", "to_depth", "density"],
        "density.csv")[0] == "density"


def test_map_columns_exact_name_first():
    colmap, _m = map_columns(["unit", "lith"], "lithology")
    assert colmap.get("unit") == "unit"
    assert colmap.get("lithology_code") == "lith"


def test_detect_orebit_style_collar_and_litho():
    """Orebit 01-Emas 风格列名：BHID/XCOLLAR/YCOLLAR/ZCOLLAR/TD。"""
    ftype, colmap, missing = detect_file_type(
        ["BHID", "XCOLLAR", "YCOLLAR", "ZCOLLAR", "TD"], "collar.csv")
    assert ftype == "collar" and not missing
    assert colmap["hole_id"] == "BHID"
    assert colmap["x"] == "XCOLLAR" and colmap["z"] == "ZCOLLAR"
    ftype, colmap, missing = detect_file_type(
        ["BHID", "FROM", "TO", "LITH", "ALT"], "litho.csv")
    assert ftype == "lithology" and not missing
    assert colmap["lithology_code"] == "LITH"
    assert colmap["lithology_description"] == "ALT"


def test_detect_orebit_style_survey_dip_to_inclination():
    """survey 表的 DIP 列必须映射到 inclination（自水平面起算），
    而不是 structure.dip；structure 表不受影响。"""
    ftype, colmap, missing = detect_file_type(
        ["BHID", "AT", "AZ", "DIP"], "survey.csv")
    assert ftype == "survey" and not missing
    assert colmap["md"] == "AT" and colmap["azimuth"] == "AZ"
    assert colmap["inclination"] == "DIP"
    assert "dip" not in colmap
    ftype, colmap, missing = detect_file_type(
        ["hole_id", "md", "structure_type", "dip", "dip_direction"],
        "struct.csv")
    assert ftype == "structure" and colmap["dip"] == "dip"


# --------------------------------------------------------------- 批次状态机
def _incoming(tmp: Path) -> Path:
    p = tmp / "data" / "incoming"
    p.mkdir(parents=True, exist_ok=True)
    return p


def test_process_batch_review_required(tmp_path):
    inc = _incoming(tmp_path)
    files = _make_new_hole_files(inc, hole="DH-101")
    reg = IngestionRegistry(tmp_path)
    batch = process_batch(tmp_path, files, reg)
    assert batch.status == "REVIEW_REQUIRED"
    types = {f.file_type for f in batch.files}
    assert types == {"collar", "survey", "lithology", "assay", "structure",
                     "density"}
    assert batch.qaqc["counts"]["ERROR"] == 0
    assert batch.diff["new_holes"] == ["DH-101"]
    # 原始文件已归档，incoming 顶层不再重复触发
    assert not [p for p in inc.glob("*.csv")]
    # 重新扫描不会产生新批次
    assert process_batch(tmp_path, list(inc.glob("*.csv")), reg) is None


def test_process_batch_sha256_dedup(tmp_path):
    inc = _incoming(tmp_path)
    p = _make_new_hole_files(inc, hole="DH-102")[0]
    content = p.read_bytes()  # 处理后会归档，先保存内容
    reg = IngestionRegistry(tmp_path)
    b1 = process_batch(tmp_path, [p], reg)
    assert b1.status == "REVIEW_REQUIRED"
    # 同内容不同文件名
    p2 = inc / "collar_copy.csv"
    p2.write_bytes(content)
    b2 = process_batch(tmp_path, [p2], reg)
    assert b2.status == "DETECTED"
    dup = b2.file_by_name("collar_copy.csv")
    assert dup.duplicate_of == "collar_DH-102.csv"


def test_failed_batch_files_can_be_resubmitted(tmp_path):
    """失败批次的文件未入版本库，修正后重交不应被 SHA 去重拦截。"""
    inc = _incoming(tmp_path)
    p = _make_new_hole_files(inc, hole="DH-102")[0]
    content = p.read_bytes()
    reg = IngestionRegistry(tmp_path)
    b1 = process_batch(tmp_path, [p], reg)
    assert b1.status == "REVIEW_REQUIRED"
    approve_batch(tmp_path, reg, b1.batch_id)
    # 新孔文件（同内容重交）→ 已被成功导入，判定重复
    p2 = inc / "collar_again.csv"
    p2.write_bytes(content)
    b2 = process_batch(tmp_path, [p2], reg)
    assert b2.status == "DETECTED"
    assert b2.file_by_name("collar_again.csv").duplicate_of == "collar_DH-102.csv"
    # 含故意错误的新批次 → FAILED，不登记 SHA
    bad = _write_csv(inc, "assay_bad.csv",
                     ["hole_id", "sample_id", "from_depth", "to_depth",
                      "analyte", "value", "unit"],
                     [["DH-102", "S01", 0, 10, "Mo", 0.1, "%"],
                      ["DH-102", "S01", 0, 10, "Mo", 0.2, "%"]])
    b3 = process_batch(tmp_path, [bad], reg)
    assert b3.status == "FAILED"
    # 修正后重交（内容变化 → 新 SHA，不应被旧批次去重）
    fixed = _write_csv(inc, "assay_fixed.csv",
                       ["hole_id", "sample_id", "from_depth", "to_depth",
                        "analyte", "value", "unit"],
                       [["DH-102", "S02", 0, 10, "Mo", 0.1, "%"],
                        ["DH-102", "S03", 10, 20, "Mo", 0.2, "%"]])
    b4 = process_batch(tmp_path, [fixed], reg)
    assert b4.status == "REVIEW_REQUIRED"
    assert not b4.file_by_name("assay_fixed.csv").duplicate_of


def test_process_batch_failed_unrecognized(tmp_path):
    inc = _incoming(tmp_path)
    p = _write_csv(inc, "mystery.csv", ["foo", "bar"], [[1, 2]])
    reg = IngestionRegistry(tmp_path)
    batch = process_batch(tmp_path, [p], reg)
    assert batch.status == "FAILED"
    assert batch.files[0].file_type == ""


def test_process_batch_qaqc_blocked(tmp_path):
    inc = _incoming(tmp_path)
    # 方位角 400 超界 → QA/QC ERROR
    p = _write_csv(inc, "survey_bad.csv",
                   ["hole_id", "md", "azimuth", "inclination"],
                   [["DH-103", 0.0, 400.0, 5.0]])
    reg = IngestionRegistry(tmp_path)
    batch = process_batch(tmp_path, [p], reg)
    assert batch.status == "FAILED"
    assert batch.qaqc["blocked"] is True


# --------------------------------------------------------------- 审核与版本
def test_approve_merge_and_history(tmp_path):
    inc = _incoming(tmp_path)
    reg = IngestionRegistry(tmp_path)
    # 第一批：新孔 DH-101
    b1 = process_batch(tmp_path, _make_new_hole_files(inc, hole="DH-101"),
                       reg)
    res = approve_batch(tmp_path, reg, b1.batch_id, reviewer="geologist")
    assert res["status"] == "ok"
    b1 = reg.get_batch(b1.batch_id)
    assert b1.status == "COMPLETED" and b1.data_version == b1.batch_id
    assert len(reg.versions()) == 1
    # 数据版本包含新孔
    v1 = load_version_tables(tmp_path, b1.batch_id)
    assert "DH-101" in set(v1["collar"]["hole_id"])
    assert len(v1["assay"]) == 9  # 3 analytes x 3 intervals
    # 第二批：DH-101 孔口变更 + 新孔 DH-102
    files = _make_new_hole_files(inc, hole="DH-101", x=5400.0)
    files += _make_new_hole_files(inc, hole="DH-102", x=5500.0)
    b2 = process_batch(tmp_path, files, reg)
    assert b2.diff["updated_holes"] == ["DH-101"]
    assert b2.diff["new_holes"] == ["DH-102"]
    assert b2.diff["compared_against"] == b1.batch_id
    res2 = approve_batch(tmp_path, reg, b2.batch_id, reviewer="geologist")
    assert res2["status"] == "ok"
    v2 = load_version_tables(tmp_path, b2.batch_id)
    holes = set(v2["collar"]["hole_id"])
    assert holes == {"DH-101", "DH-102"}
    assert float(v2["collar"][v2["collar"]["hole_id"] == "DH-101"]
                 ["x"].iloc[0]) == 5400.0
    # 历史版本不被覆盖
    v1_again = load_version_tables(tmp_path, b1.batch_id)
    assert set(v1_again["collar"]["hole_id"]) == {"DH-101"}
    assert float(v1_again["collar"]["x"].iloc[0]) == 5300.0
    assert len(reg.versions()) == 2


def test_reject_flow(tmp_path):
    inc = _incoming(tmp_path)
    reg = IngestionRegistry(tmp_path)
    b = process_batch(tmp_path, _make_new_hole_files(inc, hole="DH-104"), reg)
    res = reject_batch(tmp_path, reg, b.batch_id, reason="评审驳回")
    assert res["status"] == "ok"
    assert reg.get_batch(b.batch_id).status == "REJECTED"
    assert reg.versions() == []
    # 已终止的批次不可再次审核
    res2 = approve_batch(tmp_path, reg, b.batch_id)
    assert res2["status"] == "error"


def test_approve_missing_or_wrong_state(tmp_path):
    inc = _incoming(tmp_path)
    reg = IngestionRegistry(tmp_path)
    assert approve_batch(tmp_path, reg, "ING-nope")["status"] == "error"
    b = process_batch(tmp_path, _make_new_hole_files(inc, hole="DH-105"), reg)
    approve_batch(tmp_path, reg, b.batch_id)
    # 已 COMPLETED 再审批 → 拒绝
    assert approve_batch(tmp_path, reg, b.batch_id)["status"] == "error"


# --------------------------------------------------------------- 轨迹重建
def test_rebuild_trajectories_after_approve(tmp_path):
    inc = _incoming(tmp_path)
    reg = IngestionRegistry(tmp_path)
    b = process_batch(tmp_path, _make_new_hole_files(inc, hole="DH-106"), reg)
    approve_batch(tmp_path, reg, b.batch_id)
    meta = rebuild_trajectories(tmp_path)
    assert meta["n_holes"] == 1 and "DH-106" in meta["holes"]
    assert meta["n_points"] > 10
    from ingestion_engine.trajectories import latest_trajectories_frame
    frame = latest_trajectories_frame(tmp_path)
    assert frame is not None
    assert set(frame["hole_id"]) == {"DH-106"}


# --------------------------------------------------------------- 基线
def test_baseline_tables_missing_fixtures_are_empty(tmp_path):
    tables = baseline_tables(tmp_path)
    for ftype, frame in tables.items():
        assert frame is not None and len(frame) == 0


# --------------------------------------------------------------- 监控
def test_handler_debounce(tmp_path, monkeypatch):
    got: list[list[Path]] = []
    handler = _Handler(tmp_path, lambda files: got.append(files))
    monkeypatch.setattr(
        "ingestion_engine.monitor.DEBOUNCE_SECONDS", 0.2)
    csv_file = _write_csv(tmp_path, "collar.csv", ["hole_id", "x"],
                          [["DH-107", 1.0]])
    class _Evt:
        is_directory = False
        src_path = str(csv_file)
        dest_path = str(csv_file)
    handler.on_created(_Evt())
    handler.on_modified(_Evt())  # 应合并为一次回调
    time.sleep(0.6)
    assert len(got) == 1
    assert got[0] == [csv_file]
    # 子目录文件被忽略
    sub = tmp_path / "processed"
    sub.mkdir()
    sub_file = _write_csv(sub, "x.csv", ["a"], [[1]])
    class _Evt2:
        is_directory = False
        src_path = str(sub_file)
        dest_path = str(sub_file)
    handler.on_created(_Evt2())
    time.sleep(0.5)
    assert len(got) == 1
