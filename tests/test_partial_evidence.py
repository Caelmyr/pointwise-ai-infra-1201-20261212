from __future__ import annotations

import unittest
from decimal import Decimal

from coolantproof.app import CoolantApplication
from coolantproof.invariant_probe import scenario_rows, shifted_rows
from coolantproof.manifold_intake import ManifoldIntake


def analyze(rows, strategy="scoped"):
    with CoolantApplication(":memory:") as app:
        return app.analyze(rows, "row-r7", "v1", strategy)


class TestPartialEvidence(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = scenario_rows()

    def test_invalid_and_conflicting_racks_are_isolated(self) -> None:
        diagnosis, _, _ = analyze(self.rows)
        racks = {item.rack_id: item for item in diagnosis.racks}
        self.assertEqual(racks["r17"].status, "heat_load")
        self.assertEqual(racks["r18"].status, "probe_bias")
        self.assertEqual(racks["r19"].status, "missing_reference")
        self.assertEqual(racks["r20"].status, "isolated")
        self.assertEqual(racks["r20"].reason, "invalid_reading")
        self.assertEqual(racks["r21"].status, "isolated")
        self.assertEqual(racks["r21"].reason, "same_revision_conflict")

    def test_unaffected_racks_still_deliver(self) -> None:
        _, plan, _ = analyze(self.rows)
        self.assertEqual(plan.signed_capacity_kw, Decimal("30.000"))
        self.assertEqual(plan.released_racks, ("r17", "r18"))
        self.assertEqual(plan.held_racks, ("r19", "r20", "r21"))

    def test_bad_rows_do_not_expand_hold_scope(self) -> None:
        good = [row for row in self.rows if row["rack_id"] in {"r17", "r18", "r19"}]
        _, clean_plan, _ = analyze(good)
        _, full_plan, _ = analyze(self.rows)
        self.assertEqual(clean_plan.released_racks, full_plan.released_racks)
        self.assertEqual(clean_plan.signed_capacity_kw, full_plan.signed_capacity_kw)

    def test_report_carries_pairs_and_capacity_range(self) -> None:
        diagnosis, _, _ = analyze(self.rows)
        racks = {item.rack_id: item.as_dict() for item in diagnosis.racks}
        self.assertEqual(racks["r17"]["pair_count"], 4)
        self.assertEqual(racks["r17"]["reference_count"], 4)
        self.assertEqual(
            racks["r17"]["capacity_range_kw"], {"min": "0", "max": "20.000"}
        )
        self.assertEqual(
            racks["r18"]["capacity_range_kw"], {"min": "0", "max": "10.000"}
        )
        self.assertEqual(racks["r19"]["reference_count"], 0)
        self.assertEqual(diagnosis.as_dict()["isolated_racks"], ["r20", "r21"])

    def test_publish_proceeds_with_isolated_rows(self) -> None:
        with CoolantApplication(":memory:") as app:
            result = app.publish(self.rows, "row-r7", "v1")
        self.assertTrue(result["created"])
        self.assertEqual(result["quarantined_rows"], 2)
        self.assertEqual(
            {item["rack_id"] for item in result["isolated_racks"]}, {"r20", "r21"}
        )

    def test_publish_without_valid_readings_is_rejected(self) -> None:
        bad = [row for row in self.rows if row["rack_id"] == "r20"]
        with CoolantApplication(":memory:") as app:
            with self.assertRaises(ValueError):
                app.publish(bad, "row-r7", "v1")

    def test_shuffle_offset_and_resend_keep_canonical_result(self) -> None:
        base_diagnosis, base_plan, _ = analyze(self.rows)
        shuffled_diagnosis, shuffled_plan, _ = analyze(list(reversed(self.rows)))
        self.assertEqual(shuffled_diagnosis.as_dict(), base_diagnosis.as_dict())
        self.assertEqual(shuffled_plan.as_dict(), base_plan.as_dict())
        offset_diagnosis, offset_plan, _ = analyze(
            shifted_rows(self.rows, Decimal("1000000"))
        )
        self.assertEqual(offset_diagnosis.as_dict(), base_diagnosis.as_dict())
        self.assertEqual(offset_plan.as_dict(), base_plan.as_dict())
        resent_diagnosis, resent_plan, _ = analyze(self.rows + list(self.rows))
        self.assertEqual(resent_diagnosis.as_dict(), base_diagnosis.as_dict())
        self.assertEqual(resent_plan.plan_id, base_plan.plan_id)

    def test_intake_reports_isolated_racks(self) -> None:
        result = ManifoldIntake().ingest(self.rows)
        isolated = {item.rack_id: item.reason for item in result.isolated_racks}
        self.assertEqual(
            isolated, {"r20": "invalid_reading", "r21": "same_revision_conflict"}
        )

    def test_conflict_resolution_is_order_independent(self) -> None:
        forward = ManifoldIntake().ingest(self.rows)
        backward = ManifoldIntake().ingest(list(reversed(self.rows)))
        signature = lambda reading: (  # noqa: E731
            reading.identity(),
            str(reading.main_return_c),
            str(reading.reference_return_c),
        )
        self.assertEqual(
            [signature(item) for item in forward.readings],
            [signature(item) for item in backward.readings],
        )


if __name__ == "__main__":
    unittest.main()
