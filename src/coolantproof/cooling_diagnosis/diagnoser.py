from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections import Counter
from decimal import Decimal

from coolantproof.evidence_scope import EvidenceScope, RackEvidence, ScopeThresholds
from coolantproof.manifold_intake import IsolatedRack, Reading

from .contracts import Diagnosis, RackDiagnosis


ACTION_BY_STATUS = {
    "heat_load": "reduce_capacity",
    "probe_bias": "inspect_probe",
    "missing_reference": "collect_reference",
    "insufficient": "collect_reference",
    "isolated": "review_evidence",
}


def diagnosis_for_rack(item: RackEvidence) -> RackDiagnosis:
    action = ACTION_BY_STATUS.get(item.status)
    if action is None:
        raise ValueError(f"unsupported rack evidence status: {item.status}")
    capacity = item.eligible_capacity_kw
    if item.status not in {"heat_load", "probe_bias"}:
        capacity = capacity.__class__(0)
    return RackDiagnosis(
        rack_id=item.rack_id,
        status=item.status,
        action=action,
        main_mean_c=item.main_mean_c,
        reference_mean_c=item.reference_mean_c,
        eligible_capacity_kw=capacity,
        reason=item.reason,
        pair_count=item.pair_count,
        reference_count=item.reference_count,
    )


def isolated_diagnosis(item: IsolatedRack) -> RackDiagnosis:
    return RackDiagnosis(
        rack_id=item.rack_id,
        status="isolated",
        action=ACTION_BY_STATUS["isolated"],
        main_mean_c=Decimal(0),
        reference_mean_c=None,
        eligible_capacity_kw=Decimal(0),
        reason=item.reason,
        pair_count=0,
        reference_count=0,
    )


def row_state(racks: tuple[RackDiagnosis, ...]) -> str:
    if not racks:
        return "empty"
    complete = sum(
        item.status in {"heat_load", "probe_bias"} for item in racks
    )
    if complete == len(racks):
        return "complete"
    if complete == 0:
        return "blocked"
    return "partial"


def build_diagnosis(
    row_id: str,
    evidence_generation: str,
    evidence: tuple[RackEvidence, ...],
    isolated: Sequence[IsolatedRack] = (),
) -> Diagnosis:
    normalized_row = row_id.strip()
    normalized_generation = evidence_generation.strip()
    if not normalized_row:
        raise ValueError("row_id is required")
    if not normalized_generation:
        raise ValueError("evidence_generation is required")
    diagnosed = [diagnosis_for_rack(item) for item in evidence]
    quarantined = [isolated_diagnosis(item) for item in isolated]
    racks = tuple(sorted([*diagnosed, *quarantined], key=lambda x: x.rack_id))
    identifiers = [item.rack_id for item in racks]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate rack evidence")
    counts = Counter(item.status for item in racks)
    complete = sum(counts[name] for name in ("heat_load", "probe_bias"))
    return Diagnosis(
        row_id=normalized_row,
        evidence_generation=normalized_generation,
        racks=racks,
        complete_racks=complete,
        total_racks=len(racks),
        row_state=row_state(racks),
        classification_counts=tuple(sorted(counts.items())),
    )


def rack_by_id(report: Diagnosis, rack_id: str) -> RackDiagnosis:
    for item in report.racks:
        if item.rack_id == rack_id:
            return item
    raise KeyError(f"unknown rack: {rack_id}")


def unresolved_racks(report: Diagnosis) -> tuple[str, ...]:
    return tuple(
        item.rack_id
        for item in report.racks
        if item.status in {"missing_reference", "insufficient"}
    )


class CoolingDiagnoser:
    def __init__(
        self,
        scope: EvidenceScope | None = None,
        thresholds: ScopeThresholds | None = None,
    ) -> None:
        self.scope = scope or EvidenceScope(thresholds)

    def evaluate(
        self,
        row_id: str,
        evidence_generation: str,
        readings: Mapping[str, tuple[Reading, ...]],
        isolated: Sequence[IsolatedRack] = (),
    ) -> Diagnosis:
        blocked = {item.rack_id for item in isolated}
        scoped = {
            rack: rows for rack, rows in readings.items() if rack not in blocked
        }
        evidence = self.scope.evaluate(scoped)
        return build_diagnosis(row_id, evidence_generation, evidence, isolated)

    def from_evidence(
        self,
        row_id: str,
        evidence_generation: str,
        evidence: tuple[RackEvidence, ...],
        isolated: Sequence[IsolatedRack] = (),
    ) -> Diagnosis:
        return build_diagnosis(row_id, evidence_generation, evidence, isolated)

    def get_rack(self, report: Diagnosis, rack_id: str) -> RackDiagnosis:
        return rack_by_id(report, rack_id)

    def unresolved(self, report: Diagnosis) -> tuple[str, ...]:
        return unresolved_racks(report)
