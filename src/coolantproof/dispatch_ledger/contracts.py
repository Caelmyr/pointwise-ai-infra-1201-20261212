from __future__ import annotations

from dataclasses import dataclass


class LedgerError(RuntimeError):
    pass


class LedgerConflict(LedgerError):
    pass


class GenerationNotFound(LedgerError):
    pass


class OrderNotClaimable(LedgerError):
    pass


@dataclass(frozen=True)
class StoredOrder:
    order_id: str
    plan_id: str
    generation: str
    row_id: str
    rack_id: str
    action: str
    capacity_kw: str
    status: str
    claim_receipt: str | None
    claimed_by: str | None
    completion_note: str | None

    def as_dict(self) -> dict[str, object]:
        return {
            "order_id": self.order_id,
            "plan_id": self.plan_id,
            "generation": self.generation,
            "row_id": self.row_id,
            "rack_id": self.rack_id,
            "action": self.action,
            "capacity_kw": self.capacity_kw,
            "status": self.status,
            "claim_receipt": self.claim_receipt,
            "claimed_by": self.claimed_by,
            "completion_note": self.completion_note,
        }
