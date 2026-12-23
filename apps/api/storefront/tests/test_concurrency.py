from contextlib import nullcontext
from queue import Queue
from threading import Barrier, Event, Thread, current_thread
from unittest.mock import patch
from uuid import UUID, uuid4
from django.db import close_old_connections
from django.test import SimpleTestCase, TransactionTestCase
from catalog.contracts import MeasurementUnit
from inventory.models import StockPosition, StockReservation, StockMovement
from inventory.contracts import StockConflictError
from orders.models import Order, OrderOperation
from orders.contracts import OrderConflictError
from orders.tests.fixtures import operator as internal_operator, quote as internal_quote, create as internal_create
from pos.tests.fixtures import cashier
from pos import application as pos
from pos.contracts import CartLine, PosConflictError
from .fixtures import prepare_storefront, guest, quote, create


class StorefrontConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.preparer,_,_,self.variants,_=prepare_storefront(prefix='FIC-WEB-RACE',each=1)
        self.left,self.right=guest(),guest()

    def race(self, left, right, *,
             right_conflicts=(OrderConflictError, PosConflictError), first=None):
        """Scope conflicts per participant; optionally order the real shared gate."""
        self.assertIn(first, (None, 'left', 'right'))
        barrier = Barrier(2, timeout=10)
        results = Queue()
        held, contender = Event(), Event()
        from inventory import locking
        original = locking.lock_inventory

        def ordered_gate():
            name = current_thread().name
            if name == 'ci02-' + first:
                original()
                held.set()
                self.assertTrue(contender.wait(10), 'Contender never reached the shared gate')
            elif name in {'ci02-left', 'ci02-right'}:
                self.assertTrue(held.wait(10), 'Winner never acquired the shared gate')
                contender.set()
                original()
            else:
                original()

        def work(call, conflicts):
            close_old_connections()
            try:barrier.wait();results.put(('result',call()))
            except conflicts:results.put(('conflict',None))
            except BaseException as error:results.put(('error',type(error).__name__))
            finally:close_old_connections()
        threads = [
            Thread(name='ci02-left', target=work,
                   args=(left, (OrderConflictError, PosConflictError))),
            Thread(name='ci02-right', target=work, args=(right, right_conflicts)),
        ]
        context = patch.object(locking, 'lock_inventory', side_effect=ordered_gate) if first else nullcontext()
        with context:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=20)
            self.assertFalse(any(thread.is_alive() for thread in threads), 'Concurrent command did not finish')
        if first:
            self.assertTrue(held.is_set() and contender.is_set(), 'Both participants must reach the real gate')
        values=[results.get_nowait() for _ in threads]
        self.assertFalse(any(status=='error' for status,_ in values),values)
        return values

    def test_two_guests_last_unit_and_distinct_rejected_receipt(self):
        left,right=quote(self.left,self.variants[0]),quote(self.right,self.variants[0])
        results=self.race(lambda:create(self.left,left),lambda:create(self.right,right))
        self.assertCountEqual([value['outcome'] for _,value in results],['COMMITTED','REJECTED'])
        self.assertEqual(Order.objects.count(),1);self.assertEqual(StockReservation.objects.filter(state='ACTIVE').count(),1)
        self.assertEqual(StockPosition.objects.get(variant=self.variants[0]).on_hand,1)

    def test_guest_and_internal_order_share_original_gate(self):
        _,operator=internal_operator();left=quote(self.left,self.variants[0]);right=internal_quote(operator,self.variants[:1])
        self.race(lambda:create(self.left,left),lambda:internal_create(operator,right))
        self.assertEqual(Order.objects.count(),1);self.assertEqual(StockReservation.objects.filter(state='ACTIVE').count(),1)

    def test_guest_and_pos_last_unit_cannot_both_commit(self):
        self.last_unit_with_pos()

    def test_storefront_wins_last_unit_against_pos(self):
        self.last_unit_with_pos(first='left')

    def test_pos_wins_last_unit_against_storefront(self):
        self.last_unit_with_pos(first='right')

    def last_unit_with_pos(self, *, first=None):
        from audit.models import (InventoryMovementAuditEntry, OrderAuditEntry,
                                  PosAuditEntry, ReservationAuditEntry)
        from inventory.models import ReservationEvent
        from inventory.reservations import query_availability
        from orders.models import OrderEvent, OrderFunding
        from payments.models import PaymentCommand, PaymentIntent, SimulatorResource
        from pos.models import (CashLedgerEntry, FinancialOperation, Sale, SaleLine,
                                SaleSettlement, TenderAllocation)

        user, operator = cashier('fictional-web-race-cashier')
        variant = self.variants[0]
        web_quote = quote(self.left, variant)
        till_quote = pos.quote_sale(principal=operator, lines=(CartLine(variant.pk, '1', MeasurementUnit.EACH),))
        web_operation, pos_operation = uuid4(), uuid4()
        # Both quotes are valid before either caller attempts the real gate.
        self.assertEqual(web_quote['state'], 'QUOTED')
        self.assertEqual(till_quote['state'], 'QUOTED')
        values = self.race(
            lambda: create(self.left, web_quote, web_operation),
            lambda: pos.confirm_sale(principal=operator, operation_id=pos_operation,
                                     quote_id=UUID(till_quote['id'])),
            right_conflicts=(PosConflictError, StockConflictError), first=first,
        )
        # Queue order is not participant order: identify the immutable web receipt.
        receipts = [value for status, value in values
                    if status == 'result' and value.get('operation_id') == str(web_operation)]
        self.assertEqual(len(receipts), 1)
        web = receipts[0]
        self.assertIn(web['outcome'], {'COMMITTED', 'REJECTED'})
        web_wins = web['outcome'] == 'COMMITTED'
        if first is not None:
            self.assertEqual(web_wins, first == 'left')
        self.assertCountEqual([status for status, _ in values],
                              ['result', 'conflict'] if web_wins else ['result', 'result'])
        if not web_wins:
            self.assertEqual(web['result']['code'], 'conflict')
        self.assertEqual(OrderOperation.objects.get(pk=web_operation).outcome, web['outcome'])
        self.assertEqual(Order.objects.count(), int(web_wins))
        self.assertEqual(Sale.objects.count(), int(not web_wins))
        self.assertEqual(SaleLine.objects.count(), int(not web_wins))
        reservation = StockReservation.objects.get()
        self.assertEqual((reservation.source, reservation.state),
                         ('ORDERS-WEB', 'ACTIVE') if web_wins else ('POS-01', 'CONSUMED'))
        self.assertEqual(reservation.allocations.get().quantity, 1)
        self.assertEqual(StockReservation.objects.filter(state='ACTIVE').count(), int(web_wins))
        self.assertEqual(StockPosition.objects.get(variant=variant).on_hand, int(web_wins))
        available = query_availability(principal=self.preparer, variant_id=variant.pk)
        self.assertEqual((available.physical, available.reserved, available.available),
                         (int(web_wins), int(web_wins), 0))
        movements = StockMovement.objects.filter(position__variant=variant, kind='CONSUMPTION')
        self.assertEqual(movements.count(), int(not web_wins))
        if web_wins:
            order = Order.objects.get()
            self.assertEqual(str(order.pk), web['result']['id'])
            self.assertEqual(order.reservation_id, reservation.pk)
            event = OrderEvent.objects.get(operation_id=web_operation, action='orders.created')
            self.assertEqual(OrderAuditEntry.objects.get(event_id=event.pk).actor_id, order.actor_id)
            self.assertIsNone(reservation.allocations.get().stock_movement_id)
        else:
            sale = Sale.objects.get()
            self.assertEqual((sale.operation_id, sale.reservation_id, sale.actor_id),
                             (pos_operation, reservation.pk, str(user.pk)))
            self.assertEqual(PosAuditEntry.objects.get(sale_id=sale.pk, action='pos.committed').actor_id, str(user.pk))
            movement = movements.get()
            self.assertEqual((movement.quantity_before, movement.delta, movement.quantity_after), (1, -1, 0))
            self.assertEqual(reservation.allocations.get().stock_movement_id, movement.pk)
            self.assertEqual(InventoryMovementAuditEntry.objects.get(movement_id=movement.pk).actor_id, str(user.pk))
        self.assertEqual(OrderEvent.objects.filter(operation_id=web_operation, action='orders.created').count(), int(web_wins))
        self.assertEqual(PosAuditEntry.objects.filter(event_id=pos_operation).count(), int(not web_wins))
        events = ReservationEvent.objects.filter(reservation=reservation)
        audits = ReservationAuditEntry.objects.filter(reservation_id=reservation.pk)
        self.assertSetEqual(set(events.values_list('id', 'actor_id', 'action')),
                            set(audits.values_list('event_id', 'actor_id', 'action')))
        self.assertEqual(events.filter(action='reservation.consumed').count(), int(not web_wins))
        # Legacy confirmation is unsettled; neither a lost sale nor a web reservation pays.
        for model in (FinancialOperation, SaleSettlement, TenderAllocation, CashLedgerEntry,
                      PaymentIntent, PaymentCommand, SimulatorResource, OrderFunding):
            self.assertFalse(model.objects.exists(), model.__name__)

    def test_duplicate_uuid_replays_exactly_one_reservation(self):
        quoted=quote(self.left,self.variants[0]);operation=uuid4()
        values=self.race(lambda:create(self.left,quoted,operation),lambda:create(self.left,quoted,operation))
        self.assertEqual(values[0],values[1]);self.assertEqual(Order.objects.count(),1)
        self.assertEqual(OrderOperation.objects.filter(pk=operation).count(),1)

    def test_distinct_operations_cannot_consume_quote_twice(self):
        quoted=quote(self.left,self.variants[0])
        values=self.race(lambda:create(self.left,quoted),lambda:create(self.left,quoted))
        self.assertCountEqual([value['outcome'] for _,value in values],['COMMITTED','REJECTED'])
        self.assertEqual(Order.objects.count(),1)

    def test_global_reservation_quota_is_atomic_at_last_pilot_slot(self):
        from identity.guests import create_guest
        _,_,_,variants,_=prepare_storefront(prefix='FIC-WEB-QUOTA',each=100)
        owners=[self.left,self.right]+[guest() for _ in range(8)]
        for owner in owners[:9]:
            for _ in range(2):self.assertEqual(create(owner,quote(owner,variants[0]))['outcome'],'COMMITTED')
        self.assertEqual(create(owners[9],quote(owners[9],variants[0]))['outcome'],'COMMITTED')
        extra=create_guest(source='::1')[0]
        left=quote(owners[9],variants[0]);right=quote(extra,variants[0])
        values=self.race(lambda:create(owners[9],left),lambda:create(extra,right))
        self.assertCountEqual([value['outcome'] for _,value in values],['COMMITTED','REJECTED'])
        self.assertEqual(Order.objects.filter(channel='ISOLATED_STOREFRONT').count(),20)
        self.assertEqual(StockReservation.objects.filter(state='ACTIVE').count(),20)


    def ready_customer(self):
        from .fixtures import customer_staff,command
        from orders.customer import read_order
        staff=customer_staff('fictional-web-race-staff')
        created=create(self.left,quote(self.left,self.variants[0]))['result']
        order=read_order(principal=staff,order_id=UUID(created['id']))
        allocation=order['reservation']['allocations'][0];line=order['lines'][0]
        prepared=command(staff,'prepare',{'order_id':order['id'],'expected_version':order['version'],
            'line_id':line['id'],'allocation_id':allocation['id'],'quantity':'1','unit':'EACH','measurement':None})
        self.assertEqual(prepared['outcome'],'COMMITTED')
        ready=command(staff,'ready',{'order_id':order['id'],'expected_version':prepared['result']['version']})
        self.assertEqual(ready['outcome'],'COMMITTED');return staff,ready['result']

    def test_customer_cancel_versus_fulfill_has_only_one_terminal_effect(self):
        from .fixtures import command
        staff,order=self.ready_customer()
        from payments.storefront import pay
        from orders.customer import read_order
        pay(principal=self.left, operation_id=uuid4(), order_id=UUID(order['id']), expected_version=order['version'])
        order=read_order(principal=staff,order_id=UUID(order['id']))
        payload={'order_id':order['id'],'expected_version':order['version']}
        values=self.race(lambda:command(staff,'fulfill',payload),lambda:command(staff,'cancel',{**payload,'reason':'Fictional cancellation race'}))
        self.assertCountEqual([value['outcome'] for _,value in values],['COMMITTED','REJECTED'])
        actual=Order.objects.get(pk=order['id']);self.assertIn(actual.state,['FULFILLED','CANCELLED'])
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(),int(actual.state=='FULFILLED'))

    def test_customer_expiry_versus_fulfill_cannot_consume_expired_reservation(self):
        from .fixtures import command
        from unittest.mock import patch
        from django.utils import timezone
        from datetime import timedelta
        staff,order=self.ready_customer()
        from payments.storefront import pay
        from orders.customer import read_order
        pay(principal=self.left, operation_id=uuid4(), order_id=UUID(order['id']), expected_version=order['version'])
        order=read_order(principal=staff,order_id=UUID(order['id']))
        payload={'order_id':order['id'],'expected_version':order['version']}
        with patch('django.utils.timezone.now',return_value=timezone.now()+timedelta(seconds=901)):
            values=self.race(lambda:command(staff,'fulfill',payload),lambda:command(staff,'reconcile',payload))
        self.assertCountEqual([value['outcome'] for _,value in values],['COMMITTED','REJECTED'])
        self.assertEqual(Order.objects.get(pk=order['id']).state,'EXPIRED');self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_safety_invalidation_during_customer_confirmation_never_overcommits(self):
        from inventory.models import StockLot
        from inventory.lot_application import set_lot_status
        quoted=quote(self.left,self.variants[0]);lot=StockLot.objects.get(variant=self.variants[0])
        self.race(lambda:create(self.left,quoted),lambda:set_lot_status(principal=self.preparer,lot_id=lot.pk,
            status='BLOCKED',expected_version=lot.version,reason='Fictional checkout safety race'))
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        from .fixtures import customer_staff,command
        from orders.customer import read_order
        if Order.objects.exists():
            staff=customer_staff('fictional-web-safety-staff');order=read_order(principal=staff,order_id=Order.objects.get().pk)
            self.assertEqual(order['effective_state'],'INVALIDATED')
            result=command(staff,'reconcile',{'order_id':order['id'],'expected_version':order['version']})
            self.assertEqual(result['outcome'],'COMMITTED');self.assertEqual(result['result']['state'],'INVALIDATED')

    def test_ready_without_attempt_and_incomplete_payment_cannot_consume(self):
        from unittest.mock import patch
        from payments import simulator
        from payments.storefront import pay
        from orders.customer import read_order
        from .fixtures import command
        staff, order = self.ready_customer()
        def deliver(snapshot):
            return command(staff, 'fulfill', {'order_id': snapshot['id'], 'expected_version': snapshot['version']})
        self.assertEqual(deliver(order)['outcome'], 'REJECTED')
        args = dict(principal=self.left, order_id=UUID(order['id']), operation_id=uuid4(),
                    expected_version=order['version'])
        with patch.object(simulator, 'read', return_value=None):
            pay(**args)
        pending = read_order(principal=staff, order_id=args['order_id'])
        self.assertEqual(pending['web_payment'], 'PENDING')
        self.assertEqual(deliver(pending)['outcome'], 'REJECTED')
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        pay(**args, recover=True)
        covered = read_order(principal=staff, order_id=args['order_id'])
        self.assertEqual(deliver(covered)['outcome'], 'COMMITTED')
        self.assertEqual(deliver(covered)['outcome'], 'REJECTED')
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 1)

    def test_distinct_guest_requests_one_charge(self):
        from payments.storefront import pay
        from payments.models import PaymentCommand, SimulatorResource
        order = create(self.left, quote(self.left, self.variants[0]))['result']
        def charge():
            return pay(principal=self.left, order_id=UUID(order['id']), operation_id=uuid4(),
                       expected_version=order['version'])
        results = self.race(charge, charge)
        self.assertCountEqual([r['outcome'] for _, r in results], ['ACCEPTED', 'REJECTED'])
        self.assertEqual(PaymentCommand.objects.get().state, 'CAPTURED')
        self.assertEqual(SimulatorResource.objects.count(), 1)
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_web_and_settled_till_cannot_both_take_last_unit(self):
        from decimal import Decimal
        from audit.models import PosFinancialAuditEntry
        from pos import financial
        from pos.financial_contracts import Tender
        from pos.models import Sale, SaleSettlement, CashLedgerEntry, TenderAllocation, FinancialOperation
        user, operator = cashier('fictional-web-settlement')
        register = financial.save_register(principal=operator, operation_id=uuid4(), code='FIC-RACE',
            name='Fictional checkout', assigned_actor_id=str(user.pk), active=True)['register']
        session = financial.open_session(principal=operator, operation_id=uuid4(),
            register_id=UUID(register['id']), opening_ars='100.00')['session']
        online = quote(self.left, self.variants[0])
        till = pos.quote_sale(principal=operator, lines=(CartLine(self.variants[0].pk, '1', MeasurementUnit.EACH),))
        key = uuid4()
        def settle():
            return financial.settle_sale(principal=operator, operation_id=key,
                session_id=UUID(session['id']), quote_id=UUID(till['id']),
                tenders=(Tender('CASH', till['total_ars'], till['total_ars']),))
        self.race(lambda: create(self.left, online), settle,
                  right_conflicts=(PosConflictError, StockConflictError))
        active = StockReservation.objects.filter(state='ACTIVE').count()
        paid = 1 - active
        self.assertEqual(Order.objects.count(), active)
        self.assertEqual(StockPosition.objects.get(variant=self.variants[0]).on_hand, active)
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), paid)
        self.assertEqual(Sale.objects.count(), paid)
        self.assertEqual(SaleSettlement.objects.filter(operation_id=key).count(), paid)
        self.assertEqual(TenderAllocation.objects.count(), paid)
        self.assertEqual(PosFinancialAuditEntry.objects.filter(operation_id=key, action='sale.settled').count(), paid)
        amounts = CashLedgerEntry.objects.filter(kind='CASH_SALE').values_list('amount_ars', flat=True)
        self.assertEqual(list(amounts), [Decimal(till['total_ars'])] if paid else [])

    def settled_last_stock(self, *, mass, web_wins):
        """Both callers overlap at the existing gate, with each winner forced once.

        No sleeps and no alternate stock writer: the loser really attempts the
        original command while the winning transaction holds the real gate.
        """
        from decimal import Decimal
        from threading import Event, current_thread
        from unittest.mock import patch
        from django.utils import timezone
        from catalog.calculations import MassMeasurement
        from inventory import locking
        from audit.models import PosFinancialAuditEntry
        from pos import financial
        from pos.financial_contracts import Tender
        from pos.models import Sale, SaleSettlement, CashLedgerEntry, TenderAllocation, FinancialOperation
        variant = self.variants[int(mass)]
        quantity, unit = ('1000', MeasurementUnit.G) if mass else ('1', MeasurementUnit.EACH)
        initial = 1_000_000 if mass else 1
        user, operator = cashier('fictional-scheduled-settlement')
        register = financial.save_register(principal=operator, operation_id=uuid4(), code='FIC-SCHEDULED',
            name='Fictional scheduled checkout', assigned_actor_id=str(user.pk), active=True)['register']
        session = financial.open_session(principal=operator, operation_id=uuid4(),
            register_id=UUID(register['id']), opening_ars='100.00')['session']
        web_quote = quote(self.left, variant, quantity, unit.value)
        measurement = MassMeasurement(Decimal(quantity), unit, 'manual',
            timezone.now(), Decimal('0.001')) if mass else None
        till_quote = pos.quote_sale(principal=operator, lines=(CartLine(variant.pk, quantity, unit, measurement),))
        operation = uuid4()
        held, contender = Event(), Event()
        winner = 'scheduled-web' if web_wins else 'scheduled-pos'
        original = locking.lock_inventory
        def ordered_gate():
            name = current_thread().name
            if name == winner:
                original(); held.set()
                if not contender.wait(10): raise AssertionError('Contender never attempted the shared gate')
            elif name.startswith('scheduled-'):
                if not held.wait(10): raise AssertionError('Winner did not acquire gate')
                contender.set(); original()
            else: original()
        values = Queue()
        def work(name, call):
            close_old_connections()
            try: values.put((name, 'result', call()))
            except (OrderConflictError, PosConflictError, StockConflictError): values.put((name, 'conflict', None))
            except BaseException as error: values.put((name, 'error', type(error).__name__))
            finally: close_old_connections()
        functions = {
            'scheduled-web': lambda: create(self.left, web_quote),
            'scheduled-pos': lambda: financial.settle_sale(principal=operator, operation_id=operation,
                session_id=UUID(session['id']), quote_id=UUID(till_quote['id']),
                tenders=(Tender('CASH', till_quote['total_ars'], till_quote['total_ars']),)),
        }
        threads = [Thread(name=name, target=work, args=(name, call)) for name, call in functions.items()]
        with patch.object(locking, 'lock_inventory', side_effect=ordered_gate):
            for thread in threads: thread.start()
            for thread in threads:
                thread.join(20); self.assertFalse(thread.is_alive())
        results = {name: (status, value) for name, status, value in (values.get_nowait() for _ in threads)}
        self.assertFalse(any(status == 'error' for status, _ in results.values()), results)
        if web_wins:
            self.assertEqual(results['scheduled-web'][1]['outcome'], 'COMMITTED')
            self.assertEqual(results['scheduled-pos'][0], 'conflict')
        else:
            self.assertEqual(results['scheduled-pos'][0], 'result')
            self.assertEqual(results['scheduled-web'][1]['outcome'], 'REJECTED')
        self.assertEqual(Order.objects.count(), int(web_wins))
        self.assertEqual(StockReservation.objects.filter(state='ACTIVE').count(), int(web_wins))
        self.assertEqual(StockPosition.objects.get(variant=variant).on_hand, initial if web_wins else 0)
        self.assertEqual(StockMovement.objects.filter(position__variant=variant, kind='CONSUMPTION').count(), int(not web_wins))
        self.assertEqual(Sale.objects.count(), int(not web_wins))
        self.assertEqual(SaleSettlement.objects.filter(operation_id=operation).count(), int(not web_wins))
        self.assertEqual(FinancialOperation.objects.filter(operation_id=operation).count(), int(not web_wins))
        self.assertEqual(TenderAllocation.objects.count(), int(not web_wins))
        self.assertEqual(PosFinancialAuditEntry.objects.filter(operation_id=operation, action='sale.settled').count(), int(not web_wins))
        self.assertEqual(list(CashLedgerEntry.objects.filter(kind='CASH_SALE').values_list('amount_ars', flat=True)),
            [] if web_wins else [Decimal(till_quote['total_ars'])])

    def test_each_web_wins_real_settlement_race(self): self.settled_last_stock(mass=False, web_wins=True)
    def test_each_settlement_wins_real_web_race(self): self.settled_last_stock(mass=False, web_wins=False)
    def test_mass_web_wins_real_settlement_race(self): self.settled_last_stock(mass=True, web_wins=True)
    def test_mass_settlement_wins_real_web_race(self): self.settled_last_stock(mass=True, web_wins=False)

    def test_same_payment_uuid_concurrently_replays_without_another_effect(self):
        from payments.storefront import pay
        from payments.models import PaymentCommand, SimulatorResource
        order = create(self.left, quote(self.left, self.variants[0]))['result']
        args = dict(principal=self.left, order_id=UUID(order['id']), operation_id=uuid4(), expected_version=order['version'])
        results = self.race(lambda: pay(**args), lambda: pay(**args))
        self.assertEqual([status for status, _ in results], ['result', 'result'])
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(PaymentCommand.objects.get().state, 'CAPTURED')
        self.assertEqual(SimulatorResource.objects.count(), 1)

    def test_fulfillment_audit_failure_rolls_back_consumption_then_explicit_command_succeeds_once(self):
        from unittest.mock import patch
        from orders import application, customer
        from payments.storefront import pay
        from orders.models import OrderFunding
        from .fixtures import command
        staff, order = self.ready_customer()
        key = UUID(order['id'])
        pay(principal=self.left, order_id=key, operation_id=uuid4(), expected_version=order['version'])
        order = customer.read_order(principal=staff, order_id=key)
        original = application.audit_application.record_order_event
        def fail(**kwargs):
            if kwargs['action'] == 'orders.fulfilled': raise RuntimeError('Fictional fulfillment audit failure')
            return original(**kwargs)
        args = {'order_id': order['id'], 'expected_version': order['version']}
        with patch.object(application.audit_application, 'record_order_event', side_effect=fail):
            with self.assertRaises(RuntimeError): command(staff, 'fulfill', args)
        self.assertEqual(Order.objects.get(pk=key).state, 'READY')
        self.assertEqual(StockReservation.objects.get(pk=order['reservation']['id']).state, 'ACTIVE')
        self.assertEqual(OrderFunding.objects.get(order_id=key).state, 'COVERED')
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        operation = uuid4()
        receipt = command(staff, 'fulfill', args, operation)
        self.assertEqual(receipt['outcome'], 'COMMITTED')
        self.assertEqual(command(staff, 'fulfill', args, operation), receipt)
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 1)

    def test_corrupt_partial_and_excess_coverage_cannot_bypass_real_fulfillment(self):
        from decimal import Decimal
        from orders import customer
        from orders.models import OrderFunding
        from payments.storefront import pay
        from .fixtures import command
        staff, order = self.ready_customer()
        key = UUID(order['id'])
        pay(principal=self.left, order_id=key, operation_id=uuid4(), expected_version=order['version'])
        order = customer.read_order(principal=staff, order_id=key)
        self.assertEqual(order['total_ars'], '100.00')
        # Corrupt only the mutable derived test projection. Immutable capture,
        # intent and Audit stay unchanged. Delivery must still fail closed.
        for amount in ('99.99', '100.01'):
            with self.subTest(amount=amount):
                OrderFunding.objects.filter(order_id=key).update(secured_ars=Decimal(amount))
                result = command(staff, 'fulfill', {'order_id': order['id'], 'expected_version': order['version']})
                self.assertEqual(result['outcome'], 'REJECTED')
                self.assertEqual(Order.objects.get(pk=key).state, 'READY')
                self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        OrderFunding.objects.filter(order_id=key).update(secured_ars=Decimal('100.00'))
        self.assertEqual(command(staff, 'fulfill', {'order_id': order['id'], 'expected_version': order['version']})['outcome'], 'COMMITTED')
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 1)


class RaceClassificationTests(SimpleTestCase):
    """Pure helper checks: synthetic worker errors are not commercial outcomes."""

    def test_inventory_conflict_is_not_globally_allowed_for_web(self):
        def unexpected():
            raise StockConflictError('Fictional unexpected web conflict')
        with self.assertRaisesRegex(AssertionError, 'StockConflictError'):
            StorefrontConcurrencyTests.race(self, unexpected, lambda: None,
                right_conflicts=(PosConflictError, StockConflictError))

    def test_pos_conflict_allowlist_does_not_hide_unexpected_errors(self):
        for error in (RuntimeError, ValueError, AssertionError):
            with self.subTest(error=error.__name__):
                def unexpected():
                    raise error('Fictional unexpected worker failure')
                with self.assertRaisesRegex(AssertionError, error.__name__):
                    StorefrontConcurrencyTests.race(self, lambda: None, unexpected,
                        right_conflicts=(PosConflictError, StockConflictError))
