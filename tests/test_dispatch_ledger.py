from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from coolantproof.capacity_policy import PlannedAction, plan_identity
from coolantproof.capacity_policy import CapacityPlan
from coolantproof.dispatch_ledger import DispatchLedger, LedgerConflict, OrderNotClaimable


def plan(generation: str = "v1") -> CapacityPlan:
    actions = (
        PlannedAction("r17", "reduce_capacity", Decimal("10"), "ok"),
        PlannedAction("r19", "collect_reference", Decimal(0), "missing"),
    )
    return CapacityPlan(
        plan_identity("row-r7", generation, "scoped", actions),
        "row-r7",
        generation,
        "scoped",
        "partial",
        Decimal("10"),
        ("r17",),
        ("r19",),
        actions,
    )


class TestDispatchLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = DispatchLedger(Path(self.temp.name) / "ledger.sqlite3")
        self.ledger.publish_generation("v1", "row-r7", {"rows": [1]})
        self.ledger.activate("v1")

    def tearDown(self) -> None:
        self.ledger.close()
        self.temp.cleanup()

    def test_identical_generation_is_idempotent(self) -> None:
        created = self.ledger.publish_generation("v1", "row-r7", {"rows": [1]})
        self.assertFalse(created)

    def test_same_generation_different_payload_conflicts(self) -> None:
        with self.assertRaises(LedgerConflict):
            self.ledger.publish_generation("v1", "row-r7", {"rows": [2]})

    def test_activation_rolls_back_to_prior_generation(self) -> None:
        self.ledger.publish_generation("v2", "row-r7", {"rows": [2]}, "v1")
        self.ledger.activate("v2")
        self.ledger.activate("v1")
        self.assertEqual(self.ledger.active_generation(), "v1")

    def test_order_can_be_completed_once(self) -> None:
        current = plan()
        self.ledger.save_plan(current)
        order = self.ledger.create_orders(current)[0]
        claimed = self.ledger.claim(order.order_id, "v1", "r17", "operator")
        done = self.ledger.complete(order.order_id, "verified")
        again = self.ledger.complete(order.order_id, "verified")
        self.assertEqual(claimed.status, "claimed")
        self.assertEqual(done.status, "completed")
        self.assertEqual(done.as_dict(), again.as_dict())

    def test_wrong_scope_cannot_be_claimed(self) -> None:
        current = plan()
        self.ledger.save_plan(current)
        order = self.ledger.create_orders(current)[0]
        with self.assertRaises(OrderNotClaimable):
            self.ledger.claim(order.order_id, "v1", "r18", "operator")

    def test_rollback_blocks_unclaimed_order(self) -> None:
        self.ledger.publish_generation("v0", "row-r7", {"rows": [0]})
        current = plan()
        self.ledger.save_plan(current)
        order = self.ledger.create_orders(current)[0]
        self.ledger.activate("v0")
        with self.assertRaises(OrderNotClaimable):
            self.ledger.claim(order.order_id, "v1", "r17", "operator")

    def test_completion_with_different_result_conflicts(self) -> None:
        current = plan()
        self.ledger.save_plan(current)
        order = self.ledger.create_orders(current)[0]
        self.ledger.claim(order.order_id, "v1", "r17", "operator")
        self.ledger.complete(order.order_id, "first")
        with self.assertRaises(LedgerConflict):
            self.ledger.complete(order.order_id, "second")


if __name__ == "__main__":
    unittest.main()
