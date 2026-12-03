from datetime import timedelta
from queue import Queue
from threading import Barrier, Thread
from unittest.mock import patch
from uuid import uuid4, UUID

from django.db import close_old_connections
from django.test import TransactionTestCase
from django.utils import timezone

from inventory.contracts import StockConflictError
from inventory.models import StockMovement, StockPosition, StockReservation, StockLot
from inventory.lot_application import set_lot_status
from orders.contracts import OrderConflictError
from orders.models import Order, OrderOperation
from pos import application as pos
from pos.contracts import CartLine, PosConflictError
from catalog.contracts import MeasurementUnit
from pos.tests.fixtures import prepare_catalog_stock, cashier
from .fixtures import operator, quote, create, command, transition, prepare


class OrderConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.preparer, _, _, self.variants = prepare_catalog_stock(prefix='FIC-ORDER-RACE', each=1)
        _, self.actor = operator()

    def race(self, left, right):
        barrier = Barrier(2, timeout=10); results = Queue()
        def work(call):
            close_old_connections()
            try:
                barrier.wait(); results.put(('ok', call()))
            except (OrderConflictError, StockConflictError, PosConflictError):
                results.put(('conflict', None))
            except BaseException as error:
                results.put(('error', type(error).__name__))
            finally:
                close_old_connections()
        threads = [Thread(target=work, args=(call,)) for call in (left, right)]
        for t in threads: t.start()
        for t in threads:
            t.join(timeout=20); self.assertFalse(t.is_alive(), 'Order command did not complete')
        rows = [results.get_nowait() for _ in threads]
        self.assertFalse(any(row[0] == 'error' for row in rows), rows)
        return rows

    def test_two_orders_compete_for_last_unit(self):
        q1 = quote(self.actor, self.variants[:1]); q2 = quote(self.actor, self.variants[:1])
        rows = self.race(lambda: create(self.actor, q1), lambda: create(self.actor, q2))
        self.assertCountEqual([row[0] for row in rows], ['ok', 'conflict'])
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(StockReservation.objects.filter(state='ACTIVE').count(), 1)
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[0].pk).on_hand, 1)

    def test_pos_and_orders_share_last_unit_gate(self):
        _, principal = cashier('fictional-order-race-pos')
        q1 = quote(self.actor, self.variants[:1])
        q2 = pos.quote_sale(principal=principal, lines=(CartLine(self.variants[0].pk, '1', MeasurementUnit.EACH),))
        rows = self.race(lambda: create(self.actor, q1), lambda: pos.confirm_sale(principal=principal, operation_id=uuid4(), quote_id=UUID(q2['id'])))
        self.assertCountEqual([row[0] for row in rows], ['ok', 'conflict'])
        stock = StockPosition.objects.get(variant_id=self.variants[0].pk)
        active = StockReservation.objects.filter(state='ACTIVE').count()
        self.assertEqual(stock.on_hand, active)
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 1 - active)

    def test_duplicate_order_operation_and_quote_consumption(self):
        q = quote(self.actor, self.variants[:1]); op = uuid4()
        rows = self.race(lambda: create(self.actor, q, operation_id=op), lambda: create(self.actor, q, operation_id=op))
        self.assertEqual([r[0] for r in rows], ['ok', 'ok'])
        self.assertEqual(rows[0][1], rows[1][1]); self.assertEqual(Order.objects.count(), 1)

    def test_distinct_operations_cannot_consume_one_quote_twice(self):
        q = quote(self.actor, self.variants[:1])
        rows = self.race(lambda: create(self.actor, q), lambda: create(self.actor, q))
        self.assertCountEqual([r[0] for r in rows], ['ok', 'conflict'])

    def ready(self):
        return transition(self.actor, prepare(self.actor, create(self.actor, quote(self.actor, self.variants[:1]))), 'ready')

    def test_cancel_versus_fulfill(self):
        order = self.ready()
        rows = self.race(lambda: transition(self.actor, order, 'fulfill'), lambda: transition(self.actor, order, 'cancel', reason='Fictional cancel race'))
        self.assertCountEqual([r[0] for r in rows], ['ok', 'conflict'])
        actual = Order.objects.get(pk=order['id'])
        self.assertIn(actual.state, ['FULFILLED', 'CANCELLED'])
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), int(actual.state == 'FULFILLED'))

    def test_expiry_versus_fulfill(self):
        order = self.ready()
        with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(seconds=901)):
            rows = self.race(lambda: transition(self.actor, order, 'fulfill'), lambda: transition(self.actor, order, 'reconcile'))
        self.assertCountEqual([r[0] for r in rows], ['ok', 'conflict'])
        self.assertEqual(Order.objects.get(pk=order['id']).state, 'EXPIRED')
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_inventory_safety_change_versus_fulfill(self):
        order = self.ready(); lot = StockLot.objects.get(variant_id=self.variants[0].pk)
        self.race(lambda: transition(self.actor, order, 'fulfill'), lambda: set_lot_status(principal=self.preparer,
            lot_id=lot.pk, status='BLOCKED', expected_version=lot.version, reason='Fictional safety race'))
        actual = Order.objects.get(pk=order['id'])
        if actual.state != 'FULFILLED':
            self.assertEqual(transition(self.actor, order, 'reconcile')['state'], 'INVALIDATED')
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), int(actual.state == 'FULFILLED'))

    def test_inventory_bridge_requires_outer_owner_transaction(self):
        from django.db.transaction import TransactionManagementError
        from inventory.orders import reserve_order
        from inventory.contracts import ReservationLine
        with self.assertRaises(TransactionManagementError):
            reserve_order(principal=self.actor, operation_id=uuid4(), order_id=uuid4(), expires_at=timezone.now() + timedelta(minutes=1), lines=(ReservationLine(self.variants[0].pk, 1),))
        self.assertFalse(StockReservation.objects.exists())
