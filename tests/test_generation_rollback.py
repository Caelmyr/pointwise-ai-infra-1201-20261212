from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from coolantproof.app import CoolantApplication
from coolantproof.dispatch_ledger import LedgerConflict, OrderNotClaimable
from coolantproof.invariant_probe import scenario_rows


class TestGenerationRollback(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp.name) / "rollback.sqlite3")
        self.app = CoolantApplication(self.db)
        self.rows = scenario_rows()
        self.app.publish(self.rows, "row-r7", "v0")
        result = self.app.publish_and_plan(
            self.rows, "row-r7", "v1", strategy="scoped", parent="v0"
        )
        self.orders = {f"{o['rack_id']}:{o['action']}": o for o in result["orders"]}

    def tearDown(self) -> None:
        self.app.close()
        self.temp.cleanup()

    def test_rollback_flow_with_receipts(self) -> None:
        r17 = self.orders["r17:reduce_capacity"]
        r18 = self.orders["r18:inspect_probe"]
        r19 = self.orders["r19:collect_reference"]

        claimed = self.app.claim(
            r17["order_id"], "v1", "r17", "night-shift", "reduce_capacity"
        )
        receipt = claimed["claim_receipt"]
        self.assertTrue(receipt)

        with self.assertRaises(OrderNotClaimable):
            self.app.claim(r18["order_id"], "v1", "r17", "night-shift", "inspect_probe")
        with self.assertRaises(OrderNotClaimable):
            self.app.claim(
                r18["order_id"], "v1", "r18", "night-shift", "reduce_capacity"
            )

        self.app.activate("v0")
        with self.assertRaises(OrderNotClaimable):
            self.app.claim(r18["order_id"], "v1", "r18", "night-shift", "inspect_probe")
        with self.assertRaises(OrderNotClaimable):
            self.app.claim(
                r19["order_id"], "v1", "r19", "night-shift", "collect_reference"
            )

        with self.assertRaises(OrderNotClaimable):
            self.app.complete(r17["order_id"], "forged", "claim-forged")
        untouched = self.app.get_order(r17["order_id"])
        self.assertEqual(untouched["status"], "claimed")
        self.assertIsNone(untouched["completion_note"])

        done = self.app.complete(
            r17["order_id"], "capacity-reduced-and-verified", receipt
        )
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["generation"], "v1")

        again = self.app.complete(
            r17["order_id"], "capacity-reduced-and-verified", receipt
        )
        self.assertEqual(again, done)
        with self.assertRaises(LedgerConflict):
            self.app.complete(r17["order_id"], "different-note", receipt)

        result = self.app.publish_and_plan(
            self.rows, "row-r7", "v2", strategy="scoped", parent="v1"
        )
        self.assertTrue(all(o["generation"] == "v2" for o in result["orders"]))
        orders_v2 = {f"{o['rack_id']}:{o['action']}": o for o in result["orders"]}
        claimed_v2 = self.app.claim(
            orders_v2["r18:inspect_probe"]["order_id"],
            "v2",
            "r18",
            "night-shift",
            "inspect_probe",
        )
        self.assertEqual(claimed_v2["status"], "claimed")
        with self.assertRaises(OrderNotClaimable):
            self.app.claim(
                r19["order_id"], "v1", "r19", "night-shift", "collect_reference"
            )

        restored = self.app.get_order(r17["order_id"])
        self.assertEqual(restored["claim_receipt"], receipt)
        self.assertEqual(restored["status"], "completed")

    def test_reopen_restores_receipts_and_capacity(self) -> None:
        r17 = self.orders["r17:reduce_capacity"]
        claimed = self.app.claim(
            r17["order_id"], "v1", "r17", "night-shift", "reduce_capacity"
        )
        self.app.complete(
            r17["order_id"], "capacity-reduced-and-verified", claimed["claim_receipt"]
        )
        brief = self.app.workorders.station_brief().as_dict()
        self.app.close()

        self.app = CoolantApplication(self.db)
        restored = self.app.get_order(r17["order_id"])
        self.assertEqual(restored["status"], "completed")
        self.assertEqual(restored["claim_receipt"], claimed["claim_receipt"])
        self.assertEqual(restored["completion_note"], "capacity-reduced-and-verified")
        reopened_brief = self.app.workorders.station_brief().as_dict()
        self.assertEqual(reopened_brief["signed_capacity_kw"], brief["signed_capacity_kw"])

    def test_plan_identity_is_stable_across_repeated_planning(self) -> None:
        _, first, _ = self.app.analyze(self.rows, "row-r7", "v9", "scoped")
        _, second, _ = self.app.analyze(self.rows, "row-r7", "v9", "scoped")
        self.assertEqual(first.plan_id, second.plan_id)


if __name__ == "__main__":
    unittest.main()
