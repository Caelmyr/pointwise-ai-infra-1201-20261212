from __future__ import annotations

import unittest
from decimal import Decimal

from coolantproof.capacity_policy import CapacityPlanner
from coolantproof.cooling_diagnosis import RackDiagnosis, Diagnosis


def diagnosis() -> Diagnosis:
    racks = (
        RackDiagnosis(
            "r17", "heat_load", "reduce_capacity", Decimal("4"), Decimal("4"), Decimal("10"), "ok"
        ),
        RackDiagnosis(
            "r18", "probe_bias", "inspect_probe", Decimal("6"), Decimal("2"), Decimal("5"), "ok"
        ),
        RackDiagnosis(
            "r19", "missing_reference", "collect_reference", Decimal("5"), None, Decimal(0), "missing"
        ),
    )
    return Diagnosis("row-r7", "v1", racks, 2, 3, "partial", (("heat_load", 1),))


class TestCapacityPolicy(unittest.TestCase):
    def setUp(self) -> None:
        self.planner = CapacityPlanner()

    def test_wait_signs_no_capacity(self) -> None:
        plan = self.planner.plan(diagnosis(), "wait")
        self.assertEqual(plan.signed_capacity_kw, Decimal(0))
        self.assertEqual(plan.released_racks, ())

    def test_wait_holds_all_racks(self) -> None:
        plan = self.planner.plan(diagnosis(), "wait")
        self.assertEqual(plan.held_racks, ("r17", "r18", "r19"))
        self.assertEqual(plan.actions[0].action, "row_baseline")

    def test_scoped_signs_supported_racks(self) -> None:
        plan = self.planner.plan(diagnosis(), "scoped")
        self.assertEqual(plan.signed_capacity_kw, Decimal("15"))
        self.assertEqual(plan.released_racks, ("r17", "r18"))
        self.assertEqual(plan.held_racks, ("r19",))

    def test_scoped_retains_one_action_per_rack(self) -> None:
        plan = self.planner.plan(diagnosis(), "scoped")
        self.assertEqual(
            [item.action for item in plan.actions],
            ["reduce_capacity", "inspect_probe", "collect_reference"],
        )

    def test_plan_identity_is_deterministic(self) -> None:
        first = self.planner.plan(diagnosis(), "scoped")
        second = self.planner.plan(diagnosis(), "scoped")
        self.assertEqual(first.plan_id, second.plan_id)

    def test_unknown_strategy_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.planner.plan(diagnosis(), "automatic")

    def test_alternatives_expose_real_delivery_difference(self) -> None:
        wait, scoped = self.planner.alternatives(diagnosis())
        self.assertNotEqual(wait.signed_capacity_kw, scoped.signed_capacity_kw)
        self.assertIn("2 racks", self.planner.describe(scoped))


if __name__ == "__main__":
    unittest.main()
