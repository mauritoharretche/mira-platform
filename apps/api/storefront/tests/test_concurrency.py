from queue import Queue
from threading import Barrier, Thread
from uuid import UUID, uuid4
from django.db import close_old_connections
from django.test import TransactionTestCase
from catalog.contracts import MeasurementUnit
from inventory.models import StockPosition, StockReservation, StockMovement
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
        staff,order=self.ready_customer();payload={'order_id':order['id'],'expected_version':order['version']}
        values=self.race(lambda:command(staff,'fulfill',payload),lambda:command(staff,'cancel',{**payload,'reason':'Fictional cancellation race'}))
        self.assertCountEqual([value['outcome'] for _,value in values],['COMMITTED','REJECTED'])
        actual=Order.objects.get(pk=order['id']);self.assertIn(actual.state,['FULFILLED','CANCELLED'])
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(),int(actual.state=='FULFILLED'))

    def test_customer_expiry_versus_fulfill_cannot_consume_expired_reservation(self):
        from .fixtures import command
        from unittest.mock import patch
        from django.utils import timezone
        from datetime import timedelta
        staff,order=self.ready_customer();payload={'order_id':order['id'],'expected_version':order['version']}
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
