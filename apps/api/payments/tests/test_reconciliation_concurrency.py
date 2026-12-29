from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from threading import Barrier
from threading import Event
import time
from uuid import uuid4
from unittest.mock import patch
from django.db import connections
from django.test import TransactionTestCase
from django.utils import timezone
from audit.models import PaymentAuditEntry,ProviderIntakeAuditEntry
from orders.models import OrderFunding
from payments import provider_service as provider
from payments import provider_reconciliation as worker
from payments.models import ProviderReceipt,ProviderJob,ProviderFetch,ProviderApplication,PaymentCommand
from payments.provider_intake import receive
from payments.tests.provider_fixtures import prepared,captured_resource
from payments.tests.test_provider_reconciliation import notice
from payments.webhook_auth import WebhookContext


class ReconciliationConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.f=prepared();provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.pending=deepcopy(next(iter(self.f['transport'].resources.values())))
        self.resource=captured_resource(self.f['transport']);self.f['transport'].resources[self.resource['id']]=self.resource
        self.context=WebhookContext(self.f['terms'],'fictional-webhook-test-material-2026')
        self.message=notice(self.context,resource=self.resource['id'],reference=self.resource['external_reference'])

    def parallel(self,fn):
        barrier=Barrier(2)
        def wrapped():
            connections.close_all()
            try:barrier.wait(timeout=10);return fn()
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(wrapped) for _ in range(2)]
            return [f.result(timeout=20) for f in futures]

    def test_two_receivers_one_receipt_job_and_audit(self):
        results=self.parallel(lambda:receive(**self.message))
        self.assertEqual(results[0],results[1])
        self.assertEqual((ProviderReceipt.objects.count(),ProviderJob.objects.count(),ProviderIntakeAuditEntry.objects.count()),(1,1,1))

    def test_two_workers_only_one_claim_and_get(self):
        receive(**self.message);claims=self.parallel(worker.claim_next)
        selected=[claim for claim in claims if claim is not None];self.assertEqual(len(selected),1)
        self.assertEqual(worker.process_claim(claim=selected[0],context=self.context,port=self.f['port']),'DONE')
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])

    def test_expired_worker_positive_result_is_preserved_but_not_applied(self):
        receive(**self.message);old=worker.claim_next();checkout,resource,attempt,generation=worker._prepare_get(old,self.context)
        result=self.f['port'].lookup(checkout,resource)
        ProviderJob.objects.filter(pk=old.job_id).update(lease_until=timezone.now()-timedelta(seconds=1))
        fresh=worker.claim_next();self.assertNotEqual(old.token,fresh.token)
        self.assertEqual(worker.process_claim(claim=fresh,context=self.context,port=self.f['port']),'REVIEW')
        fetch=worker._store_fetch(old,attempt,generation,result)
        self.assertEqual(worker.apply_fetch(claim=old,fetch_id=fetch),'STALE')
        self.assertEqual(ProviderFetch.objects.count(),2)
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).secured_ars,0)

    def test_out_of_order_get_keeps_capture_and_financial_audit_once(self):
        receive(**self.message);old=worker.claim_next();checkout,resource,attempt,generation=worker._prepare_get(old,self.context)
        self.f['transport'].resources[resource]=self.pending
        pending=self.f['port'].lookup(checkout,resource)
        self.f['transport'].resources[resource]=self.resource
        new_notice=notice(self.context,resource=resource,reference=self.resource['external_reference']);receive(**new_notice)
        self.assertEqual(worker.run_once(context=self.context,port=self.f['port']),'DONE')
        fetch=worker._store_fetch(old,attempt,generation,pending)
        self.assertEqual(worker.apply_fetch(claim=old,fetch_id=fetch),'STALE')
        self.assertEqual(PaymentCommand.objects.get(pk=attempt).state,'CAPTURED')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)

    def test_notification_during_get_remains_separate_work(self):
        receive(**self.message);original=self.f['port'].lookup
        def arrival(context,resource):
            receive(**notice(self.context,resource=resource,reference=self.resource['external_reference']))
            return original(context,resource)
        with patch.object(self.f['port'],'lookup',side_effect=arrival):
            self.assertEqual(worker.run_once(context=self.context,port=self.f['port']),'DONE')
        self.assertEqual(ProviderJob.objects.filter(state='READY').count(),1)
        self.assertEqual(worker.run_once(context=self.context,port=self.f['port']),'DONE')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)

    def test_notification_before_create_response_correlates_without_new_post(self):
        from uuid import UUID
        from orders import customer
        from orders.contracts import OrderAction
        from storefront.tests.fixtures import guest,quote
        from payments.providers.fake import FakeRestTransport
        from payments.providers.mercadopago import MercadoPagoOrders
        owner=guest();quoted=quote(owner,self.f['variants'][0])
        order=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),
            payload={'quote_id':quoted['id'],'channel':customer.CHANNEL,'method':'PICKUP'},payment_terms=self.f['terms'])['result']
        receipt=provider.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(order['id']),terms=self.f['terms'])
        transport=FakeRestTransport(self.f['terms'],scenario='LOST')
        other=self.f|{'command':UUID(receipt['result']['command_id']),'transport':transport,'port':MercadoPagoOrders(transport=transport)}
        context=WebhookContext(other['terms'],'fictional-webhook-test-material-2026')
        original=other['port'].create
        def early(checkout,body):
            result=original(checkout,body)
            resource=captured_resource(other['transport']);other['transport'].resources[resource['id']]=resource
            receive(**notice(context,resource=resource['id'],reference=resource['external_reference']))
            return result
        with patch.object(other['port'],'create',side_effect=early):
            provider.dispatch(principal=other['manager'],command_id=other['command'],port=other['port'])
        self.assertEqual(worker.run_once(context=context,port=other['port']),'DONE')
        self.assertEqual(PaymentCommand.objects.get(pk=other['command']).state,'CAPTURED')
        self.assertEqual([r.method for r in other['transport'].requests],['POST','GET'])

    def _cancel_race(self,capture_wins):
        from django.db import connection,transaction
        from inventory.locking import lock_inventory
        from orders import customer
        from orders.contracts import OrderAction
        from orders.models import Order
        receive(**self.message);claim=worker.claim_next();checkout,resource,attempt,generation=worker._prepare_get(claim,self.context)
        result=self.f['port'].lookup(checkout,resource);fetch=worker._store_fetch(claim,attempt,generation,result)
        version=str(Order.objects.get(pk=self.f['order']['id']).version)
        holding=Event();competitor=Event()
        def wait_for_waiter():
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND NOT granted")
                    if cursor.fetchone()[0]:return
            raise AssertionError('Competing transaction never waited on existing Inventory gate')
        def cancel():
            return customer.execute(principal=self.f['preparer'],action=OrderAction.CANCEL,operation_id=uuid4(),
                payload={'order_id':self.f['order']['id'],'expected_version':version,'reason':'Fictional concurrent cancellation'})
        original=worker.orders.subject
        def gated_subject(**kwargs):
            subject=original(**kwargs);holding.set();self.assertTrue(competitor.wait(10));wait_for_waiter();return subject
        def capture():
            connections.close_all()
            try:
                if capture_wins:
                    with patch.object(worker.orders,'subject',side_effect=gated_subject):return worker.apply_fetch(claim=claim,fetch_id=fetch)
                self.assertTrue(holding.wait(10));competitor.set()
                return worker.apply_fetch(claim=claim,fetch_id=fetch)
            finally:connections.close_all()
        def cancellation():
            connections.close_all()
            try:
                if capture_wins:
                    self.assertTrue(holding.wait(10));competitor.set();return cancel()
                with transaction.atomic():
                    lock_inventory();holding.set();self.assertTrue(competitor.wait(10));wait_for_waiter();return cancel()
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(capture if capture_wins else cancellation)
            second=pool.submit(cancellation if capture_wins else capture)
            a=first.result(timeout=20);b=second.result(timeout=20)
        row=Order.objects.get(pk=self.f['order']['id'])
        if capture_wins:
            self.assertEqual(a,'DONE');self.assertEqual(b['outcome'],'REJECTED')
            self.assertEqual(PaymentCommand.objects.get(pk=attempt).state,'CAPTURED')
            self.assertNotEqual(row.state,'CANCELLED')
        else:
            self.assertEqual(a['outcome'],'COMMITTED');self.assertEqual(b,'REVIEW')
            self.assertEqual(row.state,'CANCELLED');self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_cancellation_wins_before_atomic_capture_application(self):self._cancel_race(False)
    def test_capture_wins_before_stale_version_cancellation(self):self._cancel_race(True)
