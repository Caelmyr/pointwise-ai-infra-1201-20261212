from __future__ import annotations

import unittest
from decimal import Decimal

from coolantproof.evidence_scope import EvidenceScope, ScopeThresholds, apply_positive_gain
from coolantproof.manifold_intake import ManifoldIntake


def rows(main: str, reference: str | None, count: int = 2) -> list[dict[str, object]]:
    return [
        {
            "rack_id": "r17",
            "captured_at": f"2026-12-12T00:0{index}:00Z",
            "supply_c": "30",
            "main_return_c": str(Decimal("30") + Decimal(main)),
            "reference_return_c": None
            if reference is None
            else str(Decimal("30") + Decimal(reference)),
            "flow_lpm": "20",
            "source": "branch",
            "revision": 1,
        }
        for index in range(count)
    ]


class TestEvidenceScope(unittest.TestCase):
    def evaluate(self, main: str, reference: str | None, count: int = 2):
        intake = ManifoldIntake()
        parsed = intake.by_rack(intake.ingest(rows(main, reference, count)))
        return EvidenceScope().evaluate(parsed)[0]

    def test_agreeing_lanes_are_heat_load(self) -> None:
        self.assertEqual(self.evaluate("4", "4").status, "heat_load")

    def test_lane_separation_is_probe_bias(self) -> None:
        evidence = self.evaluate("6", "2")
        self.assertEqual(evidence.status, "probe_bias")
        self.assertEqual(evidence.eligible_capacity_kw, Decimal("10.000"))

    def test_missing_reference_blocks_capacity(self) -> None:
        evidence = self.evaluate("5", None)
        self.assertEqual(evidence.status, "missing_reference")
        self.assertEqual(evidence.eligible_capacity_kw, Decimal(0))

    def test_minimum_pair_count_is_enforced(self) -> None:
        evidence = self.evaluate("4", "4", count=1)
        self.assertEqual(evidence.status, "insufficient")
        self.assertEqual(evidence.reason, "too_few_pairs")

    def test_threshold_boundary_is_not_bias(self) -> None:
        evidence = self.evaluate("4.5", "4")
        self.assertEqual(evidence.status, "heat_load")

    def test_positive_gain_preserves_status(self) -> None:
        intake = ManifoldIntake()
        parsed = intake.ingest(rows("6", "2")).readings
        base = EvidenceScope().evaluate({"r17": parsed})[0]
        scaled = EvidenceScope().evaluate(
            {"r17": apply_positive_gain(parsed, Decimal("2.5"))}
        )[0]
        self.assertEqual(base.status, scaled.status)
        self.assertEqual(scaled.main_mean_c, base.main_mean_c * Decimal("2.5"))


if __name__ == "__main__":
    unittest.main()
