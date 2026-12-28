"""Transactional Orders commands, never a second stock or financial writer."""
import hashlib
import json
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from uuid import UUID, uuid4, uuid5

from django.db.models import Q
from django.db.models.functions import Cast
from django.db.models import CharField
from django.utils import timezone

from audit import application as audit_application
from catalog import orders as catalog_orders
from catalog.contracts import MeasurementUnit
from identity.application import require_capability
from identity.contracts import Capability
from inventory import orders as inventory_orders
from inventory.contracts import InventoryUnit, ReservationLine
from inventory.locking import inventory_transaction
from inventory.quantities import parse_quantity

from .contracts import (MAX_ALLOCATIONS, MAX_EVENTS, MAX_INTEGER, MAX_MONEY, QUOTE_SECONDS,
    RESERVATION_SECONDS, MEASUREMENT_SECONDS, TERMINAL, STATES, OrderAction, OrderConflictError,
    OrderNotFoundError, OrderValidationError)
from .models import OrderQuote, Order, OrderLine, OrderEvent, OrderOperation, OrderMeasurement, PreparedAllocation
from .safety import isolated_orders
from .validation import normalize, positive, quantity, uuid, text

CAPABILITIES = {action: getattr(Capability, 'ORDERS_' + action.name) for action in OrderAction}


def _uuid(value):
    if not isinstance(value, UUID):
        raise OrderValidationError("Typed operation identity required")
    return value


def _event(actor, operation_id, quote, action, *, order=None, details=None):
    event = OrderEvent.objects.create(operation_id=operation_id, quote=quote, order=order,
        version=order.version if order else 0, actor_id=actor.actor_id, action=action, details=details or {})
    audit_application.record_order_event(actor=actor, event_id=event.pk, subject_id=order.pk if order else quote.pk, action=action)


def _eligible(row, stock):
    if not row['category_id'] or not row['product_active'] or not row['variant_active'] or not row['price'] or not row['measurement']:
        return False
    unit = row['measurement']['sale_unit']
    return row['price']['currency'] == 'ARS' and (
        unit == 'EACH' and row['price']['basis'] == 'PER_VARIANT' and stock.unit is InventoryUnit.EACH
        or unit in ('G', 'KG') and row['price']['basis'] == 'PER_KG' and stock.unit is InventoryUnit.G)


def _quote_snapshot(quote):
    return {"id": str(quote.pk), "state": 'EXPIRED' if quote.state == 'QUOTED' and quote.expires_at <= timezone.now() else quote.state,
        "expires_at": quote.expires_at.isoformat(), "created_at": quote.created_at.isoformat(), **quote.snapshot}


def _owned_order(actor, order_id, *, lock=False, customer_owner=None, customer_staff=False):
    rows = Order.objects
    if lock:
        rows = rows.select_for_update()
    rows = rows.filter(channel='ISOLATED_STOREFRONT', guest_owner__isnull=False) if customer_owner is not None or customer_staff else rows.filter(channel='INTERNAL_OPERATOR', guest_owner__isnull=True)
    if not customer_staff:
        rows = rows.filter(guest_owner_id=customer_owner) if customer_owner is not None else rows.filter(actor_id=actor.actor_id)
    order = rows.filter(pk=uuid(order_id)).first()
    if order is None:
        raise OrderNotFoundError("Order not found")
    return order


def _reservation(principal, order, capability):
    result = inventory_orders.inspect_order(principal=principal, reservation_id=order.reservation_id, order_id=order.pk, capability=capability, customer_owner=order.guest_owner_id)
    expected = {str(line.variant_id): line.base_quantity for line in order.lines.all()}
    actual = {}
    for row in result['allocations']:
        actual[row['variant_id']] = actual.get(row['variant_id'], 0) + int(row['base_quantity'])
    if actual != expected:
        raise OrderConflictError("Reservation allocation does not match original order")
    return result


def _snapshot(principal, order, capability, *, before_version=None):
    reservation = _reservation(principal, order, capability)
    events = order.events.order_by('-version')
    if before_version is not None:
        events = events.filter(version__lt=before_version)
    history = list(events[:51])
    lines = []
    for line in order.lines.order_by('ordinal'):
        prepared = list(line.preparation.select_related('measurement').order_by('allocation_id'))
        lines.append({**line.snapshot, 'id': str(line.pk), 'prepared_base_quantity': str(sum(p.quantity for p in prepared)),
            'preparation': [{'allocation_id': str(p.allocation_id), 'base_quantity': str(p.quantity),
                'measurement': p.measurement.snapshot if p.measurement else None} for p in prepared]})
    from .payments import web_status
    effective = order.state
    if effective not in TERMINAL and reservation['effective_state'] != 'ACTIVE':
        effective = 'EXPIRED' if reservation['effective_state'] == 'EXPIRED' else 'INVALIDATED'
    # Reuse the immutable creation fact already loaded with bounded history.
    # Older/paginated histories fall back to the unique version-one lookup.
    creation = next((event for event in history if event.version == 1 and event.action == 'orders.created'), None)
    payment = web_status(order, creation=creation)
    if payment.get('web_payment') == 'COVERED' and effective in {'EXPIRED', 'INVALIDATED'}:
        payment['web_payment'] = 'EXCEPTION'
    return {**payment, 'id': str(order.pk), 'quote_id': str(order.quote_id), 'actor_id': order.actor_id,
        'channel': order.channel, 'method': order.method, 'state': order.state, 'effective_state': effective,
        'version': str(order.version), 'currency': order.currency, 'total_ars': format(order.total_ars, '.2f'),
        'designation': 'FICTIONAL_WEB_SIMULATOR' if payment else 'FICTIONAL_UNSETTLED', 'created_at': order.created_at.isoformat(), 'updated_at': order.updated_at.isoformat(),
        'reservation': reservation, 'lines': lines,
        'history': [{'id': str(e.pk), 'operation_id': str(e.operation_id), 'version': str(e.version),
            'actor_id': e.actor_id, 'action': e.action, 'details': e.details, 'created_at': e.created_at.isoformat()} for e in history[:50]],
        'history_before_version': str(history[49].version) if len(history) > 50 else None,
        'notice': ('Simulación sin dinero real ni comprobante fiscal. La entrega requiere el pago simulado completo.'
                   if payment else 'Pedido ficticio sin pago ni comprobante fiscal. No autoriza entrega comercial real.')}


def _commercial_current(principal, order, capability):
    rows = {r['variant_id']: r for r in catalog_orders.order_variants(principal=principal,
        variant_ids=tuple(line.variant_id for line in order.lines.order_by('variant_id')), capability=capability)}
    return all(rows.get(line.snapshot['variant_id']) == line.snapshot['commercial'] for line in order.lines.all())


def _measurement_valid(measurement, base):
    if not measurement:
        return False
    observed = datetime.fromisoformat(measurement['observed_at'])
    age = (timezone.now() - observed).total_seconds()
    resolution = parse_quantity(measurement['resolution'], 'G', positive=True)
    significant = resolution
    while significant and significant % 10 == 0:
        significant //= 10
    return (-5 <= age <= MEASUREMENT_SECONDS and parse_quantity(measurement['net'], 'G', positive=True) == base
            and resolution <= 1_000_000 and significant in (1, 2, 5) and base % resolution == 0
            and measurement['verified'] is True and measurement['stable'] is True and measurement['provenance'] == 'FICTIONAL_MANUAL')


def _complete(order, reservation):
    prepared = {str(p.allocation_id): p for p in PreparedAllocation.objects.filter(line__order=order).select_related('line', 'measurement')}
    for allocation in reservation['allocations']:
        p = prepared.get(allocation['id'])
        if p is None or p.line.variant_id != UUID(allocation['variant_id']) or p.quantity != int(allocation['base_quantity']):
            raise OrderConflictError("Complete exact preparation required")
        if p.line.unit == 'G' and (p.measurement is None or not _measurement_valid(p.measurement.snapshot, p.quantity)):
            raise OrderConflictError("Fresh verified matching fictional mass required")


def _make_quote(principal, actor, operation_id, payload, *, customer_owner=None):
    capability = Capability.WEB_QUOTE if customer_owner is not None else Capability.ORDERS_QUOTE
    ids = tuple(UUID(line['variant_id']) for line in payload['lines'])
    variants = {v['variant_id']: v for v in catalog_orders.order_variants(principal=principal, variant_ids=ids, capability=capability)}
    stocks = inventory_orders.order_stock(principal=principal, variant_ids=ids, capability=capability)
    rows = []
    with localcontext() as context:
        context.prec = 60
        total = Decimal(0)
        for request in payload['lines']:
            identifier = UUID(request['variant_id']); v = variants[str(identifier)]; stock = stocks[identifier]
            _, base, accounting_unit = quantity(request['quantity'], request['unit'])
            if not _eligible(v, stock) or stock.available < base or stock.unit.value != accounting_unit:
                raise OrderConflictError("Commercial eligibility or availability changed")
            if (request['unit'] == 'EACH') != (v['measurement']['sale_unit'] == 'EACH'):
                raise OrderValidationError("Quote quantity is incompatible with declared sale unit")
            amount = catalog_orders.order_amount(principal=principal, variant_id=identifier,
                quantity=Decimal(request['quantity']), unit=MeasurementUnit(request['unit']), capability=capability)
            total += amount
            if amount > Decimal(MAX_MONEY) or total > Decimal(MAX_MONEY):
                raise OrderValidationError("Order monetary overflow")
            presentation = {}
            if customer_owner is not None:
                from catalog.storefront import checkout_presentation
                presentation = {'storefront': checkout_presentation(principal=principal, variant_id=identifier,
                    quantity=request['quantity'], unit=request['unit'], capability=capability)}
            rows.append({**request, **presentation, 'commercial': v, 'base_quantity': str(base), 'accounting_unit': accounting_unit,
                'amount_ars': format(amount, '.2f'), 'rounding': 'HALF_EVEN_CENTS_PER_LINE', 'requested_mass_is_measurement': False})
    quote = OrderQuote.objects.create(actor_id=actor.actor_id, guest_owner_id=customer_owner, channel='ISOLATED_STOREFRONT' if customer_owner is not None else 'INTERNAL_OPERATOR', snapshot={'lines': rows, 'total_ars': format(total, '.2f'), 'currency': 'ARS'}, expires_at=timezone.now() + timedelta(seconds=QUOTE_SECONDS))
    _event(actor, operation_id, quote, 'orders.quoted')
    return _quote_snapshot(quote)


def _create(principal, actor, operation_id, payload, *, customer_owner=None, payment_terms=None):
    capability = Capability.WEB_CREATE if customer_owner is not None else Capability.ORDERS_CREATE
    channel = 'ISOLATED_STOREFRONT' if customer_owner is not None else 'INTERNAL_OPERATOR'
    quote = OrderQuote.objects.select_for_update().filter(pk=uuid(payload['quote_id']), actor_id=actor.actor_id, guest_owner_id=customer_owner, channel=channel).first()
    if quote is None:
        raise OrderNotFoundError("Quote not found")
    if quote.state != 'QUOTED' or quote.expires_at <= timezone.now():
        raise OrderConflictError("Quote expired or already consumed")
    ids = tuple(UUID(line['variant_id']) for line in quote.snapshot['lines'])
    variants = {r['variant_id']: r for r in catalog_orders.order_variants(principal=principal, variant_ids=ids, capability=capability)}
    lines = []
    for row in quote.snapshot['lines']:
        if variants.get(row['variant_id']) != row['commercial']:
            raise OrderConflictError("Commercial snapshot changed; request a new quote explicitly")
        amount = catalog_orders.order_amount(principal=principal, variant_id=UUID(row['variant_id']),
            quantity=Decimal(row['quantity']), unit=MeasurementUnit(row['unit']), capability=capability)
        if format(amount, '.2f') != row['amount_ars']:
            raise OrderConflictError("Quoted arithmetic changed")
        if customer_owner is not None:
            from catalog.storefront import checkout_presentation
            current = checkout_presentation(principal=principal, variant_id=UUID(row['variant_id']),
                quantity=row['quantity'], unit=row['unit'], capability=capability)
            if current != row.get('storefront'):
                raise OrderConflictError('Publication or quantity policy changed; request a new quote explicitly')
        lines.append(ReservationLine(UUID(row['variant_id']), int(row['base_quantity']), InventoryUnit(row['accounting_unit'])))
    if quote.expires_at <= timezone.now():
        raise OrderConflictError("Quote expired while acquiring locks")
    if customer_owner is not None and Decimal(quote.snapshot["total_ars"]) <= 0:
        raise OrderConflictError("A positive simulated payment is required")
    identifier = uuid4(); expires = timezone.now() + timedelta(seconds=RESERVATION_SECONDS)
    reservation = inventory_orders.reserve_order(principal=principal, operation_id=uuid5(operation_id, 'orders.reserve'),
        order_id=identifier, expires_at=expires, lines=tuple(lines), customer_owner=customer_owner)
    if reservation['effective_state'] != 'ACTIVE' or len(reservation['allocations']) > MAX_ALLOCATIONS:
        raise OrderConflictError("Bounded active reservation required")
    order = Order.objects.create(id=identifier, actor_id=actor.actor_id, quote=quote, guest_owner_id=customer_owner, channel=channel, method=payload['method'],
        total_ars=Decimal(quote.snapshot['total_ars']), reservation_id=UUID(reservation['id']), reservation_expires_at=expires)
    for index, row in enumerate(quote.snapshot['lines'], 1):
        OrderLine.objects.create(order=order, ordinal=index, variant_id=UUID(row['variant_id']), base_quantity=int(row['base_quantity']),
            unit=row['accounting_unit'], amount_ars=Decimal(row['amount_ars']), snapshot=row)
    quote.state = 'CONSUMED'; quote.save(update_fields=['state'])
    details = {'method': order.method, 'reservation_id': str(order.reservation_id)}
    if customer_owner is not None:
        from .web_policy import WEB_POLICY
        details['payment_policy'] = WEB_POLICY
        if payment_terms is not None:
            from .web_policy import ExternalPaymentTerms as TypedTerms
            from .models import ExternalPaymentTerms
            if type(payment_terms) is not TypedTerms:
                raise OrderValidationError("Typed server-only provider terms required")
            context = payment_terms.snapshot()
            ExternalPaymentTerms.objects.create(order=order, context=context,
                context_sha256=hashlib.sha256(json.dumps(context, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
            details.update(payment_policy=payment_terms.policy, provider_terms=context)
    elif payment_terms is not None:
        raise OrderValidationError("External fake terms require a new guest order")
    _event(actor, operation_id, quote, 'orders.created', order=order, details=details)
    return _snapshot(principal, order, capability)


def _transition(principal, actor, operation_id, action, payload, *, customer=False):
    capability = getattr(Capability, 'CUSTOMER_' + action.name) if customer else CAPABILITIES[action]
    order = _owned_order(actor, payload['order_id'], lock=True, customer_staff=customer)
    if order.version != int(payload['expected_version']) or order.version >= MAX_INTEGER or order.events.count() >= MAX_EVENTS:
        raise OrderConflictError("Order version changed or history bound reached")
    if order.state in TERMINAL:
        raise OrderConflictError("Terminal order cannot reopen")
    # Same lock direction for every command: Catalog before Inventory rows.
    commercial_valid = True if action is OrderAction.CANCEL else _commercial_current(principal, order, capability)
    reservation = _reservation(principal, order, capability)
    details = {}
    if action is OrderAction.RECONCILE:
        original_effective = reservation['effective_state']
        inventory_orders.reconcile_order_reservation(principal=principal, operation_id=uuid5(operation_id, 'orders.reconcile'),
            reservation_id=order.reservation_id, order_id=order.pk, commercial_invalid=not commercial_valid, customer_owner=order.guest_owner_id)
        if original_effective != 'ACTIVE' or not commercial_valid:
            order.state = 'EXPIRED' if original_effective == 'EXPIRED' else 'INVALIDATED'
        event = 'orders.' + order.state.lower() if order.state in TERMINAL else 'orders.reconciled'
    else:
        if reservation['effective_state'] != 'ACTIVE' or not commercial_valid:
            raise OrderConflictError("Reservation or commercial contract is invalid; reconcile explicitly")
        if action is OrderAction.PREPARE:
            line = order.lines.filter(pk=uuid(payload['line_id'])).first()
            allocation = next((a for a in reservation['allocations'] if a['id'] == payload['allocation_id']), None)
            if line is None or allocation is None or allocation['variant_id'] != str(line.variant_id) or payload['unit'] != line.unit:
                raise OrderValidationError("Preparation must name its exact line/allocation/unit")
            base = parse_quantity(payload['quantity'], line.unit, positive=True)
            prior = PreparedAllocation.objects.filter(allocation_id=uuid(payload['allocation_id'])).first()
            if base > int(allocation['base_quantity']) or prior and base < prior.quantity:
                raise OrderConflictError("Preparation cannot exceed reserved stock or remove recorded picking")
            if order.state == 'READY' and (prior is None or base != prior.quantity):
                raise OrderConflictError("READY permits only explicit measurement re-verification")
            measurement = payload['measurement']
            if line.unit == 'G':
                if not _measurement_valid(measurement, base):
                    raise OrderValidationError("Matching fresh stable fictional mass required")
                if OrderMeasurement.objects.filter(pk=uuid(measurement['id'])).exists():
                    raise OrderConflictError("Measurement identity already used; do not reuse an old reading")
                measured = OrderMeasurement.objects.create(id=uuid(measurement['id']), line=line, actor_id=actor.actor_id, snapshot=measurement)
            else:
                if measurement is not None:
                    raise OrderValidationError("EACH has no mass evidence")
                measured = None
            before = prior.quantity if prior else 0
            PreparedAllocation.objects.update_or_create(allocation_id=uuid(payload['allocation_id']),
                defaults={'line': line, 'quantity': base, 'measurement': measured})
            if order.state != 'READY':
                order.state = 'PREPARING'
            details = {'line_id': str(line.pk), 'allocation_id': payload['allocation_id'], 'previous_base_quantity': str(before), 'base_quantity': str(base), 'measurement_id': measurement['id'] if measurement else None}
            event = 'orders.prepared'
        elif action is OrderAction.READY:
            if order.state != 'PREPARING':
                raise OrderConflictError("Preparation must precede READY")
            _complete(order, reservation); order.state = 'READY'; event = 'orders.ready'
        elif action is OrderAction.FULFILL:
            if order.state != 'READY':
                raise OrderConflictError("Only READY orders can be fulfilled")
            from .payments import require_coverage
            web_paid = require_coverage(order)
            _complete(order, reservation)
            trace = inventory_orders.finish_order_reservation(principal=principal, operation_id=uuid5(operation_id, 'orders.fulfill'), reservation_id=order.reservation_id, order_id=order.pk, consume=True, customer_owner=order.guest_owner_id)
            order.state = 'FULFILLED'; event = 'orders.fulfilled'
            details = {'method': order.method, 'designation': 'FICTIONAL_WEB_SIMULATOR' if web_paid else 'FICTIONAL_UNSETTLED', 'movements': [a['movement_id'] for a in trace['allocations']]}
        elif action is OrderAction.CANCEL:
            inventory_orders.finish_order_reservation(principal=principal, operation_id=uuid5(operation_id, 'orders.cancel'), reservation_id=order.reservation_id, order_id=order.pk, consume=False, customer_owner=order.guest_owner_id)
            order.state = 'CANCELLED'; event = 'orders.cancelled'; details = {'reason': payload['reason']}
        else:
            raise OrderValidationError("Unsupported transition")
    order.version += 1; order.save(update_fields=['state', 'version', 'updated_at'])
    _event(actor, operation_id, order.quote, event, order=order, details=details)
    return _snapshot(principal, order, capability)


@isolated_orders
@inventory_transaction
def execute(*, principal, action: OrderAction, operation_id: UUID, payload: dict):
    capability = CAPABILITIES.get(action)
    if capability is None:
        raise OrderValidationError("Explicit Orders action required")
    actor = require_capability(principal=principal, capability=capability)
    _uuid(operation_id)
    request = normalize(action, payload)
    digest = hashlib.sha256(json.dumps({'actor_id': actor.actor_id, 'action': action.value, 'payload': request}, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    prior = OrderOperation.objects.select_for_update().filter(pk=operation_id).first()
    if prior:
        if prior.channel != "INTERNAL_OPERATOR" or prior.actor_id != actor.actor_id or prior.action != action.value or prior.request_sha256 != digest:
            raise OrderConflictError("Operation UUID belongs to different actor/action/content")
        return _receipt(prior)
    if action is OrderAction.QUOTE:
        result = _make_quote(principal, actor, operation_id, request)
    elif action is OrderAction.CREATE:
        result = _create(principal, actor, operation_id, request)
    else:
        result = _transition(principal, actor, operation_id, action, request)
    operation = OrderOperation.objects.create(operation_id=operation_id, actor_id=actor.actor_id, action=action.value,
        request_sha256=digest, request=request, result=result)
    return _receipt(operation)


def _receipt(operation):
    return {'operation_id': str(operation.pk), 'actor_id': operation.actor_id, 'action': operation.action,
        'request_sha256': operation.request_sha256, 'request': operation.request, 'result': operation.result}


@isolated_orders
def lookup_operation(*, principal, operation_id: UUID):
    actor = require_capability(principal=principal, capability=Capability.ORDERS_RECOVER)
    operation = OrderOperation.objects.filter(pk=_uuid(operation_id), actor_id=actor.actor_id, channel="INTERNAL_OPERATOR").first()
    if operation is None:
        raise OrderNotFoundError("Operation not observed; absence is not proof of failure")
    return _receipt(operation)


@isolated_orders
def read_quote(*, principal, quote_id: UUID):
    actor = require_capability(principal=principal, capability=Capability.ORDERS_QUOTE)
    quote = OrderQuote.objects.filter(pk=_uuid(quote_id), actor_id=actor.actor_id, channel="INTERNAL_OPERATOR").first()
    if quote is None:
        raise OrderNotFoundError("Quote not found")
    return _quote_snapshot(quote)


@isolated_orders
@inventory_transaction
def read_order(*, principal, order_id: UUID, before_version: int | None = None):
    actor = require_capability(principal=principal, capability=Capability.ORDERS_READ)
    if before_version is not None and (type(before_version) is not int or not 1 <= before_version <= MAX_INTEGER):
        raise OrderValidationError("Bounded history version required")
    return _snapshot(principal, _owned_order(actor, str(_uuid(order_id))), Capability.ORDERS_READ, before_version=before_version)


@isolated_orders
def list_orders(*, principal, search='', state='', after: UUID | None = None):
    actor = require_capability(principal=principal, capability=Capability.ORDERS_READ)
    if not isinstance(search, str) or len(search) > 64 or search and not search.isprintable() or state and state not in STATES:
        raise OrderValidationError("Bounded search/state required")
    rows = Order.objects.filter(actor_id=actor.actor_id, channel="INTERNAL_OPERATOR").annotate(search_id=Cast('id', CharField())).order_by('-created_at', '-id')
    if search:
        rows = rows.filter(Q(search_id__startswith=search) | Q(lines__snapshot__commercial__product_name__istartswith=search) | Q(lines__snapshot__commercial__sku__istartswith=search)).distinct()
    if state:
        rows = rows.filter(state=state)
    if after is not None:
        anchor = rows.filter(pk=_uuid(after)).first()
        if anchor is None:
            raise OrderValidationError("Unknown actor-bound page cursor")
        rows = rows.filter(Q(created_at__lt=anchor.created_at) | Q(created_at=anchor.created_at, id__lt=anchor.pk))
    page = list(rows[:51])
    return {'items': [{'id': str(o.pk), 'state': o.state, 'version': str(o.version), 'method': o.method,
        'total_ars': format(o.total_ars, '.2f'), 'currency': 'ARS', 'created_at': o.created_at.isoformat(),
        'reservation_expires_at': o.reservation_expires_at.isoformat(), 'designation': 'FICTIONAL_UNSETTLED'} for o in page[:50]],
        'next_cursor': str(page[49].pk) if len(page) > 50 else None}


@isolated_orders
@inventory_transaction
def discover(*, principal, search='', after: UUID | None = None):
    require_capability(principal=principal, capability=Capability.ORDERS_DISCOVER)
    variants = catalog_orders.discover_order_variants(principal=principal, search=search, after=after)
    stocks = inventory_orders.order_stock(principal=principal, variant_ids=tuple(UUID(v['variant_id']) for v in variants[:50]), capability=Capability.ORDERS_DISCOVER)
    return {'items': [{**v, 'available_base_quantity': str(stocks[UUID(v['variant_id'])].available),
        'accounting_unit': stocks[UUID(v['variant_id'])].unit.value if stocks[UUID(v['variant_id'])].unit else None,
        'eligible': _eligible(v, stocks[UUID(v['variant_id'])]) and stocks[UUID(v['variant_id'])].available > 0} for v in variants[:50]],
        'next_cursor': variants[49]['variant_id'] if len(variants) > 50 else None}
