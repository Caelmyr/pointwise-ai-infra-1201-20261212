from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, localcontext

from coolantproof.manifold_intake import Reading
from coolantproof.paired_moments import MomentSummary, PairedMoments

from .contracts import RackEvidence, ScopeThresholds


def _flow_mean(readings: tuple[Reading, ...]) -> Decimal:
    return sum((item.flow_lpm for item in readings), Decimal(0)) / Decimal(len(readings))


def _capacity(
    rise: Decimal, flow: Decimal, factor: Decimal
) -> Decimal:
    with localcontext() as context:
        context.prec = 12
        value = max(Decimal(0), rise) * flow * factor / Decimal(10)
    return value.quantize(Decimal("0.001"))


def evaluate_rack(
    rack_id: str,
    readings: tuple[Reading, ...],
    thresholds: ScopeThresholds,
    calculator: PairedMoments | None = None,
) -> RackEvidence:
    if not readings:
        raise ValueError("rack readings cannot be empty")
    calc = calculator or PairedMoments()
    main: MomentSummary = calc.main(readings)
    reference: MomentSummary = calc.reference(readings)
    flow = _flow_mean(readings)
    if main.count < thresholds.minimum_pairs:
        return RackEvidence(
            rack_id,
            main.mean,
            None if reference.count == 0 else reference.mean,
            main.variance,
            None if reference.count == 0 else reference.variance,
            flow,
            main.count,
            reference.count,
            "insufficient",
            Decimal(0),
            "too_few_pairs",
        )
    if reference.count != main.count:
        return RackEvidence(
            rack_id,
            main.mean,
            None,
            main.variance,
            None,
            flow,
            main.count,
            reference.count,
            "missing_reference",
            Decimal(0),
            "incomplete_reference_support",
        )
    separation = abs(main.mean - reference.mean)
    if separation > thresholds.bias_margin_c:
        return RackEvidence(
            rack_id,
            main.mean,
            reference.mean,
            main.variance,
            reference.variance,
            flow,
            main.count,
            reference.count,
            "probe_bias",
            _capacity(
                reference.mean,
                flow,
                thresholds.capacity_factor_kw_per_rise,
            ),
            "lane_separation",
        )
    return RackEvidence(
        rack_id,
        main.mean,
        reference.mean,
        main.variance,
        reference.variance,
        flow,
        main.count,
        reference.count,
        "heat_load",
        _capacity(main.mean, flow, thresholds.capacity_factor_kw_per_rise),
        "lanes_agree",
    )


def apply_positive_gain(
    readings: tuple[Reading, ...], gain: Decimal
) -> tuple[Reading, ...]:
    if gain <= 0:
        raise ValueError("gain must be positive")
    return tuple(
        Reading(
            item.rack_id,
            item.captured_at,
            item.supply_c * gain,
            item.main_return_c * gain,
            None
            if item.reference_return_c is None
            else item.reference_return_c * gain,
            item.flow_lpm,
            item.source,
            item.revision,
        )
        for item in readings
    )


class EvidenceScope:
    def __init__(self, thresholds: ScopeThresholds | None = None) -> None:
        self.thresholds = thresholds or ScopeThresholds()

    def evaluate(
        self, readings_by_rack: Mapping[str, tuple[Reading, ...]]
    ) -> tuple[RackEvidence, ...]:
        evidence = [
            evaluate_rack(rack, rows, self.thresholds)
            for rack, rows in sorted(readings_by_rack.items())
            if rows
        ]
        return tuple(evidence)

    def coverage(
        self, evidence: tuple[RackEvidence, ...]
    ) -> tuple[int, int]:
        complete = sum(
            item.status in {"heat_load", "probe_bias"} for item in evidence
        )
        return complete, len(evidence)
