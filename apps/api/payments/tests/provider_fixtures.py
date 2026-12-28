"""Explicit fictional fixtures; never grants permissions outside the test runner."""
from copy import deepcopy
from uuid import UUID, uuid4

from django.contrib.auth.models import Permission
from django.contrib.auth import get_user_model, authenticate
from orders import customer
from orders.contracts import OrderAction
from orders.web_policy import ExternalPaymentTerms
from storefront.tests.fixtures import prepare_storefront, guest, quote
from payments import provider_service
from payments.providers.fake import FakeRestTransport
from payments.providers.mercadopago import MercadoPagoOrders


def prepared(*, scenario="CREATED", each=10, quantity="1", unit="EACH", mass=False, accept=True):
    preparer, _, _, variants, _ = prepare_storefront(prefix="FIC-PAY03B", each=each)
    username = "fictional-provider-" + uuid4().hex[:12]
    user = get_user_model().objects.create_user(username=username, password="fictional-provider-only-2026!")
    user.user_permissions.add(Permission.objects.get(content_type__app_label="payments", codename="manage_provider"))
    manager = authenticate(username=username, password="fictional-provider-only-2026!")
    owner = guest()
    quoted = quote(owner, variants[1 if mass else 0], quantity, unit)
    terms = ExternalPaymentTerms("10001", "20001")
    order = customer.execute(principal=owner, action=OrderAction.CREATE, operation_id=uuid4(),
        payload={"quote_id": quoted["id"], "channel": customer.CHANNEL, "method": "PICKUP"}, payment_terms=terms)["result"]
    operation = uuid4()
    receipt = provider_service.prepare(principal=manager, operation_id=operation, order_id=UUID(order["id"]), terms=terms) if accept else None
    transport = FakeRestTransport(terms, scenario=scenario)
    return {"manager": manager, "preparer": preparer, "owner": owner, "variants": variants, "order": order, "terms": terms,
            "operation": operation, "receipt": receipt, "command": UUID(receipt["result"]["command_id"]) if receipt else None,
            "transport": transport, "port": MercadoPagoOrders(transport=transport)}


def captured_resource(transport):
    value = deepcopy(next(iter(transport.resources.values())))
    value.update(status="processed", status_detail="accredited", total_paid_amount=value["total_amount"])
    value["transactions"] = {"payments": [{"id": "PAY" + uuid4().hex.upper(), "amount": value["total_amount"],
        "paid_amount": value["total_amount"], "status": "processed", "status_detail": "accredited"}]}
    return value
