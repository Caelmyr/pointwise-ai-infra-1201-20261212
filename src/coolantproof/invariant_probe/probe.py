from __future__ import annotations

import random
import time
import tracemalloc
from decimal import Decimal, InvalidOperation
from typing import Any

from coolantproof.capacity_policy import CapacityPlanner
from coolantproof.cooling_diagnosis import CoolingDiagnoser
from coolantproof.evidence_scope import apply_positive_gain
from coolantproof.manifold_intake import ManifoldIntake
from coolantproof.paired_moments import paired_rise, summarize

from .contracts import FuzzResult, ProbeCheck


def scenario_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    definitions = {
        "r17": ("4.0", "4.0"),
        "r18": ("6.0", "2.0"),
        "r19": ("5.0", None),
    }
    for rack, (main, reference) in definitions.items():
        for index in range(4):
            rows.append(
                {
                    "rack_id": rack,
                    "captured_at": f"2026-12-12T02:0{index}:00+08:00",
                    "supply_c": "30",
                    "main_return_c": str(Decimal("30") + Decimal(main)),
                    "reference_return_c": None
                    if reference is None
                    else str(Decimal("30") + Decimal(reference)),
                    "flow_lpm": "20",
                    "source": "branch",
                    "revision": 1,
                }
            )
    # r20 ships one invalid required reading; the item must be isolated
    # without affecting the rest of the row.
    rows.append(
        {
            "rack_id": "r20",
            "captured_at": "2026-12-12T02:02:00+08:00",
            "supply_c": "30",
            "main_return_c": "N/A",
            "reference_return_c": "35",
            "flow_lpm": "20",
            "source": "branch",
            "revision": 1,
        }
    )
    # r21 resends the same key and revision with a different value; the
    # conflict must isolate the rack rather than silently overwrite.
    for value in ("35", "35.5"):
        rows.append(
            {
                "rack_id": "r21",
                "captured_at": "2026-12-12T02:03:00+08:00",
                "supply_c": "30",
                "main_return_c": value,
                "reference_return_c": value,
                "flow_lpm": "20",
                "source": "branch",
                "revision": 1,
            }
        )
    return rows


def _shift_value(value: Any, offset: Decimal) -> Any:
    try:
        return str(Decimal(str(value)) + offset)
    except (InvalidOperation, ValueError):
        return value


def shifted_rows(rows: list[dict[str, Any]], offset: Decimal) -> list[dict[str, Any]]:
    shifted = []
    for row in reversed(rows):
        copy = dict(row)
        copy["supply_c"] = _shift_value(copy["supply_c"], offset)
        copy["main_return_c"] = _shift_value(copy["main_return_c"], offset)
        if row["reference_return_c"] is not None:
            copy["reference_return_c"] = _shift_value(
                copy["reference_return_c"], offset
            )
        shifted.append(copy)
    return shifted


def analyze(
    rows: list[dict[str, Any]],
    row_id: str,
    generation: str,
    strategy: str,
) -> dict[str, object]:
    intake = ManifoldIntake()
    result = intake.ingest(rows)
    diagnoser = CoolingDiagnoser()
    diagnosis = diagnoser.evaluate(
        row_id,
        generation,
        intake.by_rack(result),
        isolated=result.isolated_racks,
    )
    planner = CapacityPlanner()
    wait, scoped = planner.alternatives(diagnosis)
    selected = scoped if strategy == "scoped" else wait
    return {
        "accepted": len(result.readings),
        "issues": [issue.as_dict() for issue in result.issues],
        "isolated_racks": [item.as_dict() for item in result.isolated_racks],
        "diagnosis": diagnosis.as_dict(),
        "wait": wait.as_dict(),
        "scoped": scoped.as_dict(),
        "selected": selected.as_dict(),
    }


def check_shift(rows: list[dict[str, Any]]) -> ProbeCheck:
    base = analyze(rows, "row-r7", "v1", "scoped")
    moved = analyze(shifted_rows(rows, Decimal("1000000")), "row-r7", "v1", "scoped")
    passed = base["diagnosis"] == moved["diagnosis"] and base["selected"] == moved["selected"]
    return ProbeCheck(
        "translation_and_order",
        passed,
        "diagnosis remains identical after a common temperature offset and reversed rows",
    )


def check_gain(rows: list[dict[str, Any]], gain: Decimal) -> ProbeCheck:
    intake = ManifoldIntake()
    parsed = intake.ingest(rows).readings
    before = summarize(paired_rise(item.supply_c, item.main_return_c) for item in parsed)
    after = summarize(
        paired_rise(item.supply_c, item.main_return_c)
        for item in apply_positive_gain(parsed, gain)
    )
    expected = gain * before.mean
    passed = after.mean == expected
    return ProbeCheck(
        "positive_gain",
        passed,
        f"scaled mean {after.mean} equals expected {expected}",
    )


def check_batches(rows: list[dict[str, Any]], chunk_size: int) -> ProbeCheck:
    intake = ManifoldIntake()
    complete = intake.ingest(rows)
    partial = []
    for start in range(0, len(rows), chunk_size):
        partial.extend(intake.ingest(rows[start : start + chunk_size]).readings)
    combined = intake.ingest(
        [
            {
                "rack_id": item.rack_id,
                "captured_at": item.captured_at,
                "supply_c": str(item.supply_c),
                "main_return_c": str(item.main_return_c),
                "reference_return_c": None
                if item.reference_return_c is None
                else str(item.reference_return_c),
                "flow_lpm": str(item.flow_lpm),
                "source": item.source,
                "revision": item.revision,
            }
            for item in partial
        ]
    )
    passed = tuple(item.identity() for item in complete.readings) == tuple(
        item.identity() for item in combined.readings
    )
    return ProbeCheck(
        "chunked_arrival",
        passed,
        f"chunk size {chunk_size} preserves the canonical reading set",
    )


def run_fuzz(iterations: int = 40, seed: int = 1698) -> FuzzResult:
    if iterations < 1:
        raise ValueError("iterations must be positive")
    rng = random.Random(seed)
    checks: list[ProbeCheck] = []
    for index in range(iterations):
        rows = scenario_rows()
        rng.shuffle(rows)
        chunk = rng.randint(1, 6)
        checks.append(check_batches(rows, chunk))
        checks.append(check_shift(rows))
        checks.append(check_gain(rows, Decimal("1.25")))
        if index == 0:
            moved = analyze(shifted_rows(rows, Decimal("1000")), "row-r7", "v1", "wait")
            checks.append(
                ProbeCheck(
                    "strategy_difference",
                    moved["wait"] != moved["scoped"]
                    and moved["wait"]["signed_capacity_kw"] == "0",
                    "the hold strategy signs less capacity than scoped delivery",
                )
            )
    return FuzzResult(iterations, tuple(checks))


def benchmark(items: int = 2000) -> dict[str, float | int]:
    if items < 10:
        raise ValueError("items must be at least 10")
    rows = []
    for index in range(items):
        rise = Decimal(index % 7) / Decimal(10)
        rows.append(
            {
                "rack_id": f"r{index % 16}",
                "captured_at": f"2026-12-12T03:{(index // 60) % 60:02d}:{index % 60:02d}Z",
                "supply_c": "30",
                "main_return_c": str(Decimal("30") + rise),
                "reference_return_c": str(Decimal("30") + rise),
                "flow_lpm": "20",
                "source": f"s{index % 4}",
                "revision": 1,
            }
        )
    tracemalloc.start()
    start = time.perf_counter()
    batch_size = 50
    latencies = []
    for offset in range(0, len(rows), batch_size):
        tick = time.perf_counter()
        analyze(rows[offset : offset + batch_size], "bench", "v1", "scoped")
        latencies.append((time.perf_counter() - tick) * 1000)
    elapsed = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(latencies)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    return {
        "items": items,
        "elapsed_seconds": round(elapsed, 6),
        "throughput_per_second": round(items / elapsed, 3),
        "p95_batch_ms": round(p95, 6),
        "peak_memory_bytes": peak,
    }


class InvariantProbe:
    def scenario(self) -> list[dict[str, Any]]:
        return scenario_rows()

    def compare(self, strategy: str = "scoped") -> dict[str, object]:
        return analyze(self.scenario(), "row-r7", "v1", strategy)

    def fuzz(self, iterations: int = 40) -> FuzzResult:
        return run_fuzz(iterations)

    def bench(self, items: int = 2000) -> dict[str, float | int]:
        return benchmark(items)
