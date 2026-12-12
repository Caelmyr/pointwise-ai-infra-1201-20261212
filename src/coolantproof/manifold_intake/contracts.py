from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


MISSING_VALUES = frozenset({"", "-", "--", "n/a", "na", "null", "none", "未知"})


class IntakeError(ValueError):
    pass


@dataclass(frozen=True)
class Reading:
    rack_id: str
    captured_at: str
    supply_c: Decimal
    main_return_c: Decimal
    reference_return_c: Decimal | None
    flow_lpm: Decimal
    source: str
    revision: int

    def identity(self) -> tuple[str, str, str]:
        return (self.rack_id, self.captured_at, self.source)


@dataclass(frozen=True)
class IngestIssue:
    row_number: int
    code: str
    detail: str


@dataclass(frozen=True)
class IngestResult:
    readings: tuple[Reading, ...] = field(default_factory=tuple)
    issues: tuple[IngestIssue, ...] = field(default_factory=tuple)
    accepted_rows: int = 0
    quarantined_rows: int = 0

    @property
    def ok(self) -> bool:
        return self.quarantined_rows == 0
