"""Pure interpretation of immutable order creation facts."""
from dataclasses import dataclass, asdict
import re
from .contracts import OrderConflictError

WEB_POLICY = "SIMULATED_FULL_V1"
EXTERNAL_FAKE_POLICY = "EXTERNAL_FULL_MP_FAKE_V1"


@dataclass(frozen=True)
class ExternalPaymentTerms:
    """Server-supplied fictional terms; no public surface selects these fields."""
    receiver: str
    application: str
    provider: str = "MERCADO_PAGO"
    mode: str = "SANDBOX"
    transport: str = "FICTIONAL_REST_V1"
    policy: str = EXTERNAL_FAKE_POLICY

    def __post_init__(self):
        if (self.provider != "MERCADO_PAGO" or self.mode != "SANDBOX"
                or self.transport != "FICTIONAL_REST_V1" or self.policy != EXTERNAL_FAKE_POLICY
                or any(not isinstance(v, str) or not re.fullmatch(r"[1-9][0-9]{0,31}", v)
                       for v in (self.receiver, self.application))):
            raise OrderConflictError("Only explicit isolated fake provider terms are enabled")

    def snapshot(self):
        return asdict(self)


def requires_full_payment(details, method, reservation_id):
    original = {"method": method, "reservation_id": str(reservation_id)}
    if details == original:
        return False
    if isinstance(details, dict) and set(details) == set(original) | {"payment_policy", "provider_terms"}:
        try:
            terms = ExternalPaymentTerms(**details["provider_terms"])
        except (TypeError, ValueError):
            raise OrderConflictError("Invalid immutable provider terms") from None
        if details == {**original, "payment_policy": EXTERNAL_FAKE_POLICY, "provider_terms": terms.snapshot()}:
            return True
    if details != {**original, "payment_policy": WEB_POLICY}:
        raise OrderConflictError("Unknown order payment policy")
    return True


def check_coverage(required, total, funding):
    if funding is None:
        if required:
            raise OrderConflictError("Full simulated payment required before delivery")
        return
    if funding.state != "COVERED" or funding.secured_ars != total:
        raise OrderConflictError("This order requires complete confirmed simulated payment coverage")
