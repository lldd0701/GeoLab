"""GeoLab — Phase 3H 资源分类证据测试（合成证据，非真实矿床）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import json

import pandas as pd
import pytest

from resource_engine import (ClassificationEvidence, confirm_classification,
                             evidence_to_dict, save_evidence)


def mk_evidence(run_id="H-TEST") -> ClassificationEvidence:
    return ClassificationEvidence(
        run_id=run_id, block_model_id="H-DEMO-M1",
        drillhole_spacing={"n_holes": 25, "mean_spacing_m": 200.0},
        sample_density={"1": {"n": 300, "per_km3": 3.0}},
        domain_continuity={"domain_volume_fraction": {"1": 0.45, "2": 0.55},
                           "n_mixed_blocks": 380},
        variogram_and_estimation_params={"model": "spherical",
                                         "nugget": 0.015, "sill": 0.165,
                                         "ranges": [280, 160, 80],
                                         "discretization": 4},
        kriging_variance={"1": {"mean": 0.05, "p90": 0.09}},
        search_neighborhood={"mean_neighbors": 14.2,
                             "mean_distinct_holes": 9.1},
        leave_hole_cv={"1": {"rmse": 0.11, "n": 23}},
        geological_confidence="合成演示模型：倾斜界面由 15 个面点约束",
        density_data_quality={"1": {"n": 20, "outlier_rate": 0.0}},
        notes=["全部为合成数据，非真实矿床。"])


def test_evidence_roundtrip_save(tmp_path):
    """证据 JSON 保存/回读字段一致。"""
    ev = mk_evidence()
    p = save_evidence(ev, tmp_path / "evidence.json")
    back = json.loads(p.read_text(encoding="utf-8"))
    assert back["run_id"] == "H-TEST"
    assert back["variogram_and_estimation_params"]["nugget"] == 0.015


def test_confirm_requires_complete_evidence():
    """证据不齐全禁止确认分类。"""
    ev = mk_evidence()
    ev.leave_hole_cv = {}
    with pytest.raises(ValueError, match="不齐全"):
        confirm_classification(ev, "Indicated", "依据说明", "QP-Demo")


def test_confirm_records_explicit_category_and_reviewer():
    """人工确认：类别显式给出，记录审核人/角色/依据/时间。"""
    ev = mk_evidence()
    rec = confirm_classification(ev, "Indicated",
                                 "合成演示：钻孔网格与CV支持", "QP-Demo")
    assert rec.category == "Indicated"
    assert rec.reviewer == "QP-Demo"
    assert rec.status == "CONFIRMED_BY_QP"
    assert rec.reviewed_at
    assert rec.evidence_run_id == "H-TEST"


def test_no_auto_derivation():
    """类别禁止从证据自动推导：不给类别或为空 → 报错。"""
    ev = mk_evidence()
    with pytest.raises(ValueError, match="显式"):
        confirm_classification(ev, "", "依据", "QP-Demo")
    with pytest.raises(ValueError):
        confirm_classification(ev, "   ", "依据", "QP-Demo")


def test_non_qp_role_stays_pending():
    """非 QP 角色确认 → 状态保持 PENDING_QP_REVIEW。"""
    ev = mk_evidence()
    rec = confirm_classification(ev, "Inferred", "依据", "Draft-Author",
                                 reviewer_role="GEOLOGIST")
    assert rec.status == "PENDING_QP_REVIEW"


def test_evidence_dict_shape():
    d = evidence_to_dict(mk_evidence())
    assert set(d) == {
        "run_id", "block_model_id", "drillhole_spacing", "sample_density",
        "domain_continuity", "variogram_and_estimation_params",
        "kriging_variance", "search_neighborhood", "leave_hole_cv",
        "geological_confidence", "density_data_quality", "notes"}
