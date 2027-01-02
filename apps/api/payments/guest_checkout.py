"""Guest-owned initiation and read-only recovery of the existing fake provider.

Acceptance is immutable, the financial projection is current and independent.
No GET or replay dispatches; no capability is granted to a guest or browser.
"""
from uuid import UUID
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from identity.application import require_capability
from identity.contracts import Capability, AccessDenied
from identity.guests import reserve_guest_attempt, GuestCredential
from identity.guest_safety import isolated_storefront
from identity.integrations import GuestCheckoutAuthority
from inventory.locking import inventory_transaction
from orders import customer
from orders.contracts import OrderConflictError, OrderNotFoundError
from . import checkout_contracts as contract, provider_service as provider
from .contracts import PaymentConflictError, PaymentValidationError, version
from .models import PaymentOperation, PaymentIntent, ProviderBinding, ProviderApplication


def _ids(*values):
    if any(not isinstance(v, UUID) for v in values):
        raise PaymentValidationError('Persistent UUIDs required')


def _receipt(row):
    return {'profile': contract.PROFILE, 'operation_id': str(row.pk),
        'owner_id': row.actor_id.removeprefix('guest:'), 'order_id': row.request['order_id'],
        'expected_version': row.request['expected_version'], 'accepted': True,
        'checkout_path': contract.checkout_path(row.pk)}


@inventory_transaction
def _accept(principal, order_id, operation_id, expected_version):
    actor = require_capability(principal=principal, capability=Capability.WEB_PAY)
    # Ownership before replay/existence; staff credentials cannot borrow guest UI.
    order = customer.read_order(principal=principal, order_id=order_id)
    if order.get('payment_profile') != contract.PROFILE:
        raise PaymentConflictError('An existing simulator order cannot become external')
    prior = PaymentOperation.objects.filter(pk=operation_id).first()
    authority = GuestCheckoutAuthority(principal, order_id)
    internal = provider._prepare(principal=authority, operation_id=operation_id,
        order_id=order_id, terms=contract.terms(), action='guest_checkout', expected_version=expected_version)
    row = PaymentOperation.objects.get(pk=operation_id, actor_id=actor.actor_id)
    return _receipt(row), UUID(internal['result']['command_id']), prior is None


@isolated_storefront
@inventory_transaction
def projection(*, principal, order_id):
    _ids(order_id)
    actor = require_capability(principal=principal, capability=Capability.WEB_PAY)
    order = customer.read_order(principal=principal, order_id=order_id)
    if order.get('payment_profile') != contract.PROFILE:
        raise PaymentConflictError('Fictional provider order required')
    intent = PaymentIntent.objects.filter(order_id=order_id, actor_id=actor.actor_id).first()
    binding = ProviderBinding.objects.filter(intent=intent).first() if intent else None
    state = 'READY'
    if binding:
        funding = order.get('web_payment')
        attempt = binding.attempts.order_by('-created_at', '-pk').first()
        if (provider._unresolved_resource_conflict(binding) or provider._reconciliation_pending(binding)
                or funding in {'BLOCKED', 'EXCEPTION'} or (attempt and attempt.knowledge == 'REVIEW')):
            state = 'REQUIRES_REVIEW'
        elif (funding == 'COVERED' and format(intent.amount_ars, '.2f') == order['total_ars']
                and ProviderApplication.objects.filter(intent=intent, kind='APPLIED').exists()):
            state = 'CREDITED'
        elif attempt and attempt.knowledge == 'CLOSED_UNPAID' and not provider._observed_money(binding):
            state = 'CLOSED_UNPAID'
        else:
            state = 'PENDING' if attempt and attempt.knowledge == 'PENDING' else 'UNCERTAIN'
    if state != 'REQUIRES_REVIEW' and order['effective_state'] in {'CANCELLED', 'CANCELED', 'EXPIRED', 'INVALIDATED'}:
        state = ('REQUIRES_REVIEW' if order['effective_state']=='INVALIDATED' or binding and provider._observed_money(binding)
                 else order['effective_state'])
    return {'profile': contract.PROFILE, 'owner_id': actor.actor_id.removeprefix('guest:'),
        'order_id': str(order_id), 'version': order['version'], 'amount_ars': order['total_ars'],
        'currency': 'ARS', 'state': state, 'order_state': order['effective_state'],
        'reservation_expires_at': order['reservation_expires_at'], 'as_of': timezone.now().isoformat(),
        'can_start': settings.STOREFRONT_PROVIDER_CHECKOUT_ENABLED is True and state == 'READY' and order['effective_state'] == 'RESERVED'
            and (timezone.datetime.fromisoformat(order['reservation_expires_at'])-timezone.now()).total_seconds() >= 180}


@isolated_storefront
def start(*, principal, order_id, operation_id, expected_version):
    if type(principal) is not GuestCredential:
        raise AccessDenied('Guest credential required')
    contract.require_enabled(); _ids(order_id, operation_id); version(expected_version)
    if transaction.get_connection().in_atomic_block:
        raise PaymentConflictError('Checkout requires independent committed phases')
    require_capability(principal=principal, capability=Capability.WEB_PAY)
    reserve_guest_attempt(principal=principal, action='payment')
    receipt, command_id, created = _accept(principal, order_id, operation_id, expected_version)
    if created:
        # An exception after acceptance leaves a recoverable operation. Never retry.
        provider.dispatch(principal=GuestCheckoutAuthority(principal, order_id), command_id=command_id,
                          port=contract.port())
    return {'receipt': receipt, 'projection': projection(principal=principal, order_id=order_id)}


@isolated_storefront
def recover(*, principal, operation_id):
    _ids(operation_id)
    actor = require_capability(principal=principal, capability=Capability.WEB_RECOVER)
    row = PaymentOperation.objects.filter(pk=operation_id, actor_id=actor.actor_id, action='guest_checkout').first()
    if row is None:
        raise OrderNotFoundError('Operation not observed; absence does not prove failure')
    return {'receipt': _receipt(row), 'projection': projection(principal=principal, order_id=UUID(row.request['order_id']))}
