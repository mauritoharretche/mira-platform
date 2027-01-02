from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4
from django.db import close_old_connections, connections
from django.test import TransactionTestCase, override_settings
from payments import guest_checkout as checkout, checkout_contracts as contract
from payments.contracts import PaymentConflictError
from payments.models import PaymentCommand, PaymentOperation
from payments.tests.provider_fixtures import prepared


@override_settings(STOREFRONT_PROVIDER_CHECKOUT_ENABLED=True)
class GuestCheckoutConcurrencyTests(TransactionTestCase):
    def test_two_callers_share_one_persistent_claim(self):
        f=prepared(accept=False); operation=uuid4(); barrier=Barrier(2)
        def call():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return checkout.start(principal=f['owner'], order_id=UUID(f['order']['id']),
                                      operation_id=operation, expected_version='1')['receipt']
            finally: connections.close_all()
        with patch.object(contract,'port',return_value=f['port']),ThreadPoolExecutor(max_workers=2) as pool:
            a,b=list(pool.map(lambda _:call(),range(2)))
        self.assertEqual(a,b);self.assertEqual(PaymentCommand.objects.count(),1)
        self.assertEqual(PaymentOperation.objects.filter(action='guest_checkout').count(),1)
        self.assertEqual([r.method for r in f['transport'].requests],['POST'])

    def test_different_ids_cannot_start_successor(self):
        f=prepared(accept=False);barrier=Barrier(2)
        def call():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    checkout.start(principal=f['owner'],order_id=UUID(f['order']['id']),operation_id=uuid4(),expected_version='1')
                    return 'accepted'
                except PaymentConflictError:return 'conflict'
            finally:connections.close_all()
        with patch.object(contract,'port',return_value=f['port']),ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(lambda _:call(),range(2))),['accepted','conflict'])
        self.assertEqual(PaymentCommand.objects.count(),1)
        self.assertEqual([r.method for r in f['transport'].requests],['POST'])
