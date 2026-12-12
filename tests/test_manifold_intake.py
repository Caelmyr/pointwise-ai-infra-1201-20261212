from __future__ import annotations

import unittest

from coolantproof.manifold_intake import ManifoldIntake


def row(**changes: object) -> dict[str, object]:
    base = {
        "rack_id": "r17",
        "captured_at": "2026-12-12T02:00:00+08:00",
        "supply_c": "30 C",
        "main_return_c": "34 C",
        "reference_return_c": "34 C",
        "flow_lpm": "20 L/min",
        "source": "branch",
        "revision": 1,
    }
    base.update(changes)
    return base


class TestManifoldIntake(unittest.TestCase):
    def setUp(self) -> None:
        self.service = ManifoldIntake()

    def test_units_and_time_are_normalized(self) -> None:
        reading = self.service.ingest([row()]).readings[0]
        self.assertEqual(str(reading.supply_c), "30")
        self.assertEqual(str(reading.flow_lpm), "20")
        self.assertEqual(reading.captured_at, "2026-12-11T18:00:00Z")

    def test_missing_reference_is_preserved(self) -> None:
        result = self.service.ingest([row(reference_return_c="-")])
        self.assertTrue(result.ok)
        self.assertIsNone(result.readings[0].reference_return_c)

    def test_required_missing_value_is_quarantined(self) -> None:
        result = self.service.ingest([row(main_return_c="N/A")])
        self.assertEqual(len(result.readings), 0)
        self.assertEqual(result.issues[0].code, "invalid_reading")

    def test_negative_flow_is_rejected(self) -> None:
        result = self.service.ingest([row(flow_lpm="-1")])
        self.assertEqual(result.quarantined_rows, 1)
        self.assertIn("negative", result.issues[0].detail)

    def test_non_finite_value_is_quarantined(self) -> None:
        result = self.service.ingest([row(supply_c="Infinity")])
        self.assertEqual(result.quarantined_rows, 1)
        self.assertIn("not_finite", result.issues[0].detail)

    def test_equal_revision_duplicate_is_idempotent(self) -> None:
        result = self.service.ingest([row(), row()])
        self.assertEqual(len(result.readings), 1)
        self.assertEqual(result.issues, ())

    def test_conflicting_equal_revision_is_reported(self) -> None:
        result = self.service.ingest([row(), row(main_return_c="35")])
        self.assertEqual(len(result.readings), 1)
        self.assertEqual(result.issues[0].code, "same_revision_conflict")

    def test_next_revision_replaces_old_value(self) -> None:
        result = self.service.ingest(
            [row(), row(main_return_c="35", revision=2)]
        )
        self.assertEqual(str(result.readings[0].main_return_c), "35")
        self.assertEqual(result.issues, ())


if __name__ == "__main__":
    unittest.main()
