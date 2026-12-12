from __future__ import annotations

from collections import Counter
from decimal import Decimal

from coolantproof.capacity_policy import CapacityPlan
from coolantproof.dispatch_ledger import (
    DispatchLedger,
    GenerationNotFound,
    LedgerConflict,
    OrderNotClaimable,
    StoredOrder,
)

from .contracts import ClaimTicket, CompletionTicket, OrderDecision, StationBrief


class WorkOrderService:
    def __init__(self, ledger: DispatchLedger) -> None:
        self.ledger = ledger

    def publish(
        self,
        generation: str,
        row_id: str,
        payload: dict[str, object],
        parent: str | None = None,
    ) -> bool:
        created = self.ledger.publish_generation(generation, row_id, payload, parent)
        if created:
            self.ledger.activate(generation)
        return created

    def issue(self, plan: CapacityPlan) -> tuple[StoredOrder, ...]:
        if not plan.actions:
            raise OrderNotClaimable("plan has no executable actions")
        self.ledger.save_plan(plan)
        return self.ledger.create_orders(plan)

    def claim(self, ticket: ClaimTicket) -> StoredOrder:
        return self.ledger.claim(
            ticket.order_id,
            ticket.generation,
            ticket.rack_id,
            ticket.worker,
            ticket.action,
        )

    def complete(self, ticket: CompletionTicket) -> StoredOrder:
        return self.ledger.complete(ticket.order_id, ticket.note, ticket.receipt)

    def inspect(self, order_id: str) -> StoredOrder:
        return self.ledger.get_order(order_id)

    def pending(self) -> tuple[StoredOrder, ...]:
        return self.ledger.list_orders("pending")

    def check_claim(self, ticket: ClaimTicket) -> OrderDecision:
        try:
            self.claim(ticket)
        except KeyError:
            return OrderDecision(False, "not_found", ticket.order_id)
        except GenerationNotFound:
            return OrderDecision(False, "generation_missing", ticket.generation)
        except OrderNotClaimable as exc:
            return OrderDecision(False, "not_claimable", str(exc))
        except LedgerConflict as exc:
            return OrderDecision(False, "conflict", str(exc))
        return OrderDecision(True, "claimed", ticket.order_id)

    def check_completion(self, ticket: CompletionTicket) -> OrderDecision:
        try:
            self.complete(ticket)
        except KeyError:
            return OrderDecision(False, "not_found", ticket.order_id)
        except (OrderNotClaimable, LedgerConflict) as exc:
            return OrderDecision(False, "not_completable", str(exc))
        return OrderDecision(True, "completed", ticket.order_id)

    def tickets_for(self, orders: tuple[StoredOrder, ...]) -> tuple[ClaimTicket, ...]:
        return tuple(
            ClaimTicket(order.order_id, order.generation, order.rack_id, "station")
            for order in orders
            if order.status == "pending"
        )

    def station_brief(self) -> StationBrief:
        orders = self.ledger.list_orders()
        counts = Counter(order.status for order in orders)
        capacity = sum(
            (
                Decimal(order.capacity_kw)
                for order in orders
                if order.action in {"reduce_capacity", "inspect_probe"}
                and order.status != "pending"
            ),
            Decimal(0),
        )
        return StationBrief(
            self.ledger.active_generation(),
            counts["pending"],
            counts["claimed"],
            counts["completed"],
            str(capacity.quantize(Decimal("0.001"))),
        )

    def actionable(self, generation: str) -> tuple[StoredOrder, ...]:
        if self.ledger.active_generation() != generation:
            return ()
        return tuple(
            order
            for order in self.ledger.list_orders("pending")
            if order.generation == generation
        )

    def validate(self, ticket: ClaimTicket) -> dict[str, object]:
        try:
            order = self.ledger.get_order(ticket.order_id)
        except KeyError:
            return {"valid": False, "reason": "not_found"}
        checks = {
            "generation": order.generation == ticket.generation,
            "rack": order.rack_id == ticket.rack_id,
            "action": ticket.action is None or order.action == ticket.action,
            "active": self.ledger.active_generation() == ticket.generation,
            "pending": order.status == "pending",
        }
        return {"valid": all(checks.values()), "checks": checks}
