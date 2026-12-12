"""Repeatable public acceptance runs.

Result A proves that shuffled, chunked, resent, offset and gained readings
produce the same canonical classification, evidence scope and capacity plan,
and that invalid or conflicting items are isolated per rack.

Result B drives the real work-order entries through generation rollback:
only the active generation and the matching rack/action can be claimed, a
claimed order completes at its original generation after a legal rollback,
and receipts plus capacity state survive a database reopen.
"""

from __future__ import annotations

import random
import tempfile
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .app import CoolantApplication, reading_payload
from .invariant_probe import scenario_rows, shifted_rows
from .manifold_intake import IsolatedRack, ManifoldIntake

ROW_ID = "row-r7"
GENERATION = "v1"


def _check(name: str, passed: bool, detail: str = "") -> dict[str, object]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def _fails(action: Callable[[], object]) -> bool:
    try:
        action()
    except Exception:
        return True
    return False


def _analyze_rows(
    rows: list[dict[str, Any]], strategy: str = "scoped"
) -> tuple[Any, Any]:
    with CoolantApplication(":memory:") as app:
        diagnosis, plan, _ = app.analyze(rows, ROW_ID, GENERATION, strategy)
    return diagnosis, plan


def _staged_analyze(
    rows: list[dict[str, Any]], chunk_size: int, strategy: str = "scoped"
) -> tuple[Any, Any]:
    """Accumulate chunked arrivals (readings and quarantine records)."""
    intake = ManifoldIntake()
    pool = []
    isolated: dict[str, IsolatedRack] = {}
    for start in range(0, len(rows), chunk_size):
        result = intake.ingest(rows[start : start + chunk_size])
        pool.extend(result.readings)
        for item in result.isolated_racks:
            isolated[item.rack_id] = item
    merged = intake.ingest([reading_payload(item) for item in pool])
    for item in merged.isolated_racks:
        isolated[item.rack_id] = item
    with CoolantApplication(":memory:") as app:
        diagnosis = app.diagnoser.evaluate(
            ROW_ID,
            GENERATION,
            intake.by_rack(merged),
            isolated=tuple(isolated.values()),
        )
        plan = app.planner.plan(diagnosis, strategy)
    return diagnosis, plan


def _gain_rows(rows: list[dict[str, Any]], gain: Decimal) -> list[dict[str, Any]]:
    gained = []
    for row in rows:
        copy = dict(row)
        for field in ("supply_c", "main_return_c", "reference_return_c"):
            value = copy.get(field)
            if value is None:
                continue
            try:
                copy[field] = str(Decimal(str(value)) * gain)
            except (InvalidOperation, ValueError):
                pass
        gained.append(copy)
    return gained


def run_result_a() -> dict[str, Any]:
    rows = scenario_rows()
    base_diagnosis, base_plan = _analyze_rows(rows)
    base_racks = {item.rack_id: item for item in base_diagnosis.racks}
    checks: list[dict[str, object]] = []

    checks.append(
        _check(
            "scoped_signs_30kw",
            base_plan.signed_capacity_kw == Decimal("30.000"),
            f"signed_capacity_kw={base_plan.signed_capacity_kw}",
        )
    )
    checks.append(
        _check(
            "scoped_scope",
            base_plan.released_racks == ("r17", "r18")
            and base_plan.held_racks == ("r19", "r20", "r21"),
            f"released={base_plan.released_racks} held={base_plan.held_racks}",
        )
    )
    _, wait_plan = _analyze_rows(rows, "wait")
    checks.append(
        _check(
            "wait_signs_zero_with_one_baseline_order",
            wait_plan.signed_capacity_kw == Decimal(0)
            and len(wait_plan.actions) == 1
            and wait_plan.actions[0].action == "row_baseline",
            f"actions={len(wait_plan.actions)}",
        )
    )
    expected = {
        "r17": "heat_load",
        "r18": "probe_bias",
        "r19": "missing_reference",
        "r20": "isolated",
        "r21": "isolated",
    }
    actual = {rack: item.status for rack, item in base_racks.items()}
    checks.append(
        _check("classification", actual == expected, f"classification={actual}")
    )
    checks.append(
        _check(
            "isolation_reasons",
            base_racks["r20"].reason == "invalid_reading"
            and base_racks["r21"].reason == "same_revision_conflict",
            f"r20={base_racks['r20'].reason} r21={base_racks['r21'].reason}",
        )
    )

    shuffled = list(rows)
    random.Random(20261212).shuffle(shuffled)
    moved_diagnosis, moved_plan = _analyze_rows(shuffled)
    checks.append(
        _check(
            "shuffled_arrival_same_result",
            moved_diagnosis.as_dict() == base_diagnosis.as_dict()
            and moved_plan.as_dict() == base_plan.as_dict(),
        )
    )

    offset_diagnosis, offset_plan = _analyze_rows(
        shifted_rows(rows, Decimal("1000000"))
    )
    checks.append(
        _check(
            "common_offset_same_classification",
            offset_diagnosis.as_dict() == base_diagnosis.as_dict()
            and offset_plan.as_dict() == base_plan.as_dict(),
        )
    )

    chunked_ok = True
    for size in (1, 2, 3, 5):
        staged_diagnosis, staged_plan = _staged_analyze(rows, size)
        if (
            staged_diagnosis.as_dict() != base_diagnosis.as_dict()
            or staged_plan.as_dict() != base_plan.as_dict()
        ):
            chunked_ok = False
    checks.append(
        _check("chunked_and_single_arrival_same_result", chunked_ok, "sizes=1,2,3,5")
    )

    resent_diagnosis, resent_plan = _analyze_rows(rows + list(rows))
    checks.append(
        _check(
            "equal_resend_idempotent",
            resent_diagnosis.as_dict() == base_diagnosis.as_dict()
            and resent_plan.as_dict() == base_plan.as_dict(),
        )
    )

    gain = Decimal("1.25")
    gain_diagnosis, gain_plan = _analyze_rows(_gain_rows(rows, gain))
    gained_racks = {item.rack_id: item for item in gain_diagnosis.racks}
    rises_scaled = all(
        gained_racks[key].main_mean_c == gain * base_racks[key].main_mean_c
        for key in ("r17", "r18", "r19")
    )
    statuses_same = all(
        gained_racks[key].status == base_racks[key].status for key in expected
    )
    checks.append(
        _check(
            "positive_gain_scales_rises",
            rises_scaled
            and statuses_same
            and gain_plan.signed_capacity_kw == Decimal("37.500"),
            f"signed_capacity_kw={gain_plan.signed_capacity_kw}",
        )
    )

    good_rows = [row for row in rows if row["rack_id"] in {"r17", "r18", "r19"}]
    _, clean_plan = _analyze_rows(good_rows)
    checks.append(
        _check(
            "bad_rows_do_not_expand_hold",
            clean_plan.released_racks == base_plan.released_racks
            and clean_plan.signed_capacity_kw == base_plan.signed_capacity_kw,
            f"clean_signed={clean_plan.signed_capacity_kw}",
        )
    )

    _, repeated_plan = _analyze_rows(rows)
    checks.append(
        _check(
            "plan_identity_deterministic",
            repeated_plan.plan_id == base_plan.plan_id,
            f"plan_id={base_plan.plan_id}",
        )
    )

    passed = all(item["passed"] for item in checks)
    return {
        "passed": passed,
        "checks": checks,
        "diagnosis": base_diagnosis.as_dict(),
        "scoped_plan": base_plan.as_dict(),
        "wait_plan": wait_plan.as_dict(),
    }


def run_result_b(database: str) -> dict[str, Any]:
    path = Path(database)
    if path.exists():
        raise ValueError(f"acceptance database must be fresh: {database}")
    rows = scenario_rows()
    checks: list[dict[str, object]] = []
    with CoolantApplication(str(path)) as app:
        app.publish(rows, ROW_ID, "v0")
        checks.append(
            _check("v0_is_initial_generation", app.snapshot()["active_generation"] == "v0")
        )
        v1 = app.publish_and_plan(rows, ROW_ID, "v1", strategy="scoped", parent="v0")
        orders_v1 = {f"{o['rack_id']}:{o['action']}": o for o in v1["orders"]}
        r17 = orders_v1["r17:reduce_capacity"]
        r18 = orders_v1["r18:inspect_probe"]
        r19 = orders_v1["r19:collect_reference"]

        claimed = app.claim(r17["order_id"], "v1", "r17", "night-shift", "reduce_capacity")
        receipt = claimed["claim_receipt"]
        checks.append(
            _check(
                "claim_matches_generation_rack_action",
                claimed["status"] == "claimed" and bool(receipt),
                f"receipt={receipt}",
            )
        )
        checks.append(
            _check(
                "wrong_rack_rejected",
                _fails(
                    lambda: app.claim(
                        r18["order_id"], "v1", "r17", "night-shift", "inspect_probe"
                    )
                ),
            )
        )
        checks.append(
            _check(
                "wrong_action_rejected",
                _fails(
                    lambda: app.claim(
                        r18["order_id"], "v1", "r18", "night-shift", "reduce_capacity"
                    )
                ),
            )
        )

        app.activate("v0")
        checks.append(
            _check("rollback_to_v0", app.snapshot()["active_generation"] == "v0")
        )
        checks.append(
            _check(
                "unclaimed_r18_v1_rejected_after_rollback",
                _fails(
                    lambda: app.claim(
                        r18["order_id"], "v1", "r18", "night-shift", "inspect_probe"
                    )
                ),
            )
        )
        checks.append(
            _check(
                "unclaimed_r19_v1_rejected_after_rollback",
                _fails(
                    lambda: app.claim(
                        r19["order_id"], "v1", "r19", "night-shift", "collect_reference"
                    )
                ),
            )
        )
        checks.append(
            _check(
                "wrong_receipt_rejected",
                _fails(lambda: app.complete(r17["order_id"], "forged", "claim-forged")),
            )
        )
        state = app.get_order(r17["order_id"])
        checks.append(
            _check(
                "bad_receipt_left_state_untouched",
                state["status"] == "claimed" and state["completion_note"] is None,
            )
        )
        done = app.complete(r17["order_id"], "capacity-reduced-and-verified", receipt)
        checks.append(
            _check(
                "claimed_v1_completes_after_rollback",
                done["status"] == "completed" and done["generation"] == "v1",
            )
        )
        again = app.complete(r17["order_id"], "capacity-reduced-and-verified", receipt)
        checks.append(
            _check("completion_resend_returns_original", again == done)
        )
        checks.append(
            _check(
                "conflicting_completion_rejected",
                _fails(lambda: app.complete(r17["order_id"], "other-note", receipt)),
            )
        )

        v2 = app.publish_and_plan(rows, ROW_ID, "v2", strategy="scoped", parent="v1")
        checks.append(
            _check(
                "v2_orders_use_current_generation",
                all(order["generation"] == "v2" for order in v2["orders"]),
            )
        )
        orders_v2 = {f"{o['rack_id']}:{o['action']}": o for o in v2["orders"]}
        claimed_v2 = app.claim(
            orders_v2["r18:inspect_probe"]["order_id"],
            "v2",
            "r18",
            "night-shift",
            "inspect_probe",
        )
        checks.append(
            _check("v2_claim_scoped_to_v2", claimed_v2["status"] == "claimed")
        )
        checks.append(
            _check(
                "v1_unclaimed_still_rejected",
                _fails(
                    lambda: app.claim(
                        r19["order_id"], "v1", "r19", "night-shift", "collect_reference"
                    )
                ),
            )
        )
        restored = app.get_order(r17["order_id"])
        checks.append(
            _check(
                "v1_receipt_queryable",
                restored["claim_receipt"] == receipt
                and restored["status"] == "completed",
            )
        )
        brief = app.workorders.station_brief().as_dict()

    with CoolantApplication(str(path)) as reopened:
        restored = reopened.get_order(r17["order_id"])
        checks.append(
            _check(
                "reopen_restores_completion",
                restored["status"] == "completed"
                and restored["claim_receipt"] == receipt
                and restored["completion_note"] == "capacity-reduced-and-verified",
            )
        )
        reopened_brief = reopened.workorders.station_brief().as_dict()
        checks.append(
            _check(
                "reopen_restores_capacity",
                reopened_brief["signed_capacity_kw"] == brief["signed_capacity_kw"],
                f"signed_capacity_kw={reopened_brief['signed_capacity_kw']}",
            )
        )

    passed = all(item["passed"] for item in checks)
    return {"passed": passed, "checks": checks, "station": reopened_brief}


def run_acceptance(database: str | None = None) -> dict[str, Any]:
    result_a = run_result_a()
    if database is None:
        with tempfile.TemporaryDirectory(prefix="coolantproof-verify-") as directory:
            result_b = run_result_b(str(Path(directory) / "acceptance.sqlite3"))
    else:
        result_b = run_result_b(database)
    return {
        "result_a": result_a,
        "result_b": result_b,
        "passed": result_a["passed"] and result_b["passed"],
    }
