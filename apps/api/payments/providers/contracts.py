"""Typed provider knowledge; transport acceptance is never financial capture."""
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol

from orders.web_policy import ExternalPaymentTerms


class CreateOutcome(Enum):
    CREATED = "Created"
    REJECTED = "Rejected"
    UNKNOWN = "Unknown"


class LookupOutcome(Enum):
    OBSERVED = "Observed"
    NOT_OBSERVED = "NotObserved"
    UNAVAILABLE = "Unavailable"


@dataclass(frozen=True)
class CheckoutContext:
    terms: ExternalPaymentTerms
    reference: str
    idempotency_key: str
    amount_ars: str
    deadline: datetime
    created_at: datetime


@dataclass(frozen=True)
class RestRequest:
    method: str
    path: str
    headers: tuple[tuple[str, str], ...] = ()
    body: bytes = b""


@dataclass(frozen=True)
class RestResponse:
    status: int
    body: bytes


@dataclass(frozen=True)
class CreateResult:
    outcome: CreateOutcome
    observation: dict | None = None
    reason: str = ""


@dataclass(frozen=True)
class LookupResult:
    outcome: LookupOutcome
    observation: dict | None = None
    reason: str = ""


class CheckoutPort(Protocol):
    def create(self, context: CheckoutContext, body: bytes) -> CreateResult: ...
    def lookup(self, context: CheckoutContext, resource_id: str | None) -> LookupResult: ...
