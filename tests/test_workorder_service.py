from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from coolantproof.capacity_policy import CapacityPlan, PlannedAction, plan_identity
from coolantproof.dispatch_ledger import DispatchLedger
from coolantproof.workorder_service import ClaimTicket, CompletionTicket, WorkOrderService


def make_plan() -> CapacityPlan:
    actions = (
        PlannedAction("r17", "reduce_capacity", Decimal("10"), "heat"),
        PlannedAction("r18", "inspect_probe", Decimal("2"), "bias"),
    )
    return CapacityPlan(
        plan_identity("row-r7", "v1", "scoped", actions),
        "row-r7",
        "v1",
        "scoped",
        "fully_released",
        Decimal("12"),
        ("r17", "r18"),
        (),
        actions,
    )


class TestWorkOrderService(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = DispatchLedger(Path(self.temp.name) / "work.sqlite3")
        self.ledger.publish_generation("v1", "row-r7", {"rows": [1]})
        self.ledger.activate("v1")
        self.service = WorkOrderService(self.ledger)

    def tearDown(self) -> None:
        self.ledger.close()
        self.temp.cleanup()

    def test_issue_creates_scoped_orders(self) -> None:
        orders = self.service.issue(make_plan())
        self.assertEqual([item.rack_id for item in orders], ["r17", "r18"])
        self.assertTrue(all(item.status == "pending" for item in orders))

    def test_claim_returns_stable_receipt(self) -> None:
        order = self.service.issue(make_plan())[0]
        ticket = ClaimTicket(order.order_id, "v1", "r17", "station-a")
        first = self.service.claim(ticket)
        second = self.service.claim(ticket)
        self.assertEqual(first.claim_receipt, second.claim_receipt)

    def test_completion_is_idempotent(self) -> None:
        order = self.service.issue(make_plan())[0]
        self.service.claim(ClaimTicket(order.order_id, "v1", "r17", "station-a"))
        first = self.service.complete(CompletionTicket(order.order_id, "done"))
        second = self.service.complete(CompletionTicket(order.order_id, "done"))
        self.assertEqual(first, second)

    def test_claim_check_reports_missing_order(self) -> None:
        decision = self.service.check_claim(
            ClaimTicket("missing", "v1", "r17", "station-a")
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "not_found")

    def test_completion_requires_claim(self) -> None:
        order = self.service.issue(make_plan())[0]
        decision = self.service.check_completion(
            CompletionTicket(order.order_id, "done")
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, "not_completable")

    def test_pending_tickets_exclude_claimed_orders(self) -> None:
        orders = self.service.issue(make_plan())
        self.service.claim(ClaimTicket(orders[0].order_id, "v1", "r17", "station-a"))
        tickets = self.service.tickets_for(self.service.pending())
        self.assertEqual([item.rack_id for item in tickets], ["r18"])

    def test_completed_receipt_survives_reopen(self) -> None:
        path = Path(self.temp.name) / "reopen.sqlite3"
        with DispatchLedger(path) as ledger:
            ledger.publish_generation("v1", "row-r7", {"rows": [1]})
            ledger.activate("v1")
            service = WorkOrderService(ledger)
            order = service.issue(make_plan())[0]
            service.claim(ClaimTicket(order.order_id, "v1", "r17", "station-a"))
            completed = service.complete(CompletionTicket(order.order_id, "done"))
        with DispatchLedger(path) as reopened:
            restored = WorkOrderService(reopened).inspect(completed.order_id)
        self.assertEqual(restored, completed)
        self.assertEqual(restored.status, "completed")


if __name__ == "__main__":
    unittest.main()
