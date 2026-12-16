"""Canonical Orders input; no existence queries or current-state decisions."""
import json
import re
from datetime import datetime, timezone
from uuid import UUID

from inventory.quantities import convert_mass, format_quantity, parse_quantity
from inventory.contracts import InventoryValidationError
from .contracts import MAX_INTEGER, MAX_LINES, OrderAction, OrderValidationError


def uuid(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError
        return UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise OrderValidationError("Canonical UUID required") from None


def positive(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) > MAX_INTEGER:
        raise OrderValidationError("Canonical bounded positive integer required")
    return int(value)


def text(value, maximum):
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > maximum or not value.isprintable():
        raise OrderValidationError("Bounded printable text required")
    return value


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) or set(value) - set(required) - set(optional):
        raise OrderValidationError("Exact request fields required")


def quantity(value, unit):
    try:
        if unit == "KG":
            normalized = convert_mass(value, from_unit="KG", to_unit="G")
            base = parse_quantity(normalized, "G", positive=True)
            return convert_mass(format_quantity(base, "G"), from_unit="G", to_unit="KG"), base, "G"
        if unit not in {"EACH", "G"}:
            raise InventoryValidationError("Unknown quantity unit")
        base = parse_quantity(value, unit, positive=True)
        return format_quantity(base, unit), base, unit
    except InventoryValidationError:
        raise OrderValidationError("Exact positive quantity/unit required") from None


def timestamp(value):
    if not isinstance(value, str) or len(value) > 35:
        raise OrderValidationError("Aware measurement timestamp required")
    try:
        dt = datetime.fromisoformat(value)
        if dt.utcoffset() is None:
            raise ValueError
        return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (ValueError, TypeError):
        raise OrderValidationError("Aware measurement timestamp required") from None


def normalize(action, payload, *, channel="INTERNAL_OPERATOR"):
    if not isinstance(action, OrderAction):
        raise OrderValidationError("Typed Orders action required")
    try:
        if len(json.dumps(payload, allow_nan=False).encode()) > 16 * 1024:
            raise OrderValidationError("Request exceeds bound")
    except (ValueError, TypeError):
        raise OrderValidationError("JSON request required") from None
    if action is OrderAction.QUOTE:
        fields(payload, ("lines",))
        rows = payload['lines']
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_LINES:
            raise OrderValidationError("One to thirty lines required")
        normalized = []
        for row in rows:
            fields(row, ("variant_id", "quantity", "unit"))
            identifier = str(uuid(row['variant_id']))
            amount, _, _ = quantity(row['quantity'], row['unit'])
            normalized.append({"variant_id": identifier, "quantity": amount, "unit": row['unit']})
        if len(set(r['variant_id'] for r in normalized)) != len(normalized):
            raise OrderValidationError("Duplicate variant")
        return {"lines": sorted(normalized, key=lambda r: r['variant_id'])}
    if action is OrderAction.CREATE:
        fields(payload, ("quote_id", "channel", "method"))
        if payload['channel'] != channel or payload['method'] not in ("PICKUP", "DELIVERY"):
            raise OrderValidationError("Only internal fictional pickup/delivery is executable")
        return {"quote_id": str(uuid(payload['quote_id'])), "channel": payload['channel'], "method": payload['method']}
    required = ("order_id", "expected_version")
    if action is OrderAction.PREPARE:
        required += ("line_id", "allocation_id", "quantity", "unit", "measurement")
    elif action is OrderAction.CANCEL:
        required += ("reason",)
    fields(payload, required)
    result = {"order_id": str(uuid(payload['order_id'])), "expected_version": str(positive(payload['expected_version']))}
    if action is OrderAction.CANCEL:
        result['reason'] = text(payload['reason'], 255)
    if action is OrderAction.PREPARE:
        amount, _, unit = quantity(payload['quantity'], payload['unit'])
        if payload['unit'] not in ("EACH", "G"):
            raise OrderValidationError("Preparation uses explicit accounting unit")
        result.update(line_id=str(uuid(payload['line_id'])), allocation_id=str(uuid(payload['allocation_id'])), quantity=amount, unit=unit)
        m = payload['measurement']
        if m is not None:
            fields(m, ("id", "net", "unit", "resolution", "observed_at", "provenance", "verified", "stable"))
            if m['unit'] != "G" or m['provenance'] != "FICTIONAL_MANUAL" or m['verified'] is not True or m['stable'] is not True:
                raise OrderValidationError("Explicit stable verified fictional G evidence required")
            net, _, _ = quantity(m['net'], "G")
            resolution, _, _ = quantity(m['resolution'], "G")
            m = {"id": str(uuid(m['id'])), "net": net, "unit": "G", "resolution": resolution,
                 "observed_at": timestamp(m['observed_at']), "provenance": "FICTIONAL_MANUAL", "verified": True, "stable": True}
        result['measurement'] = m
    return result
