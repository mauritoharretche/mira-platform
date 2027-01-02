"""Versioned local guest checkout boundary; no provider credentials or contact."""
from functools import lru_cache
from uuid import UUID
from django.conf import settings
from identity.contracts import AccessDenied
from identity.guest_safety import require_storefront_context
from orders.web_policy import ExternalPaymentTerms
from .contracts import PaymentValidationError, version

PROFILE = 'FICTIONAL_PROVIDER_CHECKOUT_V1'


def require_enabled():
    require_storefront_context()
    if settings.STOREFRONT_PROVIDER_CHECKOUT_ENABLED is not True:
        raise AccessDenied('Fictional guest checkout disabled')


def terms():
    # No environment/provider IDs can be selected by public input.
    return ExternalPaymentTerms('10001', '20001')


@lru_cache(maxsize=1)
def port():
    from .providers.fake import FakeRestTransport
    from .providers.mercadopago import MercadoPagoOrders
    require_enabled()
    return MercadoPagoOrders(transport=FakeRestTransport(terms()))


def request_version(value):
    if not isinstance(value, dict) or set(value) != {'expected_version'}:
        raise PaymentValidationError('Exact checkout fields required')
    version(value['expected_version'])
    return value['expected_version']


def checkout_path(operation_id):
    if not isinstance(operation_id, UUID):
        raise PaymentValidationError('Persistent UUID required')
    return '/tienda/checkout-ficticio/' + str(operation_id)
