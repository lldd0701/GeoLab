"""GeoLab — 矿化域引擎测试（Phase 3E）。"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pytest

from domain_engine import MIXED, UNASSIGNED, UNKNOWN, DomainRegistry
from domain_engine.schemas import DomainIntervalRow, DomainRow


def _mk_domain(domain_id="ED-01", domain_type="ESTIMATION", version=1, **kw):
    base = dict(
        domain_id=domain_id, domain_name=f"Domain {domain_id}",
        domain_type=domain_type, domain_code=domain_id,
        description="", source_type="manual_interval",
        source_reference="synthetic", confidence="high", version=version,
    )
    base.update(kw)
    return DomainRow(**base)


def _registry_with_ed() -> DomainRegistry:
    reg = DomainRegistry()
    reg.add_domain(_mk_domain("ED-01"))
    reg.add_domain(_mk_domain("ED-02"))
    reg.assign_interval("DH-001", 0, 100, "ED-01")
    reg.assign_interval("DH-001", 100, 200, "ED-02")
    return reg


# ------------------------------------------------------------------
# 域定义
# ------------------------------------------------------------------
def test_domain_row_fields():
    d = _mk_domain()
    assert d.domain_id == "ED-01"
    assert d.version == 1
    assert d.parent_domain_id is None


def test_domain_type_validation():
    with pytest.raises(ValueError):
        _mk_domain(domain_type="NOT_A_TYPE")


def test_duplicate_domain_id_rejected():
    reg = DomainRegistry()
    reg.add_domain(_mk_domain())
    with pytest.raises(ValueError):
        reg.add_domain(_mk_domain())


def test_domain_update_bumps_version_and_keeps_history():
    reg = DomainRegistry()
    reg.add_domain(_mk_domain())
    updated = reg.update_domain("ED-01", confidence="medium")
    assert updated.version == 2
    hist = reg.history("ED-01")
    assert len(hist) == 2
    assert hist[0].change == "created"
    assert hist[1].version == 2


def test_list_by_type_separated():
    reg = DomainRegistry()
    reg.add_domain(_mk_domain("ED-01", "ESTIMATION"))
    reg.add_domain(_mk_domain("LD-01", "LITHOLOGICAL"))
    assert [d.domain_id for d in reg.list_domains("ESTIMATION")] == ["ED-01"]
    assert [d.domain_id for d in reg.list_domains("LITHOLOGICAL")] == ["LD-01"]


# ------------------------------------------------------------------
# 区间指派与查询
# ------------------------------------------------------------------
def test_query_interval_single_domain():
    reg = _registry_with_ed()
    q = reg.query_interval("DH-001", 50, 60)
    assert q.status == "ED-01"
    assert q.domain_ids == ["ED-01"]


def test_query_unassigned():
    reg = _registry_with_ed()
    q = reg.query_interval("DH-999", 50, 60)
    assert q.status == UNASSIGNED


def test_query_mixed_domain():
    reg = _registry_with_ed()
    q = reg.query_interval("DH-001", 96, 106)
    assert q.status == MIXED
    assert set(q.domain_ids) == {"ED-01", "ED-02"}


def test_query_unknown_confidence():
    reg = _registry_with_ed()
    reg.assign_interval("DH-001", 200, 300, "ED-01", confidence="UNKNOWN")
    q = reg.query_interval("DH-001", 250, 260)
    assert q.status == UNKNOWN


def test_estimation_exclusivity_overlap_rejected():
    reg = _registry_with_ed()
    with pytest.raises(ValueError):
        reg.assign_interval("DH-001", 150, 180, "ED-01")


def test_assign_from_lithology_mapping():
    reg = DomainRegistry()
    reg.add_domain(_mk_domain("LD-01", "LITHOLOGICAL"))
    reg.add_domain(_mk_domain("LD-02", "LITHOLOGICAL"))
    n = reg.assign_from_lithology(
        "DH-001",
        [(0, 20, "OVB"), (20, 100, "SKN"), (100, 200, "XXX")],
        {"OVB": "LD-01", "SKN": "LD-02"},
    )
    assert n == 2
    q = reg.query_interval("DH-001", 50, 60, "LITHOLOGICAL")
    assert q.status == "LD-02"


# ------------------------------------------------------------------
# 持久化
# ------------------------------------------------------------------
def test_save_load_roundtrip(tmp_path):
    reg = _registry_with_ed()
    reg.update_domain("ED-01", confidence="medium")
    paths = reg.save(tmp_path)
    assert len(paths) == 1  # 只有 ESTIMATION 类型
    reg2 = DomainRegistry.load(tmp_path)
    assert reg2.get_domain("ED-01").version == 2
    assert len(reg2.history("ED-01")) == 2
    assert reg2.query_interval("DH-001", 50, 60).status == "ED-01"


def test_save_by_type_files(tmp_path):
    reg = DomainRegistry()
    reg.add_domain(_mk_domain("ED-01", "ESTIMATION"))
    reg.add_domain(_mk_domain("LD-01", "LITHOLOGICAL"))
    paths = reg.save(tmp_path)
    names = sorted(p.name for p in paths)
    assert names == ["domains_estimation.json", "domains_lithological.json"]


def test_interval_invalid_range_rejected():
    reg = _registry_with_ed()
    with pytest.raises(ValueError):
        reg.assign_interval("DH-001", 100, 100, "ED-01")
