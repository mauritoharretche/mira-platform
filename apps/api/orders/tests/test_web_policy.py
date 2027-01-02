from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

from orders.contracts import OrderConflictError
from orders.web_policy import WEB_POLICY, check_coverage, requires_full_payment


class WebPolicyTests(TestCase):
    def setUp(self):
        self.reservation = uuid4()
        self.details = {"method": "PICKUP", "reservation_id": str(self.reservation)}
        self.total = Decimal("25.00")

    def test_legacy_shape_retains_unpaid_behavior(self):
        self.assertFalse(requires_full_payment(self.details, "PICKUP", self.reservation))
        check_coverage(False, self.total, None)

    def test_new_policy_blocks_absent_attempt(self):
        details = {**self.details, "payment_policy": WEB_POLICY}
        self.assertTrue(requires_full_payment(details, "PICKUP", self.reservation))
        with self.assertRaises(OrderConflictError):
            check_coverage(True, self.total, None)

    def test_unrecognized_or_unbound_creation_is_denied(self):
        for details in (None, {}, {**self.details, "payment_policy": None},
                        {**self.details, "method": "DELIVERY"},
                        {**self.details, "reservation_id": str(uuid4())}):
            with self.subTest(details=details), self.assertRaises(OrderConflictError):
                requires_full_payment(details, "PICKUP", self.reservation)

    def test_nonfinal_and_exception_states_never_enable_fulfillment(self):
        for state in ("PENDING", "BLOCKED", "EXCEPTION", "UNKNOWN"):
            with self.subTest(state=state), self.assertRaises(OrderConflictError):
                check_coverage(True, self.total, SimpleNamespace(state=state, secured_ars=self.total))

    def test_partial_and_excess_amounts_block_delivery_even_on_legacy_funding(self):
        for amount in ("0.00", "24.99", "25.01"):
            for required in (False, True):
                with self.subTest(amount=amount, required=required), self.assertRaises(OrderConflictError):
                    check_coverage(required, self.total, SimpleNamespace(state="COVERED", secured_ars=Decimal(amount)))

    def test_exact_confirmation_accepts(self):
        check_coverage(True, self.total, SimpleNamespace(state="COVERED", secured_ars=self.total))


from django.test import TransactionTestCase


class GuestCheckoutCompatibilityTests(TransactionTestCase):
    def test_only_new_typed_orders_receive_explicit_profile(self):
        from storefront.tests.fixtures import prepare_storefront,guest,quote,create
        from orders import customer
        from orders.contracts import OrderAction
        from orders.web_policy import ExternalPaymentTerms
        from uuid import uuid4,UUID
        _,_,_,variants,_=prepare_storefront(prefix='FIC-D-COMPAT')
        owner=guest();old=create(owner,quote(owner,variants[0],'1','EACH'))
        self.assertNotIn('payment_profile',old['result'])
        new=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),
            payload={'quote_id':quote(owner,variants[1],'250','G')['id'],'channel':customer.CHANNEL,'method':'PICKUP'},
            payment_terms=ExternalPaymentTerms('10001','20001'))
        self.assertEqual(new['result']['payment_profile'],'FICTIONAL_PROVIDER_CHECKOUT_V1')
        self.assertNotIn('payment_profile',customer.read_order(principal=owner,order_id=UUID(old['result']['id'])))
