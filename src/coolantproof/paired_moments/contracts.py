from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class MomentSummary:
    count: int
    mean: Decimal
    variance: Decimal
    minimum: Decimal
    maximum: Decimal
    status: str

    def as_dict(self) -> dict[str, object]:
        return {
            "count": self.count,
            "mean": str(self.mean),
            "variance": str(self.variance),
            "minimum": str(self.minimum),
            "maximum": str(self.maximum),
            "status": self.status,
        }


@dataclass(frozen=True)
class LanePair:
    captured_at: str
    source: str
    main_rise: Decimal
    reference_rise: Decimal | None

    @property
    def complete(self) -> bool:
        return self.reference_rise is not None

    def separation(self, orientation: int = 1) -> Decimal | None:
        if self.reference_rise is None:
            return None
        if orientation not in {-1, 1}:
            raise ValueError("orientation must be -1 or 1")
        return orientation * (self.main_rise - self.reference_rise)


EMPTY_MOMENT = MomentSummary(
    count=0,
    mean=Decimal(0),
    variance=Decimal(0),
    minimum=Decimal(0),
    maximum=Decimal(0),
    status="empty",
)
