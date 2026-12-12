from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from .contracts import (
    MISSING_VALUES,
    IngestIssue,
    IngestResult,
    IntakeError,
    IsolatedRack,
    Reading,
)


NUMERIC_FIELDS = {
    "supply_c": "C",
    "main_return_c": "C",
    "reference_return_c": "C",
    "flow_lpm": "L/min",
}


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def parse_decimal(value: Any, field: str, *, optional: bool = False) -> Decimal | None:
    raw = _text(value)
    if raw.lower() in MISSING_VALUES:
        if optional:
            return None
        raise IntakeError(f"{field}:missing")
    for suffix in ("L/min", "lpm", "C", "c"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)].strip()
            break
    try:
        number = Decimal(raw)
    except (InvalidOperation, ValueError) as exc:
        raise IntakeError(f"{field}:not_numeric") from exc
    if not number.is_finite():
        raise IntakeError(f"{field}:not_finite")
    return number


def normalize_time(value: Any) -> str:
    raw = _text(value)
    if not raw:
        raise IntakeError("captured_at:missing")
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise IntakeError("captured_at:not_iso8601") from exc
    if parsed.tzinfo is None:
        raise IntakeError("captured_at:timezone_required")
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_reading(row: dict[str, Any]) -> Reading:
    rack_id = _text(row.get("rack_id"))
    if not rack_id or len(rack_id) > 40:
        raise IntakeError("rack_id:invalid")
    source = _text(row.get("source")) or "branch"
    if len(source) > 40:
        raise IntakeError("source:invalid")
    try:
        revision = int(row.get("revision", 1))
    except (TypeError, ValueError) as exc:
        raise IntakeError("revision:not_integer") from exc
    if revision < 1:
        raise IntakeError("revision:positive_required")
    supply = parse_decimal(row.get("supply_c"), "supply_c")
    main_return = parse_decimal(row.get("main_return_c"), "main_return_c")
    reference = parse_decimal(
        row.get("reference_return_c"), "reference_return_c", optional=True
    )
    flow = parse_decimal(row.get("flow_lpm"), "flow_lpm")
    assert supply is not None and main_return is not None and flow is not None
    if flow < 0:
        raise IntakeError("flow_lpm:negative")
    return Reading(
        rack_id=rack_id,
        captured_at=normalize_time(row.get("captured_at")),
        supply_c=supply,
        main_return_c=main_return,
        reference_return_c=reference,
        flow_lpm=flow,
        source=source,
        revision=revision,
    )


def _numeric_signature(reading: Reading) -> tuple[object, ...]:
    return (
        reading.supply_c,
        reading.main_return_c,
        reading.reference_return_c,
        reading.flow_lpm,
    )


def _signature_key(reading: Reading) -> tuple[str, ...]:
    """A total, input-order-independent ordering for conflicting readings."""
    return tuple(
        "" if value is None else str(value) for value in _numeric_signature(reading)
    )


def deduplicate(
    readings: Iterable[Reading],
) -> tuple[tuple[Reading, ...], list[tuple[tuple[str, str, str], str]]]:
    chosen: dict[tuple[str, str, str], Reading] = {}
    conflicts: list[tuple[tuple[str, str, str], str]] = []
    for reading in sorted(readings, key=lambda item: (item.identity(), -item.revision)):
        key = reading.identity()
        previous = chosen.get(key)
        if previous is None:
            chosen[key] = reading
            continue
        if reading.revision < previous.revision:
            continue
        if reading.revision == previous.revision:
            if _numeric_signature(reading) != _numeric_signature(previous):
                conflicts.append((key, "same_revision_conflict"))
                if _signature_key(reading) < _signature_key(previous):
                    chosen[key] = reading
            continue
        if reading.revision == previous.revision + 1:
            chosen[key] = reading
        else:
            conflicts.append((key, "revision_gap"))
    ordered = tuple(
        sorted(
            chosen.values(),
            key=lambda item: (item.rack_id, item.captured_at, item.source),
        )
    )
    return ordered, sorted(set(conflicts))


class ManifoldIntake:
    """Normalize branch telemetry and retain row-level rejection detail."""

    def ingest(self, rows: Iterable[dict[str, Any]]) -> IngestResult:
        parsed: list[Reading] = []
        issues: list[IngestIssue] = []
        invalid_racks: dict[str, str] = {}
        for row_number, row in enumerate(rows, 1):
            try:
                parsed.append(parse_reading(row))
            except (IntakeError, TypeError, AttributeError) as exc:
                issues.append(IngestIssue(row_number, "invalid_reading", str(exc)))
                rack = _text(row.get("rack_id")) if isinstance(row, dict) else ""
                if rack and len(rack) <= 40:
                    invalid_racks.setdefault(rack, str(exc))
        clean, conflicts = deduplicate(parsed)
        conflict_racks: dict[str, str] = {}
        for row_number, (identity, code) in enumerate(conflicts, 1):
            issues.append(
                IngestIssue(
                    row_number,
                    code,
                    f"conflicting readings for {'/'.join(identity)}",
                )
            )
            conflict_racks.setdefault(identity[0], code)
        valid_racks = {item.rack_id for item in clean}
        isolated: list[IsolatedRack] = []
        for rack, code in sorted(conflict_racks.items()):
            isolated.append(
                IsolatedRack(rack, code, f"rack evidence isolated after {code}")
            )
        for rack, detail in sorted(invalid_racks.items()):
            if rack not in valid_racks and rack not in conflict_racks:
                isolated.append(IsolatedRack(rack, "invalid_reading", detail))
        quarantined = len([issue for issue in issues if issue.code != "superseded"])
        return IngestResult(
            clean, tuple(issues), len(parsed), quarantined, tuple(isolated)
        )

    def by_rack(self, result: IngestResult) -> dict[str, tuple[Reading, ...]]:
        grouped: dict[str, list[Reading]] = {}
        for reading in result.readings:
            grouped.setdefault(reading.rack_id, []).append(reading)
        return {
            rack: tuple(sorted(items, key=lambda item: item.captured_at))
            for rack, items in sorted(grouped.items())
        }
