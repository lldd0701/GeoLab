"""GeoLab — 矿化域引擎（Domain Engine）。"""

from .registry import (  # noqa: F401
    MIXED,
    UNASSIGNED,
    UNKNOWN,
    DomainRegistry,
    IntervalQueryResult,
)
from .schemas import DOMAIN_TYPES, DomainIntervalRow, DomainRow  # noqa: F401
