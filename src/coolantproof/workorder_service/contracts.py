from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClaimTicket:
    order_id: str
    generation: str
    rack_id: str
    worker: str
    action: str | None = None


@dataclass(frozen=True)
class CompletionTicket:
    order_id: str
    note: str
    receipt: str | None = None


@dataclass(frozen=True)
class OrderDecision:
    allowed: bool
    code: str
    detail: str


@dataclass(frozen=True)
class StationBrief:
    active_generation: str | None
    pending: int
    claimed: int
    completed: int
    signed_capacity_kw: str

    def as_dict(self) -> dict[str, object]:
        return {
            "active_generation": self.active_generation,
            "pending": self.pending,
            "claimed": self.claimed,
            "completed": self.completed,
            "signed_capacity_kw": self.signed_capacity_kw,
        }
