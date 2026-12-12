from __future__ import annotations

import unittest
from decimal import Decimal

from coolantproof.cooling_diagnosis import (
    CoolingDiagnoser,
    Diagnosis,
    RackDiagnosis,
    rack_by_id,
    unresolved_racks,
)
from coolantproof.evidence_scope import RackEvidence


def evidence(rack: str, status: str, action_capacity: str = "0") -> RackEvidence:
    return RackEvidence(
        rack_id=rack,
        main_mean_c=Decimal("5"),
        reference_mean_c=None if status == "missing_reference" else Decimal("4"),
        main_variance=Decimal("0"),
        reference_variance=None if status == "missing_reference" else Decimal("0"),
        flow_lpm=Decimal("20"),
        pair_count=4,
        reference_count=0 if status == "missing_reference" else 4,
        status=status,
        eligible_capacity_kw=Decimal(action_capacity),
        reason="test",
    )


class TestCoolingDiagnosis(unittest.TestCase):
    def setUp(self) -> None:
        self.service = CoolingDiagnoser()

    def test_heat_load_maps_to_capacity_reduction(self) -> None:
        report = self.service.from_evidence(
            "row-r7", "v1", (evidence("r17", "heat_load", "10"),)
        )
        self.assertEqual(report.racks[0].action, "reduce_capacity")
        self.assertEqual(report.row_state, "complete")

    def test_probe_bias_maps_to_inspection(self) -> None:
        report = self.service.from_evidence(
            "row-r7", "v1", (evidence("r18", "probe_bias", "4"),)
        )
        self.assertEqual(report.racks[0].action, "inspect_probe")

    def test_mixed_evidence_is_partial(self) -> None:
        report = self.service.from_evidence(
            "row-r7",
            "v1",
            (evidence("r17", "heat_load"), evidence("r19", "missing_reference")),
        )
        self.assertEqual(report.row_state, "partial")
        self.assertEqual(unresolved_racks(report), ("r19",))

    def test_no_complete_rack_is_blocked(self) -> None:
        report = self.service.from_evidence(
            "row-r7", "v1", (evidence("r19", "insufficient"),)
        )
        self.assertEqual(report.row_state, "blocked")

    def test_racks_are_canonical_and_lookup_is_safe(self) -> None:
        report = self.service.from_evidence(
            "row-r7",
            "v1",
            (evidence("r19", "insufficient"), evidence("r17", "heat_load")),
        )
        self.assertEqual([item.rack_id for item in report.racks], ["r17", "r19"])
        self.assertEqual(rack_by_id(report, "r19").action, "collect_reference")

    def test_duplicate_rack_evidence_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.service.from_evidence(
                "row-r7",
                "v1",
                (evidence("r17", "heat_load"), evidence("r17", "probe_bias")),
            )

    def test_empty_row_is_explicit(self) -> None:
        report: Diagnosis = self.service.from_evidence("row-r7", "v1", ())
        self.assertEqual(report.row_state, "empty")
        self.assertEqual(self.service.unresolved(report), ())


if __name__ == "__main__":
    unittest.main()
