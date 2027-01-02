"""Closed, exact contracts for the local deterministic payment pilot."""
import hashlib
import json
import re
from decimal import Decimal
from uuid import UUID


MAX_MONEY = Decimal("999999999999.99")
SCENARIOS = ("APPROVE", "REJECT", "PENDING", "LOST", "INTERRUPTED")
ACTIONS = ("intent", "attempt", "refund", "dispatch", "recover", "notify", "advance", "reconcile", "provider_prepare", "guest_checkout")
EVENTS = ("intent.created", "attempt.created", "dispatch.claimed", "dispatch.unknown",
          "evidence.received", "evidence.applied", "refund.requested", "reconciliation.recorded",
          "provider.bound", "provider.prepared", "provider.result", "provider.observed")


class PaymentValidationError(ValueError):
    pass


class PaymentConflictError(RuntimeError):
    pass


class PaymentNotFoundError(LookupError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def identifier(value):
    if not isinstance(value, str):
        raise PaymentValidationError("Canonical UUID required")
    try:
        parsed = UUID(value)
    except ValueError:
        raise PaymentValidationError("Canonical UUID required") from None
    if str(parsed) != value:
        raise PaymentValidationError("Canonical UUID required")
    return parsed


def money(value, *, positive=False):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,11})\.[0-9]{2}", value):
        raise PaymentValidationError("Canonical ARS cents string required")
    amount = Decimal(value)
    if amount > MAX_MONEY or positive and amount <= 0:
        raise PaymentValidationError("Amount outside bounds")
    return amount


def cents(value):
    return format(value, ".2f")


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) > 2**63-1:
        raise PaymentValidationError("Canonical version string required")
    return int(value)


def text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 255 or not value.isprintable():
        raise PaymentValidationError("Bounded printable reason required")
    return value.strip()


def payload(action, value):
    shapes = {"intent": {"order_id", "expected_version"},
              "attempt": {"intent_id", "scenario"},
              "refund": {"intent_id", "amount_ars", "reason", "scenario"},
              "dispatch": {"command_id"}, "recover": {"command_id"},
              "notify": {"command_id", "event_id", "revision"},
              "advance": {"command_id", "state"},
              "reconcile": {"intent_id"}}
    if action not in shapes or not isinstance(value, dict) or set(value) != shapes[action]:
        raise PaymentValidationError("Closed payment payload required")
    result = dict(value)
    for key in result:
        if key.endswith("_id"):
            result[key] = str(identifier(result[key]))
    if "expected_version" in result:
        version(result["expected_version"])
    if "revision" in result:
        version(result["revision"])
    if "scenario" in result and result["scenario"] not in SCENARIOS:
        raise PaymentValidationError("Unknown simulator scenario")
    if "amount_ars" in result:
        money(result["amount_ars"], positive=True)
    if "reason" in result:
        result["reason"] = text(result["reason"])
    if "state" in result and result["state"] not in ("CAPTURED", "REJECTED"):
        raise PaymentValidationError("Explicit simulator resolution required")
    return result
