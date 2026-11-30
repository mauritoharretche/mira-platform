from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID


MAX_STOCK_INTEGER = 2**63 - 1


class InventoryUnit(Enum):
    EACH = "EACH"
    G = "G"


class StockMovementKind(Enum):
    RETURN = "RETURN"
    RECEIPT = "RECEIPT"
    ADJUSTMENT = "ADJUSTMENT"
    CONSUMPTION = "CONSUMPTION"
    COUNT = "COUNT"
    WRITE_OFF = "WRITE_OFF"


class InventoryValidationError(ValueError):
    """Invalid inventory command, including technical quantity/version overflow."""


class InventoryVariantNotFoundError(LookupError):
    """Catalog contains no such Variant; this is not uninitialized inventory."""


class StockNotInitializedError(LookupError):
    """A Variant exists but has not received its initial positive stock."""


class StockConflictError(RuntimeError):
    """The expectation is stale; the command must not be silently replayed."""


@dataclass(frozen=True)
class StockSnapshot:
    position_id: UUID
    variant_id: UUID
    unit: InventoryUnit
    on_hand: int
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StockMovementSnapshot:
    movement_id: UUID
    position_id: UUID
    variant_id: UUID
    sequence: int
    kind: StockMovementKind
    unit: InventoryUnit
    quantity_before: int
    delta: int
    quantity_after: int
    reason: str | None
    recorded_at: datetime


@dataclass(frozen=True)
class StockReceiptResult:
    stock: StockSnapshot
    movement_id: UUID


@dataclass(frozen=True)
class ReservationLine:
    variant_id: UUID
    quantity: int
    unit: InventoryUnit = InventoryUnit.EACH


@dataclass(frozen=True)
class PhysicalAvailability:
    balance_id: UUID
    lot_id: UUID
    lot_code: str
    location_id: UUID
    location_code: str
    expires_on: str | None
    physical: int
    eligible: bool
    reserved: int
    available: int


@dataclass(frozen=True)
class AvailabilitySnapshot:
    variant_id: UUID
    as_of: datetime
    physical: int
    allocated: int
    unallocated: int
    eligible: int
    reserved: int
    unavailable: int
    available: int
    safety_stock: int
    balances: tuple[PhysicalAvailability, ...]
    unit: InventoryUnit | None = None
