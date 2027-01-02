"""Isolated customer ownership and actual staff authority over the shared Orders engine.

No guest borrows an operator principal. Rejected normalized commands leave an
immutable receipt after the business savepoint rolls back, preventing a delayed
copy of the same UUID from later turning a definite rejection into a commit.
"""
import hashlib
import json
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from identity.application import require_capability
from identity.contracts import Capability
from identity.guests import GuestCredential, GuestLimited, guest_owner, reserve_guest_attempt
from identity.guest_safety import isolated_storefront
from inventory.locking import inventory_transaction
from inventory.contracts import StockConflictError, InventoryValidationError
from catalog.application import CatalogValidationError, VariantNotFoundError
from . import application as engine
from .contracts import OrderAction, OrderConflictError, OrderNotFoundError, OrderValidationError
from .models import Order, OrderOperation, OrderQuote
from .validation import normalize

CHANNEL = 'ISOLATED_STOREFRONT'
GUEST_ACTIONS = {OrderAction.QUOTE: Capability.WEB_QUOTE, OrderAction.CREATE: Capability.WEB_CREATE}
STAFF_ACTIONS = {action: getattr(Capability, 'CUSTOMER_' + action.name) for action in OrderAction if action not in GUEST_ACTIONS}
REJECTIONS = (OrderConflictError, OrderNotFoundError, OrderValidationError, StockConflictError,
              InventoryValidationError, CatalogValidationError, VariantNotFoundError, GuestLimited)


def public_quote(value):
    return {key: value[key] for key in ('id', 'state', 'expires_at', 'created_at', 'currency', 'total_ars')} | {
        'lines': [{key: row[key] for key in ('variant_id', 'quantity', 'unit', 'amount_ars', 'storefront')}
                  for row in value['lines']]}


def public_order(value):
    return {key: value[key] for key in ('id', 'quote_id', 'method', 'state', 'effective_state', 'version',
        'currency', 'total_ars', 'designation', 'created_at', 'updated_at', 'notice')} | {
        **({'web_payment': value['web_payment']} if 'web_payment' in value else {}),
        **({'payment_profile': value['payment_profile']} if 'payment_profile' in value else {}),
        'reservation_expires_at': value['reservation']['expires_at'],
        'lines': [{key: row[key] for key in ('id', 'variant_id', 'quantity', 'unit', 'amount_ars', 'storefront')}
                  for row in value['lines']],
        'history': [{key: event[key] for key in ('version', 'action', 'created_at')} for event in value['history']],
        'history_before_version': value['history_before_version']}


def _receipt(row, *, guest):
    result = row.result
    if guest and row.outcome == 'COMMITTED':
        result = public_quote(result) if row.action == 'quote' else public_order(result)
    return {'operation_id': str(row.pk), 'owner_id': str(row.guest_owner_id), 'channel': CHANNEL,
            **({} if guest else {'actor_id': row.actor_id}), 'action': row.action, 'outcome': row.outcome,
            'request': row.request, 'result': result}


def _prior(operation_id, actor, action, digest):
    prior = OrderOperation.objects.select_for_update().filter(pk=operation_id).first()
    if prior and (prior.channel != CHANNEL or prior.actor_id != actor.actor_id or prior.action != action.value or prior.request_sha256 != digest):
        raise OrderConflictError('Operation identity is already bound to another command')
    return prior


@inventory_transaction
def _execute(*, principal, actor, action, operation_id, request, owner, guest, limited, payment_terms=None):
    # Refresh authority after any wait on the shared Inventory gate.
    require_capability(principal=principal, capability=(GUEST_ACTIONS if guest else STAFF_ACTIONS)[action])
    identity = {'actor_id': actor.actor_id, 'channel': CHANNEL, 'action': action.value, 'payload': request}
    if payment_terms is not None:
        identity['server_provider_terms'] = payment_terms.snapshot()
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    prior = _prior(operation_id, actor, action, digest)
    if prior:
        return _receipt(prior, guest=guest)
    outcome = 'COMMITTED'
    try:
        with transaction.atomic():
            if limited:
                raise GuestLimited('Guest attempt budget exhausted')
            if guest:
                if action is OrderAction.QUOTE:
                    if len(request['lines']) > 10 or OrderQuote.objects.filter(guest_owner=owner, state='QUOTED', expires_at__gt=timezone.now()).count() >= 20:
                        raise GuestLimited('Bounded guest quote capacity reached')
                    if OrderQuote.objects.filter(channel=CHANNEL, state='QUOTED', expires_at__gt=timezone.now()).count() >= 200:
                        raise GuestLimited('Bounded pilot quote capacity reached')
                    result = engine._make_quote(principal, actor, operation_id, request, customer_owner=owner.pk)
                else:
                    active = Order.objects.filter(channel=CHANNEL, state__in=['RESERVED', 'PREPARING', 'READY'], reservation_expires_at__gt=timezone.now())
                    if active.count() >= 20 or active.filter(guest_owner=owner).count() >= 2:
                        raise GuestLimited('Bounded pilot reservation capacity reached')
                    result = engine._create(principal, actor, operation_id, request, customer_owner=owner.pk, payment_terms=payment_terms)
                    if payment_terms is not None:
                        result['payment_profile'] = 'FICTIONAL_PROVIDER_CHECKOUT_V1'
            else:
                order = engine._owned_order(actor, request['order_id'], lock=True, customer_staff=True)
                owner = order.guest_owner
                result = engine._transition(principal, actor, operation_id, action, request, customer=True)
    except REJECTIONS as error:
        outcome = 'REJECTED'
        # Stable, non-sensitive classification. No exception strings or fabricated domain events.
        result = {'code': 'limited' if isinstance(error, GuestLimited) else 'conflict' if isinstance(error, (OrderConflictError, StockConflictError)) else 'rejected',
                  'notice': 'No se aplicó esta operación. Revisá el estado vigente y decidí explícitamente cómo continuar.'}
    if owner is None:
        # A denied/nonexistent staff order has no authenticated customer reference.
        raise OrderNotFoundError('Customer order not found')
    row = OrderOperation.objects.create(operation_id=operation_id, actor_id=actor.actor_id, action=action.value,
        channel=CHANNEL, guest_owner=owner, outcome=outcome, request_sha256=digest, request=request, result=result)
    return _receipt(row, guest=guest)


@isolated_storefront
def execute(*, principal, action, operation_id, payload, payment_terms=None):
    # INTERNAL typed argument only: HTTP payload normalization never accepts it.
    if payment_terms is not None:
        from .web_policy import ExternalPaymentTerms
        if (type(payment_terms) is not ExternalPaymentTerms or action is not OrderAction.CREATE
                or not isinstance(principal, GuestCredential)):
            raise OrderValidationError('External terms are only for internal fake guest creation')
    guest = isinstance(principal, GuestCredential)
    capability = (GUEST_ACTIONS if guest else STAFF_ACTIONS).get(action)
    if capability is None:
        from identity.contracts import AccessDenied
        raise AccessDenied('Customer command authority denied')
    actor = require_capability(principal=principal, capability=capability)  # Before validation/existence.
    owner = guest_owner(principal=principal) if guest else None
    engine._uuid(operation_id)
    request = normalize(action, payload, channel=CHANNEL)
    limited = False
    if guest:
        try:
            reserve_guest_attempt(principal=principal, action=action.value)
        except GuestLimited:
            limited = True
    return _execute(principal=principal, actor=actor, action=action, operation_id=operation_id,
                    request=request, owner=owner, guest=guest, limited=limited, payment_terms=payment_terms)


@isolated_storefront
def lookup_operation(*, principal, operation_id):
    guest = isinstance(principal, GuestCredential)
    actor = require_capability(principal=principal, capability=Capability.WEB_RECOVER if guest else Capability.CUSTOMER_RECOVER)
    row = OrderOperation.objects.filter(pk=engine._uuid(operation_id), channel=CHANNEL, actor_id=actor.actor_id).first()
    if row is None:
        raise OrderNotFoundError('Operation not observed; absence is not proof of failure')
    return _receipt(row, guest=guest)


@isolated_storefront
def read_quote(*, principal, quote_id):
    actor = require_capability(principal=principal, capability=Capability.WEB_QUOTE)
    owner = guest_owner(principal=principal)
    quote = OrderQuote.objects.filter(pk=engine._uuid(quote_id), actor_id=actor.actor_id, guest_owner=owner, channel=CHANNEL).first()
    if quote is None:
        raise OrderNotFoundError('Quote not found')
    return public_quote(engine._quote_snapshot(quote))


@isolated_storefront
@inventory_transaction
def read_order(*, principal, order_id, before_version=None):
    guest = isinstance(principal, GuestCredential)
    capability = Capability.WEB_READ if guest else Capability.CUSTOMER_READ
    actor = require_capability(principal=principal, capability=capability)
    if before_version is not None and (type(before_version) is not int or not 1 <= before_version <= 2**63-1):
        raise OrderValidationError('Bounded history version required')
    owner = guest_owner(principal=principal) if guest else None
    order = engine._owned_order(actor, str(engine._uuid(order_id)), customer_owner=owner.pk if owner else None, customer_staff=not guest)
    value = engine._snapshot(principal, order, capability, before_version=before_version)
    if guest:
        result = public_order(value)
        # Derive from immutable terms; never relabel historical receipts.
        if hasattr(order, 'external_payment_terms'):
            result['payment_profile'] = 'FICTIONAL_PROVIDER_CHECKOUT_V1'
        return result
    return value


@isolated_storefront
def list_orders(*, principal):
    guest = isinstance(principal, GuestCredential)
    require_capability(principal=principal, capability=Capability.WEB_READ if guest else Capability.CUSTOMER_READ)
    rows = Order.objects.filter(channel=CHANNEL)
    if guest:
        rows = rows.filter(guest_owner=guest_owner(principal=principal))
    rows = rows.order_by('-created_at', '-id')[:50]
    return {'items': [{'id': str(o.pk), 'state': o.state, 'method': o.method, 'version': str(o.version),
        'total_ars': format(o.total_ars, '.2f'), 'currency': 'ARS', 'created_at': o.created_at.isoformat()} for o in rows]}
