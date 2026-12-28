from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from django.test import SimpleTestCase
from identity.application import require_capability
from identity.contracts import Capability, AuthenticationRequired, AccessDenied
from identity.integrations import PaymentIntegration, require_payment_integration
from orders.web_policy import ExternalPaymentTerms
from orders.contracts import OrderConflictError
from payments.contracts import PaymentValidationError, canonical
from payments.providers.contracts import CheckoutContext, CreateOutcome, LookupOutcome, RestResponse
from payments.providers.fake import FakeRestTransport
from payments.providers.mercadopago import MercadoPagoOrders, checkout_body, normalize
from .provider_fixtures import captured_resource


class ProviderContractTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.terms = ExternalPaymentTerms("10001", "20001")
        self.context = CheckoutContext(self.terms, uuid4().hex, str(uuid4()), "2.50", self.now + timedelta(seconds=900), self.now)
        self.lines = [{"amount_ars": "2.50", "quantity": "250", "unit": "G", "base_quantity": "250000",
                       "commercial": {"variant_label": "Avena ficticia"}}]
        self.transport = FakeRestTransport(self.terms)
        self.port = MercadoPagoOrders(transport=self.transport)
        self.body = checkout_body(self.context, self.lines, now=self.now)

    def create(self):
        return self.port.create(self.context, self.body)

    def test_exact_commercial_portion_and_mass_snapshot(self):
        import json
        body = json.loads(self.body)
        self.assertEqual(body["items"][0]["quantity"], 1)
        self.assertEqual(body["items"][0]["unit_price"], "2.50")
        self.assertIn("250 G", body["items"][0]["title"])
        self.assertEqual(self.lines[0]["base_quantity"], "250000")
        self.assertEqual(body["expiration_time"], "PT720S")

    def test_179_180_181_experimental_margin(self):
        for seconds, passes in [(179, False), (180, True), (181, True)]:
            with self.subTest(seconds=seconds):
                context = replace(self.context, deadline=self.now + timedelta(seconds=seconds))
                if passes:
                    self.assertIn(b'"expiration_time":"PT1S"', checkout_body(context, self.lines, now=self.now))
                else:
                    with self.assertRaises(PaymentValidationError):checkout_body(context, self.lines, now=self.now)

    def test_creation_is_not_capture(self):
        result = self.create()
        self.assertEqual(result.outcome, CreateOutcome.CREATED)
        self.assertEqual(result.observation["knowledge"], "PENDING")
        self.assertNotIn("checkout_url", result.observation)
        self.assertNotIn("payer", result.observation)

    def test_transport_failure_outcomes_are_not_financial_rejection(self):
        for scenario, expected in [("TIMEOUT", CreateOutcome.UNKNOWN), ("LOST", CreateOutcome.UNKNOWN),
                ("MALFORMED", CreateOutcome.UNKNOWN), ("UNAVAILABLE", CreateOutcome.UNKNOWN), ("REJECTED", CreateOutcome.REJECTED)]:
            with self.subTest(scenario=scenario):
                port = MercadoPagoOrders(transport=FakeRestTransport(self.terms, scenario=scenario))
                self.assertEqual(port.create(self.context, self.body).outcome, expected)

    def test_malformed_and_inconsistent_responses_are_unknown(self):
        self.create(); original = next(iter(self.transport.resources.values()))
        mutations = [{"id": None}, {"user_id": "999"}, {"external_reference": "wrong"},
            {"currency": "USD"}, {"total_amount": "2.51"}, {"total_amount": 2.5},
            {"created_date": "not-a-date"}, {"created_date": "2026-01-01"},
            {"status": "future_status"}, {"status_detail": "accredited"},
            {"integration_data": {}}, {"live_mode": True}, {"checkout_url": "https://evil.invalid/"},
            {"checkout_url": "https://www.mercadopago.com.ar@evil.invalid/checkout/v1/redirect"}]
        for mutation in mutations:
            with self.subTest(mutation=list(mutation)):
                value = {**original, **mutation}
                self.transport.enqueue(RestResponse(201, canonical(value).encode()))
                self.assertEqual(self.create().outcome, CreateOutcome.UNKNOWN)
        for body in [b'{}', b'{"id":"a","id":"b"}', b'{"x":NaN}', b'x'*65537, b'not-json']:
            with self.subTest(body_size=len(body)):
                self.transport.enqueue(RestResponse(201, body));self.assertEqual(self.create().outcome, CreateOutcome.UNKNOWN)

    def test_capture_requires_exact_unique_transaction_sum(self):
        self.create(); value = captured_resource(self.transport)
        self.assertEqual(normalize(value, self.context)["knowledge"], "CAPTURE_OBSERVED")
        for change in ["duplicate", "partial", "no_payments"]:
            invalid = deepcopy(value)
            if change == "duplicate":invalid["transactions"]["payments"] *= 2
            elif change == "partial":invalid["transactions"]["payments"][0]["paid_amount"] = "2.49"
            else:invalid["transactions"]["payments"] = []
            with self.subTest(change=change), self.assertRaises(PaymentValidationError):normalize(invalid, self.context)

    def test_rejected_transaction_with_open_order_is_not_closed(self):
        self.create(); value = deepcopy(next(iter(self.transport.resources.values())))
        value.update(status="failed", status_detail="rejected")
        self.assertFalse(normalize(value, self.context)["closed_unpaid"])
        value.update(status="canceled", status_detail="canceled")
        self.assertTrue(normalize(value, self.context)["closed_unpaid"])

    def test_empty_or_paginated_search_never_proves_failure(self):
        for value, expected in [({"data": [], "paging": {"total":"2","total_pages":"2","offset":"0","limit":"1"}}, LookupOutcome.NOT_OBSERVED),
                               ({"data": [], "paging": {}}, LookupOutcome.UNAVAILABLE)]:
            self.transport.enqueue(RestResponse(200, canonical(value).encode()))
            self.assertEqual(self.port.lookup(self.context).outcome, expected)
        self.create(); row = next(iter(self.transport.resources.values()))
        self.transport.enqueue(RestResponse(200, canonical({"data":[row,row],"paging":{"total":"2","total_pages":"1","offset":"0","limit":"20"}}).encode()))
        self.assertEqual(self.port.lookup(self.context).outcome, LookupOutcome.UNAVAILABLE)

    def test_fake_transport_and_scope_only_no_socket(self):
        with self.assertRaises(PaymentValidationError):MercadoPagoOrders(transport=object())
        with self.assertRaises(OrderConflictError):ExternalPaymentTerms("10001", "20001", mode="PRODUCTION")
        wrong = replace(self.context, terms=ExternalPaymentTerms("10002", "20001"))
        with self.assertRaises(PaymentValidationError):self.port.create(wrong,self.body)
        with patch('socket.socket',side_effect=AssertionError('Network is forbidden')):
            self.assertEqual(self.create().outcome,CreateOutcome.CREATED)
        self.port.transport=object()
        with self.assertRaises(PaymentValidationError):self.create()

    def test_integration_is_not_general_inventory_or_pos_authority(self):
        scope=PaymentIntegration(uuid4(),uuid4(),"guest:"+str(uuid4()),"MERCADO_PAGO","SANDBOX","10001","20001")
        for capability in [Capability.ADJUST_STOCK,Capability.POS_SETTLE,Capability.PAY_REFUND]:
            with self.subTest(capability=capability),self.assertRaises((AuthenticationRequired,AccessDenied)):
                require_capability(principal=scope,capability=capability)
        with self.assertRaises(AccessDenied):
            require_payment_integration(principal=scope,binding_id=uuid4(),order_id=scope.order_id,
                owner_actor_id=scope.owner_actor_id,provider=scope.provider,mode=scope.mode,receiver=scope.receiver,application=scope.application)

    def test_mixed_items_and_float_or_sum_mismatch(self):
        lines=self.lines+[{'amount_ars':'1.00','quantity':'1','unit':'EACH','commercial':{'variant_label':'Frasco ficticio'}}]
        body=checkout_body(replace(self.context,amount_ars='3.50'),lines,now=self.now)
        self.assertIn(b'"total_amount":"3.50"',body)
        with self.assertRaises(PaymentValidationError):checkout_body(self.context,lines,now=self.now)
        with self.assertRaises(PaymentValidationError):checkout_body(self.context,[{**self.lines[0],'amount_ars':2.5}],now=self.now)
