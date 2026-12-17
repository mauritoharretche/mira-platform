"""Orders owns these identities and states, not POS or Inventory balances."""
from enum import Enum

MAX_LINES = 30
MAX_ALLOCATIONS = 200
MAX_EVENTS = 1000
MAX_INTEGER = 2**63 - 1
MAX_MONEY = "999999999999.99"
QUOTE_SECONDS = 300
RESERVATION_SECONDS = 900
MEASUREMENT_SECONDS = 120


class OrderAction(Enum):
    QUOTE = "quote"
    CREATE = "create"
    PREPARE = "prepare"
    READY = "ready"
    FULFILL = "fulfill"
    CANCEL = "cancel"
    RECONCILE = "reconcile"


class OrderValidationError(ValueError):
    pass


class OrderConflictError(RuntimeError):
    pass


class OrderNotFoundError(LookupError):
    pass


STATES = ("RESERVED", "PREPARING", "READY", "FULFILLED", "CANCELLED", "EXPIRED", "INVALIDATED")
TERMINAL = frozenset(("FULFILLED", "CANCELLED", "EXPIRED", "INVALIDATED"))
EVENTS = tuple("orders." + value for value in (
    "quoted", "created", "prepared", "ready", "fulfilled", "cancelled", "expired", "invalidated", "reconciled", "funding_required", "funding_updated"))
