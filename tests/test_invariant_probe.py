from __future__ import annotations

import threading
import unittest
import urllib.request

from coolantproof.app import CoolantApplication
from coolantproof.http_api import build_server
from coolantproof.invariant_probe import InvariantProbe, analyze, scenario_rows
from coolantproof.invariant_probe.probe import check_batches, check_gain, check_shift


class TestInvariantProbe(unittest.TestCase):
    def test_offset_and_reversed_order_do_not_change_diagnosis(self) -> None:
        self.assertTrue(check_shift(scenario_rows()).passed)

    def test_positive_gain_scales_exact_pair_difference(self) -> None:
        from decimal import Decimal

        self.assertTrue(check_gain(scenario_rows(), Decimal("1.25")).passed)

    def test_arbitrary_chunking_preserves_evidence(self) -> None:
        self.assertTrue(check_batches(scenario_rows(), 2).passed)

    def test_fuzz_repeats_core_invariants(self) -> None:
        result = InvariantProbe().fuzz(3)
        self.assertTrue(result.passed)
        self.assertGreaterEqual(len(result.checks), 9)

    def test_wait_and_scoped_have_distinct_capacity(self) -> None:
        result = analyze(scenario_rows(), "row-r7", "v1", "scoped")
        self.assertEqual(result["wait"]["signed_capacity_kw"], "0")
        self.assertNotEqual(
            result["wait"]["signed_capacity_kw"],
            result["scoped"]["signed_capacity_kw"],
        )

    def test_benchmark_reports_bounded_shape(self) -> None:
        result = InvariantProbe().bench(40)
        self.assertEqual(result["items"], 40)
        self.assertGreater(result["throughput_per_second"], 0)
        self.assertGreater(result["peak_memory_bytes"], 0)

    def test_http_health_smoke(self) -> None:
        with CoolantApplication(":memory:") as app:
            server = build_server(app, "127.0.0.1", 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as response:
                self.assertEqual(response.status, 200)
            server.shutdown()
            server.server_close()
            thread.join(timeout=1)


if __name__ == "__main__":
    unittest.main()
