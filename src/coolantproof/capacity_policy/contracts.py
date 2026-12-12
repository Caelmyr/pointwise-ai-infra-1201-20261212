from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


VALID_STRATEGIES = frozenset({"wait", "scoped"})


@dataclass(frozen=True)
class PlannedAction:
    rack_id: str
    action: str
    capacity_kw: Decimal
    reason: str

    def as_dict(self) -> dict[str, object]:
        return {
            "rack_id": self.rack_id,
            "action": self.action,
            "capacity_kw": str(self.capacity_kw),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class CapacityPlan:
    plan_id: str
    row_id: str
    evidence_generation: str
    strategy: str
    state: str
    signed_capacity_kw: Decimal
    released_racks: tuple[str, ...]
    held_racks: tuple[str, ...]
    actions: tuple[PlannedAction, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "plan_id": self.plan_id,
            "row_id": self.row_id,
            "evidence_generation": self.evidence_generation,
            "strategy": self.strategy,
            "state": self.state,
            "signed_capacity_kw": str(self.signed_capacity_kw),
            "released_racks": list(self.released_racks),
            "held_racks": list(self.held_racks),
            "actions": [item.as_dict() for item in self.actions],
        }
