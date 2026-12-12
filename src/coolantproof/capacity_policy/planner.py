from __future__ import annotations

import hashlib
import json
from decimal import Decimal, localcontext

from coolantproof.cooling_diagnosis import Diagnosis

from .contracts import CapacityPlan, PlannedAction


def plan_identity(
    row_id: str, generation: str, strategy: str, actions: tuple[PlannedAction, ...]
) -> str:
    payload = {
        "row": row_id,
        "generation": generation,
        "strategy": strategy,
        "actions": [item.as_dict() for item in actions],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return "plan-" + hashlib.sha256(encoded).hexdigest()[:16]


def _scope_actions(report: Diagnosis) -> tuple[PlannedAction, ...]:
    return tuple(
        PlannedAction(
            rack_id=item.rack_id,
            action=item.action,
            capacity_kw=item.eligible_capacity_kw,
            reason=item.reason,
        )
        for item in report.racks
    )


def _wait_actions(report: Diagnosis) -> tuple[PlannedAction, ...]:
    return (
        PlannedAction(
            rack_id=report.row_id,
            action="row_baseline",
            capacity_kw=Decimal(0),
            reason="shared_generation_pending",
        ),
    )


def _capacity(actions: tuple[PlannedAction, ...]) -> Decimal:
    with localcontext() as context:
        context.prec = 16
        total = sum(
            (
                item.capacity_kw
                for item in actions
                if item.action in {"reduce_capacity", "inspect_probe"}
            ),
            Decimal(0),
        )
    return total.quantize(Decimal("0.001"))


def build_plan(report: Diagnosis, strategy: str) -> CapacityPlan:
    normalized = strategy.strip().lower()
    if normalized not in {"wait", "scoped"}:
        raise ValueError("strategy must be wait or scoped")
    if not report.racks:
        raise ValueError("cannot plan an empty diagnosis")
    if normalized == "wait":
        actions = _wait_actions(report)
        signed = Decimal(0)
        released: tuple[str, ...] = ()
        held = tuple(item.rack_id for item in report.racks)
        state = "held_for_shared_baseline"
    else:
        actions = _scope_actions(report)
        complete = {
            item.rack_id
            for item in report.racks
            if item.status in {"heat_load", "probe_bias"}
        }
        signed = _capacity(actions)
        released = tuple(item.rack_id for item in report.racks if item.rack_id in complete)
        held = tuple(item.rack_id for item in report.racks if item.rack_id not in complete)
        state = "partially_released" if held else "fully_released"
    plan_id = plan_identity(report.row_id, report.evidence_generation, normalized, actions)
    return CapacityPlan(
        plan_id=plan_id,
        row_id=report.row_id,
        evidence_generation=report.evidence_generation,
        strategy=normalized,
        state=state,
        signed_capacity_kw=signed,
        released_racks=released,
        held_racks=held,
        actions=actions,
    )


def compare_plans(report: Diagnosis) -> tuple[CapacityPlan, CapacityPlan]:
    wait = build_plan(report, "wait")
    scoped = build_plan(report, "scoped")
    difference = scoped.signed_capacity_kw - wait.signed_capacity_kw
    if difference < 0:
        raise AssertionError("scoped plan cannot sign less capacity than a full hold")
    return wait, scoped


class CapacityPlanner:
    def plan(self, report: Diagnosis, strategy: str) -> CapacityPlan:
        return build_plan(report, strategy)

    def alternatives(self, report: Diagnosis) -> tuple[CapacityPlan, CapacityPlan]:
        return compare_plans(report)

    def describe(self, plan: CapacityPlan) -> str:
        if plan.strategy == "wait":
            return (
                f"{plan.row_id}: all {len(plan.held_racks)} racks held until "
                "a shared baseline is available"
            )
        return (
            f"{plan.row_id}: {len(plan.released_racks)} racks released for "
            f"{plan.signed_capacity_kw} kW; {len(plan.held_racks)} held"
        )
