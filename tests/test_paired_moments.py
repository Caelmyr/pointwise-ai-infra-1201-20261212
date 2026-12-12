from __future__ import annotations

import unittest
from decimal import Decimal

from coolantproof.paired_moments import (
    PairedMoments,
    complete_pair_count,
    paired_rise,
    relative_spread,
    scale_rise,
    separation_extremes,
)


class MomentReading:
    def __init__(self, supply: str, main: str, reference: str | None = None) -> None:
        self.supply_c = Decimal(supply)
        self.main_return_c = Decimal(main)
        self.reference_return_c = None if reference is None else Decimal(reference)
        self.rack_id = "r17"
        self.captured_at = "2026-12-12T00:00:00Z"
        self.flow_lpm = Decimal(20)
        self.source = "branch"
        self.revision = 1


class TestPairedMoments(unittest.TestCase):
    def test_pair_difference_uses_same_observation(self) -> None:
        self.assertEqual(paired_rise(Decimal("30"), Decimal("34")), Decimal("4"))

    def test_large_offset_does_not_hide_tiny_variation(self) -> None:
        rows = (
            MomentReading("1000000", "1000004"),
            MomentReading("1000000", "1000006"),
        )
        result = PairedMoments().main(rows)
        self.assertEqual(result.mean, Decimal("5"))
        self.assertEqual(result.variance, Decimal("1"))

    def test_empty_series_is_explicit(self) -> None:
        result = PairedMoments().main(())
        self.assertEqual(result.status, "empty")
        self.assertEqual(result.count, 0)

    def test_constant_series_has_zero_variance(self) -> None:
        rows = (
            MomentReading("30", "34"),
            MomentReading("31", "35"),
        )
        result = PairedMoments().main(rows)
        self.assertEqual(result.status, "constant")
        self.assertEqual(result.variance, Decimal(0))

    def test_reference_moments_ignore_missing_support(self) -> None:
        rows = (
            MomentReading("30", "34", "34"),
            MomentReading("30", "34"),
        )
        main, reference = PairedMoments().both(rows)
        self.assertEqual(main.count, 2)
        self.assertEqual(reference.count, 1)

    def test_positive_gain_scales_rise(self) -> None:
        self.assertEqual(scale_rise(Decimal("4"), Decimal("1.5")), Decimal("6"))

    def test_relative_spread_has_zero_floor(self) -> None:
        summary = PairedMoments().main((MomentReading("30", "30"),))
        self.assertEqual(relative_spread(summary), Decimal(0))

    def test_incomplete_pair_is_not_counted_as_complete(self) -> None:
        rows = (
            MomentReading("30", "34", "34"),
            MomentReading("30", "34"),
        )
        self.assertEqual(complete_pair_count(rows), 1)

    def test_separation_extremes_preserve_direction(self) -> None:
        rows = (
            MomentReading("30", "36", "32"),
            MomentReading("30", "35", "33"),
        )
        self.assertEqual(
            separation_extremes(rows), (Decimal("2"), Decimal("4"))
        )


if __name__ == "__main__":
    unittest.main()
