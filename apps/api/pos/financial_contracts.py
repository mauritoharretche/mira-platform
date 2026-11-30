"""Exact input contracts shared by POS commands and strict HTTP adapters."""
import re
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from uuid import UUID
from .contracts import PosValidationError, MAX_MONEY

KINDS = ("CASH", "CARD", "TRANSFER", "QR")
DISPOSITIONS = ("NONE", "PENDING_INSPECTION", "UNSUITABLE")


def money(value, *, positive=False):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,11})\.[0-9]{2}", value):
        raise PosValidationError("Canonical bounded ARS cents string required")
    amount = Decimal(value)
    if amount > Decimal(MAX_MONEY) or (positive and amount <= 0):
        raise PosValidationError("Amount outside financial bounds")
    return amount


def cents(value):
    return format(value, ".2f")


def version(value):
    if type(value) is not int or not 1 <= value <= 2**63-1:
        raise PosValidationError("Expected positive version required")
    return value


def text(value, maximum=255):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or not value.isprintable():
        raise PosValidationError("Bounded nonempty printable text required")
    return value.strip()


@dataclass(frozen=True)
class Tender:
    kind: str
    applied_ars: str
    received_ars: str


@dataclass(frozen=True)
class ReturnedLine:
    line_id: UUID
    quantity_base: int
    disposition: str
    unit: str
    location_id: UUID | None = None


@dataclass(frozen=True)
class Refund:
    tender_id: UUID
    amount_ars: str


def normalize_tenders(tenders):
    if not isinstance(tenders, tuple) or not 1 <= len(tenders) <= 4 or any(not isinstance(t, Tender) for t in tenders):
        raise PosValidationError("One to four typed tenders required")
    if len({t.kind for t in tenders}) != len(tenders):
        raise PosValidationError("One allocation per tender type required")
    rows = []
    for t in sorted(tenders, key=lambda t: t.kind):
        if t.kind not in KINDS:
            raise PosValidationError("Unknown tender type")
        applied, received = money(t.applied_ars, positive=True), money(t.received_ars, positive=True)
        if received < applied or (t.kind != "CASH" and received != applied):
            raise PosValidationError("Only cash can produce change")
        rows.append({"kind": t.kind, "applied_ars": cents(applied), "received_ars": cents(received), "change_ars": cents(received-applied)})
    return rows


def cumulative_refund(original_amount, original_quantity, returned_quantity, previous_cents):
    if not (type(original_quantity) is int and type(returned_quantity) is int and 0 < returned_quantity <= original_quantity):
        raise PosValidationError("Cumulative returned quantity outside sale")
    with localcontext() as ctx:
        ctx.prec = 60
        cumulative = (original_amount * Decimal(returned_quantity) / Decimal(original_quantity)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    result = cumulative - previous_cents
    if result < 0:
        raise PosValidationError("Return rounding history is inconsistent")
    return result
