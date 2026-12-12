from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal, localcontext

from coolantproof.manifold_intake import Reading

from .contracts import EMPTY_MOMENT, LanePair, MomentSummary


PRECISION = 28


def paired_rise(supply: Decimal, observation: Decimal) -> Decimal:
    return observation - supply


def main_rises(readings: Iterable[Reading]) -> tuple[Decimal, ...]:
    return tuple(paired_rise(item.supply_c, item.main_return_c) for item in readings)


def reference_rises(readings: Iterable[Reading]) -> tuple[Decimal, ...]:
    return tuple(
        paired_rise(item.supply_c, item.reference_return_c)
        for item in readings
        if item.reference_return_c is not None
    )


def summarize(values: Iterable[Decimal]) -> MomentSummary:
    series = tuple(values)
    if not series:
        return EMPTY_MOMENT
    with localcontext() as context:
        context.prec = PRECISION
        count = Decimal(len(series))
        mean = sum(series, Decimal(0)) / count
        centered = [value - mean for value in series]
        variance = sum((value * value for value in centered), Decimal(0)) / count
    status = "constant" if variance == 0 else "measured"
    return MomentSummary(
        count=len(series),
        mean=mean,
        variance=variance,
        minimum=min(series),
        maximum=max(series),
        status=status,
    )


def scale_rise(value: Decimal, gain: Decimal) -> Decimal:
    if gain <= 0:
        raise ValueError("gain must be positive")
    return value * gain


def lane_pairs(readings: Iterable[Reading]) -> tuple[LanePair, ...]:
    return tuple(
        LanePair(
            item.captured_at,
            item.source,
            paired_rise(item.supply_c, item.main_return_c),
            None
            if item.reference_return_c is None
            else paired_rise(item.supply_c, item.reference_return_c),
        )
        for item in readings
    )


def complete_pair_count(readings: Iterable[Reading]) -> int:
    return sum(pair.complete for pair in lane_pairs(readings))


def separation_extremes(
    readings: Iterable[Reading], orientation: int = 1
) -> tuple[Decimal, Decimal] | None:
    values = [
        pair.separation(orientation)
        for pair in lane_pairs(readings)
        if pair.complete
    ]
    clean = [value for value in values if value is not None]
    if not clean:
        return None
    return minimum_or_zero(clean), maximum_or_zero(clean)


def minimum_or_zero(values: Iterable[Decimal]) -> Decimal:
    return min(values, default=Decimal(0))


def maximum_or_zero(values: Iterable[Decimal]) -> Decimal:
    return max(values, default=Decimal(0))


def relative_spread(summary: MomentSummary) -> Decimal:
    if summary.count == 0:
        return Decimal(0)
    floor = Decimal("0.000001")
    return summary.variance / max(summary.mean * summary.mean, floor)


class PairedMoments:
    """Compute branch-local paired evidence without cancelling source order."""

    def main(self, readings: Iterable[Reading]) -> MomentSummary:
        return summarize(main_rises(readings))

    def reference(self, readings: Iterable[Reading]) -> MomentSummary:
        return summarize(reference_rises(readings))

    def both(self, readings: Iterable[Reading]) -> tuple[MomentSummary, MomentSummary]:
        rows = tuple(readings)
        return self.main(rows), self.reference(rows)

    def pairs(self, readings: Iterable[Reading]) -> tuple[LanePair, ...]:
        return lane_pairs(readings)

    def complete(self, readings: Iterable[Reading]) -> tuple[LanePair, ...]:
        return tuple(pair for pair in lane_pairs(readings) if pair.complete)
