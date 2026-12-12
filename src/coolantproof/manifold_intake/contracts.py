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

    def as_dict(self) -> dict[str, object]:
        return {
            "row_number": self.row_number,
            "code": self.code,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class IsolatedRack:
    """A rack whose evidence cannot be trusted for this batch.

    The rack is kept out of the canonical evidence set; the reason records
    why (an invalid required reading or a revision conflict).
    """

    rack_id: str
    reason: str
    detail: str

    def as_dict(self) -> dict[str, object]:
        return {
            "rack_id": self.rack_id,
            "reason": self.reason,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class IngestResult:
    readings: tuple[Reading, ...] = field(default_factory=tuple)
    issues: tuple[IngestIssue, ...] = field(default_factory=tuple)
    accepted_rows: int = 0
    quarantined_rows: int = 0
    isolated_racks: tuple[IsolatedRack, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return self.quarantined_rows == 0
