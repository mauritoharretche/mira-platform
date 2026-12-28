from copy import deepcopy
from datetime import timedelta
from threading import Barrier, Event, Thread, current_thread
from uuid import UUID, uuid4
from unittest.mock import patch

from django.db import connection, close_old_connections, transaction, IntegrityError
from django.test import TransactionTestCase
from django.utils import timezone
from audit.models import ReservationAuditEntry
from inventory import paid, reservations
from inventory.locking import lock_inventory
from inventory.models import PaidReservationCommitment, StockReservation, StockMovement
from inventory.contracts import StockConflictError
from orders.models import Order
from payments import provider_service
from payments.contracts import PaymentConflictError, canonical
from payments.models import ProviderAttempt, ProviderObservation, PaymentCommand
from payments.providers.contracts import LookupOutcome, LookupResult
from payments.providers.mercadopago import normalize, MercadoPagoOrders
from .provider_fixtures import prepared, captured_resource


class ProviderConcurrencyTests(TransactionTestCase):
    def test_competing_preparations_cannot_create_two_attempts(self):
        f=prepared(accept=False);barrier=Barrier(2,timeout=10);results=[]
        def work():
            close_old_connections()
            try:
                barrier.wait()
                provider_service.prepare(principal=f['manager'],operation_id=uuid4(),order_id=UUID(f['order']['id']),terms=f['terms'])
                results.append('accepted')
            except PaymentConflictError:results.append('conflict')
            finally:close_old_connections()
        threads=[Thread(target=work) for _ in range(2)]
        for t in threads:t.start()
        for t in threads:t.join(20);self.assertFalse(t.is_alive())
        self.assertCountEqual(results,['accepted','conflict']);self.assertEqual(ProviderAttempt.objects.count(),1)

    def test_only_one_concurrent_dispatch_sends_a_post(self):
        f=prepared();barrier=Barrier(2,timeout=10);results=[]
        def work():
            close_old_connections()
            try:
                barrier.wait();provider_service.dispatch(principal=f['manager'],command_id=f['command'],port=f['port']);results.append('sent')
            except PaymentConflictError:results.append('conflict')
            finally:close_old_connections()
        threads=[Thread(target=work) for _ in range(2)]
        for t in threads:t.start()
        for t in threads:t.join(20);self.assertFalse(t.is_alive())
        self.assertCountEqual(results,['sent','conflict']);self.assertEqual(sum(r.method=='POST' for r in f['transport'].requests),1)

    def test_late_old_query_does_not_overwrite_new_generation(self):
        f=prepared();provider_service.dispatch(principal=f['manager'],command_id=f['command'],port=f['port'])
        context=provider_service._context(ProviderAttempt.objects.select_related('command','binding').get(pk=f['command']))
        old=deepcopy(next(iter(f['transport'].resources.values())));new=captured_resource(f['transport'])
        held,release=Event(),Event();results=[]
        def query(port, ctx, resource_id=None):
            if current_thread().name=='old-query':
                held.set()
                if not release.wait(10):raise AssertionError('New generation did not complete')
                return LookupResult(LookupOutcome.OBSERVED,normalize(old,context))
            return LookupResult(LookupOutcome.OBSERVED,normalize(new,context))
        def old_worker():
            close_old_connections()
            try:provider_service.lookup(principal=f['manager'],command_id=f['command'],port=f['port']);results.append('old-finished')
            finally:close_old_connections()
        with patch.object(MercadoPagoOrders,'lookup',query):
            thread=Thread(name='old-query',target=old_worker);thread.start();self.assertTrue(held.wait(10))
            try:provider_service.lookup(principal=f['manager'],command_id=f['command'],port=f['port'])
            finally:release.set()
            thread.join(15);self.assertFalse(thread.is_alive())
        self.assertEqual(results,['old-finished']);self.assertEqual(ProviderAttempt.objects.get(pk=f['command']).knowledge,'CAPTURE_OBSERVED')
        self.assertTrue(ProviderObservation.objects.filter(applied_to_knowledge=False).exists())


class PaidAllocationContractTests(TransactionTestCase):
    def setUp(self):
        self.f=prepared(each=1);self.binding=ProviderAttempt.objects.select_related('binding__intent').get(pk=self.f['command']).binding
        self.scope=provider_service._integration(self.binding);self.order=Order.objects.get(pk=self.f['order']['id'])
        self.reservation=StockReservation.objects.get(pk=self.order.reservation_id)

    def commit(self,evidence=None):
        with transaction.atomic():
            lock_inventory()
            return paid.commit_paid_allocation(principal=self.scope,reservation_id=self.reservation.pk,evidence_id=evidence or uuid4())

    def test_original_paid_allocation_survives_initial_expiration_without_stock_movement(self):
        original=list(self.reservation.allocations.values_list('id','balance_id','quantity'))
        deadline=self.reservation.expires_at;self.commit();future=deadline+timedelta(seconds=1)
        with patch('django.utils.timezone.now',return_value=future):
            availability=reservations.query_availability(principal=self.f['preparer'],variant_id=self.f['variants'][0].pk)
            self.assertEqual((availability.physical,availability.reserved,availability.available),(1,1,0))
            self.assertEqual(reservations.expire_reservations(principal=self.f['preparer']),0)
        self.reservation.refresh_from_db();self.assertEqual(self.reservation.state,'ACTIVE');self.assertEqual(self.reservation.expires_at,deadline)
        self.assertEqual(list(self.reservation.allocations.values_list('id','balance_id','quantity')),original)
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        event=self.reservation.events.get(action='reservation.paid_committed')
        self.assertEqual(ReservationAuditEntry.objects.get(event_id=event.pk).actor_id,'integration:mercadopago:'+str(self.binding.pk))

    def test_commit_is_idempotent_and_paid_identity_cannot_be_rewritten(self):
        evidence=uuid4();self.commit(evidence);self.commit(evidence)
        self.assertEqual(PaidReservationCommitment.objects.count(),1)
        self.assertEqual(self.reservation.events.filter(action='reservation.paid_committed').count(),1)
        for change in [lambda:PaidReservationCommitment.objects.update(binding_id=uuid4()),
                       lambda:StockReservation.objects.filter(pk=self.reservation.pk).update(expires_at=timezone.now()+timedelta(days=1)),
                       lambda:self.reservation.allocations.update(quantity=2)]:
            with self.assertRaises(IntegrityError),transaction.atomic():change()

    def test_expiration_winner_cannot_be_resurrected_by_payment_claim(self):
        with patch('django.utils.timezone.now',return_value=self.reservation.expires_at+timedelta(seconds=1)):
            with self.assertRaises(StockConflictError):self.commit()
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_paid_commitment_winner_blocks_new_last_unit_buyer(self):
        self.commit()
        future=self.reservation.expires_at+timedelta(seconds=1)
        from storefront.tests.fixtures import guest,quote,create
        buyer=guest()
        with patch('django.utils.timezone.now',return_value=future):
            quoted=quote(buyer,self.f['variants'][0])
            self.assertNotEqual(quoted.get('state'),'QUOTED')

    def test_cancelled_or_released_allocations_cannot_become_paid(self):
        with transaction.atomic():
            lock_inventory();self.reservation.state='RELEASED';self.reservation.save(update_fields=['state'])
        from inventory.contracts import StockConflictError
        with self.assertRaises(StockConflictError):self.commit()

    def _paid_expiry_race(self, paid_first):
        held,contender=Event(),Event();results=[];errors=[];future=self.reservation.expires_at+timedelta(seconds=1);real_now=timezone.now
        def commit():
            try:self.commit();results.append('paid')
            except StockConflictError:results.append('paid-rejected')
        def expire():results.append(('expired',reservations.expire_reservations(principal=self.f['preparer'])))
        def first():
            close_old_connections()
            try:
                with transaction.atomic():
                    lock_inventory();(commit if paid_first else expire)();held.set()
                    if not contender.wait(10):raise AssertionError('Contender did not reach shared gate')
            except BaseException as error:errors.append(type(error).__name__)
            finally:close_old_connections()
        def second():
            close_old_connections()
            try:
                if not held.wait(10):raise AssertionError('First command did not reach shared gate')
                contender.set();(expire if paid_first else commit)()
            except BaseException as error:errors.append(type(error).__name__)
            finally:close_old_connections()
        def now():return real_now() if paid_first and current_thread().name=='paid-first' else future
        with patch('django.utils.timezone.now',side_effect=now):
            threads=[Thread(name='paid-first' if paid_first else 'expiry-first',target=first),Thread(name='contender',target=second)]
            for t in threads:t.start()
            for t in threads:t.join(20);self.assertFalse(t.is_alive())
        self.assertEqual(errors,[])
        self.assertCountEqual(results,['paid',('expired',0)] if paid_first else [('expired',1),'paid-rejected'])
        self.assertEqual(PaidReservationCommitment.objects.count(),int(paid_first))
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_paid_commitment_wins_race_with_expiration(self):self._paid_expiry_race(True)

    def test_expiration_wins_race_with_paid_commitment(self):self._paid_expiry_race(False)

    def test_late_capture_observation_cannot_take_last_unit_from_another_buyer(self):
        from storefront.tests.fixtures import guest,quote,create
        provider_service.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        buyer=guest();future=self.reservation.expires_at+timedelta(seconds=1)
        with patch('django.utils.timezone.now',return_value=future):
            quoted=quote(buyer,self.f['variants'][0]);other=create(buyer,quoted)
            self.assertEqual(other['outcome'],'COMMITTED')
            provider_service.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
            with self.assertRaises(StockConflictError):self.commit()
            value=reservations.query_availability(principal=self.f['preparer'],variant_id=self.f['variants'][0].pk)
            self.assertEqual((value.reserved,value.available),(1,0))
        self.assertFalse(PaidReservationCommitment.objects.exists())


class DispatchEligibilityReviewTests(TransactionTestCase):
    def setUp(self):
        self.f=prepared();self.order=Order.objects.get(pk=self.f['order']['id'])
    def dispatch(self):return provider_service.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
    def identity(self):
        a=ProviderAttempt.objects.get(pk=self.f['command'])
        return (a.pk,a.binding_id,a.idempotency_key,a.external_reference,a.request_body,a.request_sha256,a.deadline)
    def cancel(self):
        from orders import customer
        from orders.contracts import OrderAction
        row=Order.objects.get(pk=self.order.pk)
        result=customer.execute(principal=self.f['preparer'],action=OrderAction.CANCEL,operation_id=uuid4(),
            payload={'order_id':str(row.pk),'expected_version':str(row.version),'reason':'Fictional review cancellation'})
        self.assertEqual(result['outcome'],'COMMITTED')
        row.refresh_from_db();self.assertEqual(row.state,'CANCELLED')
        reservation=StockReservation.objects.get(pk=row.reservation_id)
        self.assertEqual(reservation.state,'RELEASED');self.assertGreater(reservation.expires_at,timezone.now())

    def test_cancel_before_claim_blocks_post_and_preserves_receipt(self):
        before=self.identity();self.cancel()
        with self.assertRaises(PaymentConflictError):self.dispatch()
        self.assertEqual(self.identity(),before);self.assertFalse(self.f['transport'].requests)
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'QUEUED')
        replay=provider_service.prepare(principal=self.f['manager'],operation_id=self.f['operation'],order_id=self.order.pk,terms=self.f['terms'])
        self.assertEqual(replay,self.f['receipt'])

    def test_released_original_reservation_blocks_post_without_replacement(self):
        before=self.identity();reservations.release_reservation(principal=self.f['preparer'],operation_id=uuid4(),reservation_id=self.order.reservation_id)
        with self.assertRaises(PaymentConflictError):self.dispatch()
        self.assertEqual(self.identity(),before);self.assertFalse(self.f['transport'].requests)
        self.assertEqual(StockReservation.objects.count(),1)
        self.assertEqual(StockReservation.objects.get(pk=self.order.reservation_id).state,'RELEASED')

    def test_invalidated_original_allocations_block_post(self):
        from inventory import lot_application
        before=self.identity();allocation=StockReservation.objects.get(pk=self.order.reservation_id).allocations.select_related('balance__lot').first();lot=allocation.balance.lot
        lot_application.set_lot_status(principal=self.f['preparer'],lot_id=lot.pk,status='BLOCKED',expected_version=lot.version,reason='Fictional review safety block')
        with self.assertRaises(PaymentConflictError):self.dispatch()
        self.assertEqual(self.identity(),before);self.assertFalse(self.f['transport'].requests)
        self.assertTrue(StockReservation.objects.get(pk=self.order.reservation_id).events.filter(action='reservation.invalidated').exists())

    def test_cancel_after_claim_before_io_keeps_uncertain_command_identity(self):
        before=self.identity();latest=provider_service._latest_send
        def cancellation(attempt):
            latest(attempt)
            if not connection.in_atomic_block:self.cancel()
        with patch.object(provider_service,'_latest_send',side_effect=cancellation):
            with self.assertRaises(PaymentConflictError):self.dispatch()
        command=PaymentCommand.objects.get(pk=self.f['command'])
        self.assertEqual(command.state,'DISPATCHING');self.assertIsNotNone(command.claimed_at)
        self.assertEqual(self.identity(),before);self.assertFalse(self.f['transport'].requests)
        with self.assertRaises(PaymentConflictError):self.dispatch()
        provider_service.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.assertEqual(self.identity(),before)
        self.assertEqual([request.method for request in self.f['transport'].requests],['GET'])
        self.assertEqual(PaymentCommand.objects.get(pk=command.pk).state,'UNKNOWN')

    def _race(self,claim_first):
        held,contender,cancel_done=Event(),Event(),Event();results=[];errors=[]
        real_event=provider_service._event;real_latest=provider_service._latest_send
        def record_event(*args,**kwargs):
            value=real_event(*args,**kwargs)
            if args[2]=='dispatch.claimed' and claim_first:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory' AND granted")
                    self.assertGreater(cursor.fetchone()[0],0)
                held.set()
                if not contender.wait(10):raise AssertionError('Cancellation contender missing')
            return value
        def latest(attempt):
            real_latest(attempt)
            if claim_first and not connection.in_atomic_block:
                if not cancel_done.wait(10):raise AssertionError('Cancellation did not commit before final inspection')
        def cancel_worker():
            close_old_connections()
            try:
                if claim_first:
                    if not held.wait(10):raise AssertionError('Dispatch did not claim')
                    contender.set();self.cancel()
                else:
                    with transaction.atomic():
                        lock_inventory();self.cancel();held.set()
                        if not contender.wait(10):raise AssertionError('Dispatch contender missing')
                results.append('cancelled')
            except BaseException as error:errors.append(type(error).__name__)
            finally:cancel_done.set();close_old_connections()
        def dispatch_worker():
            close_old_connections()
            try:
                if not claim_first:
                    if not held.wait(10):raise AssertionError('Cancellation did not hold Inventory gate')
                    contender.set()
                try:self.dispatch();results.append('unexpected-send')
                except PaymentConflictError:results.append('dispatch-blocked')
            except BaseException as error:errors.append(type(error).__name__)
            finally:close_old_connections()
        with patch.object(provider_service,'_event',side_effect=record_event),patch.object(provider_service,'_latest_send',side_effect=latest):
            threads=[Thread(target=cancel_worker),Thread(target=dispatch_worker)]
            for t in threads:t.start()
            for t in threads:t.join(20);self.assertFalse(t.is_alive())
        self.assertEqual(errors,[]);self.assertCountEqual(results,['cancelled','dispatch-blocked'])
        self.assertFalse(self.f['transport'].requests)
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'DISPATCHING' if claim_first else 'QUEUED')

    def test_cancellation_wins_shared_gate_before_dispatch_claim(self):self._race(False)
    def test_claim_wins_then_committed_cancel_blocks_final_send(self):self._race(True)

    def test_active_dispatch_releases_inventory_and_transaction_before_io(self):
        original=MercadoPagoOrders.create
        def inspect(port,context,body):
            self.assertFalse(connection.in_atomic_block)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory' AND granted")
                self.assertEqual(cursor.fetchone()[0],0)
            return original(port,context,body)
        with patch.object(MercadoPagoOrders,'create',inspect):self.dispatch()
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def test_residual_cancel_after_final_local_check_is_not_remote_atomicity(self):
        from orders.models import OrderFunding
        original=MercadoPagoOrders.create;before=self.identity()
        def after_final_check(port,context,body):
            self.assertFalse(connection.in_atomic_block);self.cancel()
            return original(port,context,body)
        with patch.object(MercadoPagoOrders,'create',after_final_check):self.dispatch()
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        provider_service.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.assertEqual(self.identity(),before)
        self.assertEqual(Order.objects.get(pk=self.order.pk).state,'CANCELLED')
        self.assertEqual(StockReservation.objects.get(pk=self.order.reservation_id).state,'RELEASED')
        funding=OrderFunding.objects.get(order=self.order)
        self.assertEqual((funding.state,str(funding.secured_ars)),('PENDING','0.00'))
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        with self.assertRaises(PaymentConflictError):self.dispatch()
