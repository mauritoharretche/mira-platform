"""Internal binding-scoped payment authority, never a user or HTTP credential.

The trusted Payments boundary constructs a scope from persisted, verified binding
data after its caller is authorized. A scope is not proof of provider authenticity.
No general capability checker accepts it; public input must never construct one.
"""
from dataclasses import dataclass
import re
from uuid import UUID

from .contracts import AccessDenied, ActorContext


@dataclass(frozen=True)
class PaymentIntegration:
    binding_id: UUID
    order_id: UUID
    owner_actor_id: str
    provider: str
    mode: str
    receiver: str
    application: str

    def __post_init__(self):
        if (not isinstance(self.binding_id, UUID) or not isinstance(self.order_id, UUID)
                or not isinstance(self.owner_actor_id, str)
                or not re.fullmatch(r"guest:[0-9a-f-]{36}|[1-9][0-9]{0,18}", self.owner_actor_id)
                or self.provider != "MERCADO_PAGO" or self.mode != "SANDBOX"
                or any(not isinstance(v, str) or not re.fullmatch(r"[1-9][0-9]{0,31}", v)
                       for v in (self.receiver, self.application))):
            raise AccessDenied("Invalid isolated integration scope")


def require_payment_integration(*, principal, binding_id, order_id, owner_actor_id,
                                provider, mode, receiver, application):
    expected = PaymentIntegration(binding_id, order_id, owner_actor_id, provider,
                                  mode, receiver, application)
    if type(principal) is not PaymentIntegration or principal != expected:
        raise AccessDenied("Payment integration scope mismatch")
    return ActorContext(actor_id="integration:mercadopago:" + str(binding_id))
