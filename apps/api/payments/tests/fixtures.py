from uuid import UUID, uuid4

from django.contrib.auth.models import Permission

from orders.tests.fixtures import operator, quote, create
from payments import application
from pos.tests.fixtures import prepare_catalog_stock


def prepare_payment(name="fictional-payment-operator", permissions=None):
    _, _, _, variants = prepare_catalog_stock(prefix=name, each=10)
    user, principal = operator(name)
    query = Permission.objects.filter(content_type__app_label="payments")
    if permissions is not None:
        query = query.filter(codename__in=permissions)
    user.user_permissions.add(*query)
    order = create(principal, quote(principal, variants[:1]))
    return user, principal, order, variants


def command(principal, action, value, operation_id=None):
    return application.execute(principal=principal, operation_id=operation_id or uuid4(), action=action, value=value)


def intent(principal, order):
    return command(principal, "intent", {"order_id": order["id"], "expected_version": order["version"]})["result"]["intent_id"]


def attempt(principal, intent_id, scenario="APPROVE"):
    return command(principal, "attempt", {"intent_id": intent_id, "scenario": scenario})["result"]["command_id"]


def read(principal, intent_id):
    return application.read_intent(principal=principal, intent_id=UUID(intent_id))
