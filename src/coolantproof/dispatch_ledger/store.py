from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from coolantproof.capacity_policy import CapacityPlan

from .contracts import (
    GenerationNotFound,
    LedgerConflict,
    OrderNotClaimable,
    StoredOrder,
)


def _digest(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def order_identity(plan: CapacityPlan, rack_id: str, action: str) -> str:
    seed = f"{plan.plan_id}|{rack_id}|{action}".encode()
    return "wo-" + hashlib.sha256(seed).hexdigest()[:18]


class DispatchLedger:
    def __init__(self, database: str | Path = ":memory:") -> None:
        if str(database) != ":memory:":
            Path(database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            if str(database) != ":memory:":
                self._connection.execute("PRAGMA journal_mode = WAL")
            schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            self._connection.executescript(schema)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> "DispatchLedger":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def publish_generation(
        self,
        generation: str,
        row_id: str,
        payload: dict[str, Any],
        parent_generation: str | None = None,
    ) -> bool:
        digest = _digest(payload)
        with self._lock:
            existing = self._connection.execute(
                "SELECT payload_digest, row_id FROM generations WHERE generation = ?",
                (generation,),
            ).fetchone()
            if existing:
                if existing["payload_digest"] == digest and existing["row_id"] == row_id:
                    return False
                raise LedgerConflict("generation already exists with different evidence")
            if parent_generation:
                parent = self._connection.execute(
                    "SELECT 1 FROM generations WHERE generation = ?", (parent_generation,)
                ).fetchone()
                if parent is None:
                    raise GenerationNotFound(parent_generation)
            self._connection.execute(
                """
                INSERT INTO generations
                (generation, row_id, parent_generation, payload, payload_digest, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    generation,
                    row_id,
                    parent_generation,
                    json.dumps(payload, sort_keys=True),
                    digest,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
        return True

    def activate(self, generation: str) -> None:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT 1 FROM generations WHERE generation = ?", (generation,)
                ).fetchone()
                if row is None:
                    raise GenerationNotFound(generation)
                self._connection.execute("UPDATE generations SET active = 0 WHERE active = 1")
                self._connection.execute(
                    "UPDATE generations SET active = 1 WHERE generation = ?", (generation,)
                )
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def active_generation(self) -> str | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT generation FROM generations WHERE active = 1"
            ).fetchone()
            return None if row is None else str(row["generation"])

    def generation_payload(self, generation: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload FROM generations WHERE generation = ?", (generation,)
            ).fetchone()
            if row is None:
                raise GenerationNotFound(generation)
            return json.loads(row["payload"])

    def save_plan(self, plan: CapacityPlan) -> None:
        payload = json.dumps(plan.as_dict(), sort_keys=True)
        with self._lock:
            row = self._connection.execute(
                "SELECT payload FROM plans WHERE plan_id = ?", (plan.plan_id,)
            ).fetchone()
            if row:
                if row["payload"] != payload:
                    raise LedgerConflict("plan identity reused with different payload")
                return
            self._connection.execute(
                """
                INSERT INTO plans(plan_id, generation, row_id, strategy, payload)
                VALUES (?, ?, ?, ?, ?)
                """,
                (plan.plan_id, plan.evidence_generation, plan.row_id, plan.strategy, payload),
            )

    def create_orders(self, plan: CapacityPlan) -> tuple[StoredOrder, ...]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                active = self.active_generation()
                if active != plan.evidence_generation:
                    raise OrderNotClaimable("plan generation is not active")
                for action in plan.actions:
                    order_id = order_identity(plan, action.rack_id, action.action)
                    self._connection.execute(
                        """
                        INSERT OR IGNORE INTO work_orders
                        (order_id, plan_id, generation, row_id, rack_id, action,
                         capacity_kw, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
                        """,
                        (
                            order_id,
                            plan.plan_id,
                            plan.evidence_generation,
                            plan.row_id,
                            action.rack_id,
                            action.action,
                            str(action.capacity_kw),
                        ),
                    )
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
        return self.orders_for_plan(plan.plan_id)

    def orders_for_plan(self, plan_id: str) -> tuple[StoredOrder, ...]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM work_orders WHERE plan_id = ? ORDER BY rack_id",
                (plan_id,),
            ).fetchall()
        return tuple(self._order(row) for row in rows)

    def claim(
        self,
        order_id: str,
        generation: str,
        rack_id: str,
        worker: str,
        action: str | None = None,
    ) -> StoredOrder:
        if not worker.strip():
            raise OrderNotClaimable("worker is required")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT * FROM work_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(order_id)
                if row["generation"] != generation or row["rack_id"] != rack_id:
                    raise OrderNotClaimable("order scope does not match request")
                if action is not None and row["action"] != action:
                    raise OrderNotClaimable("order action does not match request")
                if self.active_generation() != generation:
                    raise OrderNotClaimable("order generation is no longer active")
                if row["status"] == "claimed":
                    if row["claimed_by"] != worker:
                        raise OrderNotClaimable("order is claimed by another station")
                elif row["status"] != "pending":
                    raise OrderNotClaimable("completed order cannot be claimed")
                else:
                    receipt = "claim-" + hashlib.sha256(
                        f"{order_id}|{worker}".encode()
                    ).hexdigest()[:16]
                    self._connection.execute(
                        """
                        UPDATE work_orders
                        SET status='claimed', claim_receipt=?, claimed_by=?
                        WHERE order_id=?
                        """,
                        (receipt, worker, order_id),
                    )
                updated = self._connection.execute(
                    "SELECT * FROM work_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
        return self._order(updated)

    def complete(
        self, order_id: str, note: str, receipt: str | None = None
    ) -> StoredOrder:
        if not note.strip():
            raise OrderNotClaimable("completion note is required")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT * FROM work_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(order_id)
                if row["status"] == "pending":
                    raise OrderNotClaimable("order has not been claimed")
                if receipt is not None and row["claim_receipt"] != receipt:
                    raise OrderNotClaimable("claim receipt does not match")
                if row["status"] == "completed":
                    if row["completion_note"] != note:
                        raise LedgerConflict("completion already recorded with another result")
                else:
                    self._connection.execute(
                        "UPDATE work_orders SET status='completed', completion_note=? WHERE order_id=?",
                        (note, order_id),
                    )
                updated = self._connection.execute(
                    "SELECT * FROM work_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
        return self._order(updated)

    def get_order(self, order_id: str) -> StoredOrder:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM work_orders WHERE order_id = ?", (order_id,)
            ).fetchone()
        if row is None:
            raise KeyError(order_id)
        return self._order(row)

    def list_orders(self, status: str | None = None) -> tuple[StoredOrder, ...]:
        query = "SELECT * FROM work_orders"
        parameters: tuple[object, ...] = ()
        if status:
            query += " WHERE status = ?"
            parameters = (status,)
        query += " ORDER BY row_id, rack_id, action"
        with self._lock:
            rows = self._connection.execute(query, parameters).fetchall()
        return tuple(self._order(row) for row in rows)

    @staticmethod
    def _order(row: sqlite3.Row) -> StoredOrder:
        return StoredOrder(
            order_id=row["order_id"],
            plan_id=row["plan_id"],
            generation=row["generation"],
            row_id=row["row_id"],
            rack_id=row["rack_id"],
            action=row["action"],
            capacity_kw=row["capacity_kw"],
            status=row["status"],
            claim_receipt=row["claim_receipt"],
            claimed_by=row["claimed_by"],
            completion_note=row["completion_note"],
        )
