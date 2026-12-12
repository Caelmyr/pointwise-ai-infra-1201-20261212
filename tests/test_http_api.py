from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from coolantproof.app import CoolantApplication
from coolantproof.http_api import build_server
from coolantproof.invariant_probe import scenario_rows


class TestHttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = CoolantApplication(":memory:")
        cls.server = build_server(cls.app, "127.0.0.1", 0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.app.close()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def get(self, path: str) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(self._url(path), timeout=2) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def post(self, path: str, payload: dict) -> tuple[int, dict]:
        request = urllib.request.Request(
            self._url(path),
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_health_routes_and_state(self) -> None:
        status, body = self.get("/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        status, body = self.get("/routes")
        self.assertEqual(status, 200)
        paths = {route["path"] for route in body["routes"]}
        self.assertIn("/api/readings/diagnose", paths)
        self.assertIn("/api/orders/{id}/claim", paths)
        self.assertIn("/api/orders/{id}/complete", paths)

    def test_diagnose_claim_complete_contract(self) -> None:
        status, body = self.post(
            "/api/readings/diagnose",
            {
                "row_id": "row-r7",
                "generation": "v1",
                "strategy": "scoped",
                "rows": scenario_rows(),
            },
        )
        self.assertEqual(status, 201, body)
        self.assertEqual(body["plan"]["signed_capacity_kw"], "30.000")
        self.assertEqual(body["diagnosis"]["isolated_racks"], ["r20", "r21"])
        orders = {
            f"{o['rack_id']}:{o['action']}": o for o in body["orders"]
        }
        r17 = orders["r17:reduce_capacity"]

        # claim requires the action and rejects mismatches
        status, _ = self.post(
            f"/api/orders/{r17['order_id']}/claim",
            {"generation": "v1", "rack_id": "r17", "worker": "night-shift"},
        )
        self.assertEqual(status, 409)
        status, _ = self.post(
            f"/api/orders/{r17['order_id']}/claim",
            {
                "generation": "v1",
                "rack_id": "r17",
                "worker": "night-shift",
                "action": "inspect_probe",
            },
        )
        self.assertEqual(status, 409)
        status, claimed = self.post(
            f"/api/orders/{r17['order_id']}/claim",
            {
                "generation": "v1",
                "rack_id": "r17",
                "worker": "night-shift",
                "action": "reduce_capacity",
            },
        )
        self.assertEqual(status, 200, claimed)
        receipt = claimed["claim_receipt"]
        self.assertTrue(receipt)

        # completion must carry the matching claim receipt
        status, _ = self.post(
            f"/api/orders/{r17['order_id']}/complete",
            {"note": "capacity-reduced-and-verified"},
        )
        self.assertEqual(status, 409)
        status, _ = self.post(
            f"/api/orders/{r17['order_id']}/complete",
            {"note": "capacity-reduced-and-verified", "receipt": "claim-forged"},
        )
        self.assertEqual(status, 409)
        status, done = self.post(
            f"/api/orders/{r17['order_id']}/complete",
            {"note": "capacity-reduced-and-verified", "receipt": receipt},
        )
        self.assertEqual(status, 200, done)
        self.assertEqual(done["status"], "completed")

        # identical resend returns the original record
        status, again = self.post(
            f"/api/orders/{r17['order_id']}/complete",
            {"note": "capacity-reduced-and-verified", "receipt": receipt},
        )
        self.assertEqual(status, 200)
        self.assertEqual(again, done)

        # the completed order stays queryable with its receipt
        status, restored = self.get(f"/api/orders/{r17['order_id']}")
        self.assertEqual(status, 200)
        self.assertEqual(restored["claim_receipt"], receipt)
        self.assertEqual(restored["status"], "completed")


if __name__ == "__main__":
    unittest.main()
