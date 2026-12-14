"""GeoLab — 矿化域注册表与管理。

功能：
- 域定义登记（domain_id 稳定，更新走版本递增 + 历史记录）
- 域区间指派（人工解释区间 / 岩性编码映射）
- 区间域查询：单一域 / UNASSIGNED（未指派）/ UNKNOWN（边界不明）/ MIXED_DOMAIN
- 估值域互斥校验
- 按域类型分别保存（JSON，含版本历史）
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from .schemas import (
    CONFIDENCE_LEVELS,
    DOMAIN_TYPES,
    DomainIntervalRow,
    DomainRow,
)

UNASSIGNED = "UNASSIGNED"
UNKNOWN = "UNKNOWN"
MIXED = "MIXED_DOMAIN"


@dataclass
class HistoryEntry:
    version: int
    changed_at: str
    change: str
    snapshot: dict


@dataclass
class IntervalQueryResult:
    hole_id: str
    from_depth: float
    to_depth: float
    domain_type: str
    status: str  # 单一域 domain_id / UNASSIGNED / UNKNOWN / MIXED_DOMAIN
    domain_ids: list[str]
    detail: dict


class DomainRegistry:
    def __init__(self):
        self._domains: dict[str, DomainRow] = {}
        self._history: dict[str, list[HistoryEntry]] = {}
        self._intervals: list[DomainIntervalRow] = []

    # ------------------------------------------------------------------
    # 域定义
    # ------------------------------------------------------------------
    def add_domain(self, domain: DomainRow) -> None:
        if domain.domain_id in self._domains:
            raise ValueError(f"domain_id 已存在：{domain.domain_id}")
        self._domains[domain.domain_id] = domain
        self._history.setdefault(domain.domain_id, []).append(
            HistoryEntry(
                version=domain.version,
                changed_at=_now(),
                change="created",
                snapshot=domain.model_dump(),
            )
        )

    def update_domain(self, domain_id: str, **changes) -> DomainRow:
        """更新域定义：version 自动 +1，历史保留。domain_id 不变（稳定）。"""
        old = self._domains.get(domain_id)
        if old is None:
            raise KeyError(f"未知 domain_id：{domain_id}")
        new_version = old.version + 1
        data = old.model_dump()
        data.update(changes)
        data["version"] = new_version
        new = DomainRow(**data)
        self._domains[domain_id] = new
        self._history[domain_id].append(
            HistoryEntry(
                version=new_version,
                changed_at=_now(),
                change="updated: " + ", ".join(sorted(changes.keys())),
                snapshot=new.model_dump(),
            )
        )
        return new

    def get_domain(self, domain_id: str) -> Optional[DomainRow]:
        return self._domains.get(domain_id)

    def list_domains(self, domain_type: Optional[str] = None) -> list[DomainRow]:
        if domain_type is None:
            return list(self._domains.values())
        t = domain_type.upper()
        return [d for d in self._domains.values() if d.domain_type == t]

    def history(self, domain_id: str) -> list[HistoryEntry]:
        return list(self._history.get(domain_id, []))

    # ------------------------------------------------------------------
    # 区间指派
    # ------------------------------------------------------------------
    def assign_interval(
        self,
        hole_id: str,
        from_depth: float,
        to_depth: float,
        domain_id: str,
        *,
        source_type: str = "manual_interval",
        confidence: str = "",
        check_exclusivity: bool = True,
    ) -> None:
        domain = self._domains.get(domain_id)
        if domain is None:
            raise KeyError(f"未登记的域：{domain_id}")
        if from_depth >= to_depth:
            raise ValueError(f"无效区间 [{from_depth}, {to_depth})")
        if not confidence:
            confidence = domain.confidence  # 继承域定义置信度
        if confidence not in CONFIDENCE_LEVELS:
            raise ValueError(f"未知置信度：{confidence}")
        row = DomainIntervalRow(
            hole_id=hole_id,
            from_depth=float(from_depth),
            to_depth=float(to_depth),
            domain_id=domain_id,
            domain_type=domain.domain_type,
            source_type=source_type,
            confidence=confidence,
        )
        if check_exclusivity:
            self._check_estimation_exclusivity(row)
        self._intervals.append(row)

    def _check_estimation_exclusivity(self, new_row: DomainIntervalRow) -> None:
        """估值域互斥：同一钻孔、同一类型（尤其 ESTIMATION）区间不得重叠。"""
        for row in self._intervals:
            if row.hole_id != new_row.hole_id:
                continue
            if row.domain_type != new_row.domain_type:
                continue
            if _overlap(row, new_row):
                raise ValueError(
                    f"域互斥冲突：{new_row.domain_type} 域 [{new_row.from_depth},"
                    f"{new_row.to_depth}) 与 {row.domain_id} [{row.from_depth},"
                    f"{row.to_depth}) 重叠（hole={new_row.hole_id}）"
                )

    def assign_from_lithology(
        self,
        hole_id: str,
        lithology_intervals: Iterable[tuple[float, float, str]],
        mapping: dict[str, str],
        *,
        domain_type: str = "LITHOLOGICAL",
    ) -> int:
        """根据岩性代码规则自动映射为域区间。

        mapping: {lithology_code: domain_id}；未映射代码 → UNASSIGNED（不生成区间）。
        """
        n = 0
        for from_d, to_d, code in lithology_intervals:
            domain_id = mapping.get(code)
            if domain_id is None:
                continue
            self.assign_interval(
                hole_id, from_d, to_d, domain_id,
                source_type="lithology_mapping",
                confidence="high",
            )
            n += 1
        return n

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def query_interval(
        self, hole_id: str, from_depth: float, to_depth: float,
        domain_type: str = "ESTIMATION",
    ) -> IntervalQueryResult:
        """查询区间所属域。

        - 恰好落在单一域区间内 → 该域
        - 无任何指派 → UNASSIGNED
        - 覆盖多个同类型域区间 → MIXED_DOMAIN（估值域互斥下仅可能出现在区间本身跨边界）
        - 指派存在但边界不明（confidence=UNKNOWN）→ 状态记 UNKNOWN
        """
        t = domain_type.upper()
        hits = [
            r for r in self._intervals
            if r.hole_id == hole_id and r.domain_type == t
            and _overlap(r, (from_depth, to_depth))
        ]
        if not hits:
            return IntervalQueryResult(hole_id, from_depth, to_depth, t,
                                       UNASSIGNED, [], {"note": "无指派区间"})
        ids = [r.domain_id for r in hits]
        detail: dict = {"domains": ids}
        if len(set(ids)) > 1:
            status = MIXED
            detail["note"] = "跨多个估值域，禁止自动选域/拆分品位"
        elif hits[0].confidence == "UNKNOWN":
            status = UNKNOWN
            detail["note"] = "域边界置信度为 UNKNOWN"
        else:
            status = ids[0]
        return IntervalQueryResult(hole_id, from_depth, to_depth, t,
                                   status, ids, detail)

    # ------------------------------------------------------------------
    # 持久化（按类型分别保存 + 版本历史）
    # ------------------------------------------------------------------
    def save(self, out_dir: str | Path) -> list[Path]:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        saved = []
        for t in DOMAIN_TYPES:
            domains = self.list_domains(t)
            intervals = [r.model_dump() for r in self._intervals
                         if r.domain_type == t]
            if not domains and not intervals:
                continue
            payload = {
                "domain_type": t,
                "saved_at": _now(),
                "domains": [d.model_dump() for d in domains],
                "intervals": intervals,
                "history": {
                    did: [h.__dict__ for h in self._history.get(did, [])]
                    for did in [d.domain_id for d in domains]
                },
            }
            p = out_dir / f"domains_{t.lower()}.json"
            p.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                                    default=str), encoding="utf-8")
            saved.append(p)
        return saved

    @classmethod
    def load(cls, in_dir: str | Path) -> "DomainRegistry":
        reg = cls()
        in_dir = Path(in_dir)
        for p in sorted(in_dir.glob("domains_*.json")):
            data = json.loads(p.read_text(encoding="utf-8"))
            for d in data.get("domains", []):
                row = DomainRow(**d)
                reg._domains[row.domain_id] = row
                reg._history.setdefault(row.domain_id, []).extend(
                    HistoryEntry(**h) for h in data.get("history", {}).get(row.domain_id, [])
                )
            for r in data.get("intervals", []):
                reg._intervals.append(DomainIntervalRow(**r))
        return reg


def _overlap(a, b) -> bool:
    """区间重叠判断（半开区间 [from, to)）。"""
    if isinstance(a, DomainIntervalRow):
        a_from, a_to = a.from_depth, a.to_depth
    else:
        a_from, a_to = a[0], a[1]
    if isinstance(b, DomainIntervalRow):
        b_from, b_to = b.from_depth, b.to_depth
    else:
        b_from, b_to = b[0], b[1]
    return a_from < b_to and b_from < a_to


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
