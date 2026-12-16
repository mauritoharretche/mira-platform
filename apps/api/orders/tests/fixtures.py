from datetime import datetime, timezone
from uuid import uuid4

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Permission

from inventory.quantities import format_quantity
from orders import application
from orders.contracts import OrderAction

PASSWORD = "fictional-orders-only-2026!"


def operator(name="fictional-orders-operator", permissions=None):
    user = get_user_model().objects.create_user(username=name, password=PASSWORD)
    query = Permission.objects.filter(content_type__app_label="orders").exclude(codename__startswith="customer_")
    if permissions is not None:
        query = query.filter(codename__in=permissions)
    user.user_permissions.add(*query)
    return user, authenticate(username=name, password=PASSWORD)


def command(principal, action, payload, operation_id=None):
    return application.execute(principal=principal, action=OrderAction(action), operation_id=operation_id or uuid4(), payload=payload)


def quote(principal, variants, quantity="1", unit="EACH"):
    return command(principal, "quote", {'lines': [{'variant_id': str(v.pk), 'quantity': quantity, 'unit': unit} for v in variants]})['result']


def create(principal, quoted, method="PICKUP", operation_id=None):
    return command(principal, "create", {'quote_id': quoted['id'], 'channel': 'INTERNAL_OPERATOR', 'method': method}, operation_id)['result']


def transition(principal, order, action, **extra):
    return command(principal, action, {'order_id': order['id'], 'expected_version': order['version'], **extra})['result']


def prepare(principal, order):
    for allocation in order['reservation']['allocations']:
        line = next(row for row in order['lines'] if row['variant_id'] == allocation['variant_id'])
        quantity = format_quantity(int(allocation['base_quantity']), line['accounting_unit'])
        measurement = None if line['accounting_unit'] == 'EACH' else {
            'id': str(uuid4()), 'net': quantity, 'unit': 'G', 'resolution': '0.001',
            'observed_at': datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
            'provenance': 'FICTIONAL_MANUAL', 'verified': True, 'stable': True}
        order = transition(principal, order, 'prepare', line_id=line['id'], allocation_id=allocation['id'],
            quantity=quantity, unit=line['accounting_unit'], measurement=measurement)
    return order
