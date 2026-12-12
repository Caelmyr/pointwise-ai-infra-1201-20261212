from __future__ import annotations

from pathlib import Path
from typing import Any

from .capacity_policy import CapacityPlan, CapacityPlanner
from .cooling_diagnosis import CoolingDiagnoser, Diagnosis
from .dispatch_ledger import DispatchLedger, StoredOrder
from .evidence_scope import apply_positive_gain
from .invariant_probe import InvariantProbe
from .manifold_intake import ManifoldIntake, Reading
from .workorder_service import ClaimTicket, CompletionTicket, WorkOrderService


def reading_payload(reading: Reading) -> dict[str, Any]:
    return {
        "rack_id": reading.rack_id,
        "captured_at": reading.captured_at,
        "supply_c": str(reading.supply_c),
        "main_return_c": str(reading.main_return_c),
        "reference_return_c": None
        if reading.reference_return_c is None
        else str(reading.reference_return_c),
        "flow_lpm": str(reading.flow_lpm),
        "source": reading.source,
        "revision": reading.revision,
    }


class CoolantApplication:
    def __init__(self, database: str | Path = ":memory:") -> None:
        self.database = str(database)
        self.ledger = DispatchLedger(database)
        self.workorders = WorkOrderService(self.ledger)
        self.intake = ManifoldIntake()
        self.diagnoser = CoolingDiagnoser()
        self.planner = CapacityPlanner()

    def close(self) -> None:
        self.ledger.close()

    def __enter__(self) -> "CoolantApplication":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def analyze(
        self,
        rows: list[dict[str, Any]],
        row_id: str,
        generation: str,
        strategy: str = "scoped",
    ) -> tuple[Diagnosis, CapacityPlan, list[dict[str, Any]]]:
        ingested = self.intake.ingest(rows)
        diagnosis = self.diagnoser.evaluate(
            row_id,
            generation,
            self.intake.by_rack(ingested),
            isolated=ingested.isolated_racks,
        )
        plan = self.planner.plan(diagnosis, strategy)
        return diagnosis, plan, [issue.as_dict() for issue in ingested.issues]

    def publish(
        self,
        rows: list[dict[str, Any]],
        row_id: str,
        generation: str,
        parent: str | None = None,
    ) -> dict[str, object]:
        ingested = self.intake.ingest(rows)
        if not ingested.readings:
            raise ValueError("no valid readings")
        payload = {
            "row_id": row_id,
            "readings": [reading_payload(item) for item in ingested.readings],
            "isolated_racks": [
                item.as_dict() for item in ingested.isolated_racks
            ],
        }
        created = self.workorders.publish(generation, row_id, payload, parent)
        self.ledger.activate(generation)
        return {
            "created": created,
            "generation": generation,
            "active": self.ledger.active_generation(),
            "accepted": len(ingested.readings),
            "quarantined_rows": ingested.quarantined_rows,
            "isolated_racks": [
                item.as_dict() for item in ingested.isolated_racks
            ],
            "issues": [issue.as_dict() for issue in ingested.issues],
        }

    def publish_and_plan(
        self,
        rows: list[dict[str, Any]],
        row_id: str,
        generation: str,
        strategy: str = "scoped",
        parent: str | None = None,
    ) -> dict[str, object]:
        published = self.publish(rows, row_id, generation, parent)
        diagnosis, plan, issues = self.analyze(
            rows, row_id, generation, strategy
        )
        orders = self.workorders.issue(plan)
        return {
            "published": published,
            "diagnosis": diagnosis.as_dict(),
            "plan": plan.as_dict(),
            "orders": [order.as_dict() for order in orders],
            "issues": issues,
        }

    def activate(self, generation: str) -> str:
        self.ledger.activate(generation)
        active = self.ledger.active_generation()
        if active is None:
            raise RuntimeError("activation failed")
        return active

    def list_orders(self, status: str | None = None) -> list[dict[str, object]]:
        return [item.as_dict() for item in self.ledger.list_orders(status)]

    def get_order(self, order_id: str) -> dict[str, object]:
        return self.workorders.inspect(order_id).as_dict()

    def claim(
        self,
        order_id: str,
        generation: str,
        rack_id: str,
        worker: str,
        action: str | None = None,
    ) -> dict[str, object]:
        order = self.workorders.claim(
            ClaimTicket(order_id, generation, rack_id, worker, action)
        )
        return order.as_dict()

    def complete(
        self, order_id: str, note: str, receipt: str | None = None
    ) -> dict[str, object]:
        return self.workorders.complete(
            CompletionTicket(order_id, note, receipt)
        ).as_dict()

    def snapshot(self) -> dict[str, object]:
        active = self.ledger.active_generation()
        return {
            "active_generation": active,
            "orders": self.list_orders(),
        }

    def demo(self, strategy: str = "scoped") -> dict[str, object]:
        probe = InvariantProbe()
        rows = probe.scenario()
        result = self.publish_and_plan(
            rows, "row-r7", "v1", strategy=strategy, parent=None
        )
        orders = result["orders"]
        delivery = None
        for order in orders:
            if order["rack_id"] == "r17":
                claimed = self.claim(
                    order["order_id"], "v1", "r17", "night-shift", order["action"]
                )
                delivery = self.complete(
                    claimed["order_id"],
                    "capacity-reduced-and-verified",
                    claimed["claim_receipt"],
                )
                break
        orders = self.list_orders()
        comparison = probe.compare("scoped")
        return {
            "strategy": strategy,
            "diagnosis": result["diagnosis"],
            "plan": result["plan"],
            "orders": orders,
            "delivery": delivery,
            "isolated_racks": result["diagnosis"]["isolated_racks"],
            "alternatives": {
                "wait_capacity_kw": comparison["wait"]["signed_capacity_kw"],
                "scoped_capacity_kw": comparison["scoped"]["signed_capacity_kw"],
            },
            "active_generation": self.ledger.active_generation(),
        }


def shifted_rows(rows: list[dict[str, Any]], offset: str) -> list[dict[str, Any]]:
    parsed = ManifoldIntake().ingest(rows).readings
    shifted = apply_positive_gain(parsed, 1)
    from decimal import Decimal

    amount = Decimal(offset)
    return [
        {
            **reading_payload(item),
            "supply_c": str(Decimal(reading_payload(item)["supply_c"]) + amount),
            "main_return_c": str(
                Decimal(reading_payload(item)["main_return_c"]) + amount
            ),
            "reference_return_c": None
            if item.reference_return_c is None
            else str(item.reference_return_c + amount),
        }
        for item in shifted
    ]
