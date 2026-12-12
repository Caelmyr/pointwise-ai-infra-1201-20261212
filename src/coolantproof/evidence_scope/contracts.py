from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ScopeThresholds:
    minimum_pairs: int = 2
    bias_margin_c: Decimal = Decimal("0.5")
    capacity_factor_kw_per_rise: Decimal = Decimal("2.5")

    def __post_init__(self) -> None:
        if self.minimum_pairs < 1:
            raise ValueError("minimum_pairs must be positive")
        if self.bias_margin_c < 0:
            raise ValueError("bias_margin_c cannot be negative")
        if self.capacity_factor_kw_per_rise <= 0:
            raise ValueError("capacity factor must be positive")


@dataclass(frozen=True)
class RackEvidence:
    rack_id: str
    main_mean_c: Decimal
    reference_mean_c: Decimal | None
    main_variance: Decimal
    reference_variance: Decimal | None
    flow_lpm: Decimal
    pair_count: int
    reference_count: int
    status: str
    eligible_capacity_kw: Decimal
    reason: str

    def as_dict(self) -> dict[str, object]:
        return {
            "rack_id": self.rack_id,
            "main_mean_c": str(self.main_mean_c),
            "reference_mean_c": None
            if self.reference_mean_c is None
            else str(self.reference_mean_c),
            "main_variance": str(self.main_variance),
            "reference_variance": None
            if self.reference_variance is None
            else str(self.reference_variance),
            "flow_lpm": str(self.flow_lpm),
            "pair_count": self.pair_count,
            "reference_count": self.reference_count,
            "status": self.status,
            "eligible_capacity_kw": str(self.eligible_capacity_kw),
            "reason": self.reason,
        }
