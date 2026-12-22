from queue import Queue
from threading import Barrier, Thread
from uuid import UUID, uuid4
from django.db import close_old_connections
from django.test import TransactionTestCase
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

    def race(self,left,right):
        barrier=Barrier(2,timeout=10);results=Queue()
        def work(call):
            close_old_connections()
            try:barrier.wait();results.put(('result',call()))
            except (OrderConflictError,PosConflictError):results.put(('conflict',None))
            except BaseException as error:results.put(('error',type(error).__name__))
            finally:close_old_connections()
        threads=[Thread(target=work,args=(f,)) for f in (left,right)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=20);self.assertFalse(thread.is_alive())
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
        _,operator=cashier('fictional-web-race-cashier')
        left=quote(self.left,self.variants[0]);right=pos.quote_sale(principal=operator,lines=(CartLine(self.variants[0].pk,'1',MeasurementUnit.EACH),))
        self.race(lambda:create(self.left,left),lambda:pos.confirm_sale(principal=operator,operation_id=uuid4(),quote_id=UUID(right['id'])))
        active=StockReservation.objects.filter(state='ACTIVE').count()
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(),1-active)
        self.assertEqual(StockPosition.objects.get(variant=self.variants[0]).on_hand,active)
        self.assertEqual(Order.objects.count(),active)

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
        self.race(lambda: create(self.left, online), settle)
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
