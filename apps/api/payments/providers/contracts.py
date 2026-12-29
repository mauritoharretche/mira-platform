"""Typed provider knowledge; transport acceptance is never financial capture."""
from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class ResourceProbe:
    """Bounded transient untrusted response; never a funding observation."""
    outcome: LookupOutcome
    terms: ExternalPaymentTerms
    resource_id: str
    reference: str = ""
    payload: bytes = field(default=b"", repr=False)
    reason: str = ""


class CheckoutPort(Protocol):
    def create(self, context: CheckoutContext, body: bytes) -> CreateResult: ...
    def lookup(self, context: CheckoutContext, resource_id: str | None) -> LookupResult: ...
    def discover(self, terms: ExternalPaymentTerms, resource_id: str) -> ResourceProbe: ...
    def verify_discovery(self, probe: ResourceProbe, context: CheckoutContext) -> LookupResult: ...
