from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class RackDiagnosis:
    rack_id: str
    status: str
    action: str
    main_mean_c: Decimal
    reference_mean_c: Decimal | None
    eligible_capacity_kw: Decimal
    reason: str
    pair_count: int = 0
    reference_count: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "rack_id": self.rack_id,
            "status": self.status,
            "action": self.action,
            "main_mean_c": str(self.main_mean_c),
            "reference_mean_c": None
            if self.reference_mean_c is None
            else str(self.reference_mean_c),
            "eligible_capacity_kw": str(self.eligible_capacity_kw),
            "capacity_range_kw": {
                "min": "0",
                "max": str(self.eligible_capacity_kw),
            },
            "reason": self.reason,
            "pair_count": self.pair_count,
            "reference_count": self.reference_count,
        }


@dataclass(frozen=True)
class Diagnosis:
    row_id: str
    evidence_generation: str
    racks: tuple[RackDiagnosis, ...]
    complete_racks: int
    total_racks: int
    row_state: str
    classification_counts: tuple[tuple[str, int], ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "row_id": self.row_id,
            "evidence_generation": self.evidence_generation,
            "racks": [item.as_dict() for item in self.racks],
            "complete_racks": self.complete_racks,
            "total_racks": self.total_racks,
            "row_state": self.row_state,
            "classification_counts": dict(self.classification_counts),
            "isolated_racks": [
                item.rack_id for item in self.racks if item.status == "isolated"
            ],
        }
