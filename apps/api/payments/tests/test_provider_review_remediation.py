"""Independent-review R01/R02 regressions; fictional PostgreSQL only."""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from audit.models import PaymentAuditEntry
from inventory.models import PaidReservationCommitment
from orders.models import OrderFunding
from payments import provider_service as provider,provider_reconciliation as worker
from payments.models import ProviderFetch,ProviderJob,ProviderApplication,PaymentCommand,ProviderAttempt
from payments.provider_intake import receive
from payments.tests.provider_fixtures import prepared,captured_resource
from payments.tests.test_provider_reconciliation import notice
from payments.webhook_auth import WebhookContext


class ReviewRemediationTests(TransactionTestCase):
    def setUp(self):
        self.f=prepared();self.ctx=WebhookContext(self.f['terms'],'fictional-webhook-test-material-2026')

    def capture(self):
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.value=captured_resource(self.f['transport']);self.f['transport'].resources[self.value['id']]=self.value
        receive(**notice(self.ctx,resource=self.value['id'],reference=self.value['external_reference']))
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'COVERED')

    def unpaid(self):
        value=deepcopy(self.value);value.update(status='canceled',status_detail='canceled',total_paid_amount='0.00',transactions={'payments':[]})
        self.f['transport'].resources[value['id']]=value

    def lookup(self):return provider.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])

    def test_R01_legacy_contradiction_quarantines_reconciled_coverage(self):
        self.capture();self.unpaid();self.lookup()
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        row=OrderFunding.objects.get(order_id=self.f['order']['id'])
        self.assertEqual(row.state,'BLOCKED');self.assertEqual(format(row.secured_ars,'.2f'),self.value['total_amount'])
        self.assertEqual(PaidReservationCommitment.objects.count(),1)

    def test_R02_id_only_notice_recovers_lost_create_without_post(self):
        self.f['transport'].scenario='LOST'
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        receive(**notice(self.ctx,resource=value['id']))
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])

    def test_R01_positive_authorized_query_survives_payment_audit_outage(self):
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        row=ProviderFetch.objects.get(job__isnull=True)
        self.assertEqual(row.snapshot['observation']['paid_ars'],value['total_amount'])
        self.assertEqual(row.fence,0)
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'PENDING')
        self.lookup();self.assertEqual(ProviderFetch.objects.filter(job__isnull=True).count(),2)
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'CAPTURE_OBSERVED')

    def test_R01_quarantine_commits_before_failing_payment_audit(self):
        self.capture();self.unpaid()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertTrue(ProviderFetch.objects.filter(job__isnull=True).exists())
        self.lookup();self.lookup()
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)
        self.assertEqual(PaidReservationCommitment.objects.count(),1)

    def test_R01_identity_conflict_query_keeps_owner_and_quarantines(self):
        from payments.models import ProviderResource
        from payments.providers.contracts import RestResponse
        from payments.contracts import canonical
        self.capture();foreign=ProviderResource.objects.get(kind='PAYMENT')
        # Same existing resource contradicts the returned ORDER identity. The
        # normalizer refuses it; no resource owner is changed by a failed read.
        wrong=deepcopy(self.value);wrong['id']='ORDforeign'
        self.f['transport'].enqueue(RestResponse(200,canonical(wrong).encode()))
        self.lookup();foreign.refresh_from_db()
        self.assertEqual(foreign.attempt_id,self.f['command'])
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(ProviderFetch.objects.get(job__isnull=True).snapshot['observation'],None)

    def test_R01_exhausted_worker_after_manual_contradiction_never_restores_coverage(self):
        from payments.providers.contracts import RestResponse
        self.capture();self.unpaid();self.lookup()
        receive(**notice(self.ctx,resource=self.value['id'],reference=self.value['external_reference']))
        for _ in range(5):
            self.f['transport'].enqueue(RestResponse(503,b'{}'))
            worker.run_once(context=self.ctx,port=self.f['port'])
            job=ProviderJob.objects.order_by('-created_at').first()
            if job.state!='REVIEW':ProviderJob.objects.filter(pk=job.pk).update(due_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(job.state,'REVIEW')
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def lost(self):
        self.f['transport'].scenario='LOST'
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.value=captured_resource(self.f['transport']);self.f['transport'].resources[self.value['id']]=self.value
        receive(**notice(self.ctx,resource=self.value['id']))

    def test_R02_probe_is_get_only_outside_locks_and_guest_session(self):
        self.lost();original=self.f['transport'].send
        def guarded(request):
            self.assertEqual(request.method,'GET');self.assertFalse(connection.in_atomic_block)
            with connection.cursor() as c:
                c.execute("SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'");self.assertEqual(c.fetchone()[0],0)
            return original(request)
        with patch.object(self.f['transport'],'send',side_effect=guarded),patch('identity.guests.guest_owner',side_effect=AssertionError('No guest impersonation')):
            self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')

    def test_R02_unknown_resource_is_durable_review_and_duplicate_not_reset(self):
        receive(**notice(self.ctx,resource='ORDunknown'));job=ProviderJob.objects.get()
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DEFERRED')
        job.refresh_from_db();self.assertEqual(job.state,'REVIEW');self.assertEqual(job.attempts,1)
        self.assertFalse(ProviderFetch.objects.exists());self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertEqual([r.method for r in self.f['transport'].requests],['GET'])

    def test_R02_missing_persisted_reference_remains_review(self):
        self.lost();self.f['transport'].resources[self.value['id']]['external_reference']='UNBOUNDfictional'
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DEFERRED')
        self.assertEqual(ProviderJob.objects.get().state,'REVIEW');self.assertFalse(ProviderJob.objects.get().attempt_id)

    def test_R02_ambiguous_reference_defense_without_illegal_database_fixture(self):
        self.lost();attempt=ProviderAttempt.objects.get(pk=self.f['command'])
        # SQL makes persistent external_reference unique. Exercise the defensive
        # cardinality check without fabricating a constraint-violating row.
        with patch.object(worker,'_reference_candidates',return_value=[attempt,attempt]):
            self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DEFERRED')
        self.assertEqual(ProviderJob.objects.get().state,'REVIEW');self.assertFalse(ProviderFetch.objects.exists())

    def test_R02_cross_account_and_mode_responses_never_bind(self):
        from payments.providers.contracts import RestResponse
        from payments.contracts import canonical
        self.lost()
        for change in [{'user_id':'90001'},{'live_mode':True},{'integration_data':{'application_id':'90002'}}]:
            with self.subTest(change=list(change)):
                self.f['transport'].enqueue(RestResponse(200,canonical(self.value|change).encode()))
                worker.run_once(context=self.ctx,port=self.f['port'])
                self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
                self.assertEqual(ProviderJob.objects.order_by('-created_at').first().state,'REVIEW')
                if change!={'integration_data':{'application_id':'90002'}}:
                    receive(**notice(self.ctx,resource=self.value['id']))
        self.assertFalse(ProviderFetch.objects.exists())

    def test_R02_unsigned_body_hint_is_not_correlation_authority(self):
        self.f['transport'].scenario='LOST';provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        receive(**notice(self.ctx,resource=value['id'],reference='UNTRUSTEDhint'))
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')
        self.assertEqual(ProviderJob.objects.get().attempt_id,self.f['command'])
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['reference'],value['external_reference'])

    def test_R02_repeat_same_signed_notice_performs_no_extra_get_or_post(self):
        self.f['transport'].scenario='LOST';provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        message=notice(self.ctx,resource=value['id']);receive(**message)
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')
        receive(**message);self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'IDLE')
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])

    def test_R02_probe_transport_budget_five_gets_no_post_retry(self):
        from payments.providers.contracts import RestResponse
        self.lost()
        for _ in range(5):
            self.f['transport'].enqueue(RestResponse(503,b'{}'));worker.run_once(context=self.ctx,port=self.f['port'])
            job=ProviderJob.objects.get()
            if job.state!='REVIEW':ProviderJob.objects.filter(pk=job.pk).update(due_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(job.state,'REVIEW');self.assertEqual(job.attempts,5)
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST']+['GET']*5)

    def test_R02_positive_probe_survives_payment_audit_failure(self):
        self.lost()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError):worker.run_once(context=self.ctx,port=self.f['port'])
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],self.value['total_amount'])
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        ProviderJob.objects.update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_R02_expired_probe_claim_retains_money_but_cannot_capture(self):
        self.lost();original=self.f['port'].discover
        def late(terms,resource):
            result=original(terms,resource)
            ProviderJob.objects.update(lease_until=timezone.now()-timedelta(seconds=1))
            return result
        with patch.object(self.f['port'],'discover',side_effect=late):
            self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'STALE')
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],self.value['total_amount'])
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())

    def test_R02_notice_before_create_record_uses_id_only_probe(self):
        self.f['transport'].scenario='LOST';original=self.f['port'].create
        def during_create(context,body):
            result=original(context,body)
            value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
            receive(**notice(self.ctx,resource=value['id']))
            self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DONE')
            return result
        with patch.object(self.f['port'],'create',side_effect=during_create):
            provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])

    def test_R02_known_binding_rejects_incompatible_reference_without_rebinding(self):
        from payments.models import ProviderResource
        self.capture();value=deepcopy(self.value);value['external_reference']='DIFFERENTreference'
        self.f['transport'].resources[value['id']]=value
        receive(**notice(self.ctx,resource=value['id']))
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'REVIEW')
        self.assertEqual(ProviderResource.objects.get(kind='ORDER').attempt_id,self.f['command'])
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')

    def test_R02_missing_reference_or_unsafe_id_cannot_select_arbitrary_url(self):
        from payments.contracts import PaymentValidationError
        self.lost();del self.f['transport'].resources[self.value['id']]['external_reference']
        worker.run_once(context=self.ctx,port=self.f['port'])
        self.assertEqual(ProviderJob.objects.get().state,'REVIEW')
        before=len(self.f['transport'].requests)
        with self.assertRaises(PaymentValidationError):self.f['port'].discover(self.f['terms'],'http://not-loopback.invalid')
        self.assertEqual(len(self.f['transport'].requests),before)

    def test_R01_worker_and_authorized_lookup_race_share_negative_authority(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections
        self.capture();self.unpaid();receive(**notice(self.ctx,resource=self.value['id']))
        barrier=Barrier(2);original=self.f['port'].lookup
        def overlap(context,resource=None):
            self.assertFalse(connection.in_atomic_block);barrier.wait(timeout=10)
            return original(context,resource)
        def run(manual):
            connections.close_all()
            try:return self.lookup() if manual else worker.run_once(context=self.ctx,port=self.f['port'])
            finally:connections.close_all()
        with patch.object(self.f['port'],'lookup',side_effect=overlap),ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(run,True);b=pool.submit(run,False);a.result(timeout=20);outcome=b.result(timeout=20)
        self.assertIn(outcome,{'STALE','REVIEW'})
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)
        self.assertEqual(PaidReservationCommitment.objects.count(),1)
        self.assertEqual(ProviderFetch.objects.count(),3)

    def test_R01_order_audit_outage_retains_journal_and_recovery_blocks(self):
        self.capture();self.unpaid()
        with patch('audit.application.record_order_event',side_effect=RuntimeError('fictional Orders Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.assertTrue(ProviderFetch.objects.filter(job__isnull=True).exists())
        self.lookup();self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')

    def test_R01_unprojected_authorized_money_then_unpaid_blocks_successor(self):
        from uuid import UUID
        from payments.contracts import PaymentConflictError
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.value=captured_resource(self.f['transport']);self.f['transport'].resources[self.value['id']]=self.value
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.unpaid();self.lookup();self.lookup()
        with self.assertRaises(PaymentConflictError):provider.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(self.f['order']['id']),terms=self.f['terms'])
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
        self.assertEqual(ProviderFetch.objects.filter(job__isnull=True).count(),3)
        self.assertTrue(ProviderFetch.objects.filter(snapshot__observation__paid_ars=self.value['total_amount']).exists())
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_R01_manual_journal_has_no_positive_job_authority(self):
        from django.db import IntegrityError,transaction
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        self.lookup();entry=ProviderFetch.objects.get(job__isnull=True)
        with self.assertRaises(IntegrityError),transaction.atomic():
            ProviderFetch.objects.create(job=None,attempt=entry.attempt,fence=1,token=uuid4(),generation=entry.generation+100,
                snapshot=entry.snapshot,snapshot_sha256=entry.snapshot_sha256)
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'PENDING')
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())

    def test_edge_R01_pending_quarantine_survives_new_captured_query(self):
        self.capture();self.unpaid()
        with patch('audit.application.record_order_event',side_effect=RuntimeError('fictional Orders Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        pending=ProviderFetch.objects.get(job__isnull=True)
        original=(pending.snapshot,pending.snapshot_sha256)
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'COVERED')
        self.f['transport'].resources[self.value['id']]=deepcopy(self.value)
        self.lookup()
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
        pending.refresh_from_db();self.assertEqual((pending.snapshot,pending.snapshot_sha256),original)
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        self.assertEqual(PaidReservationCommitment.objects.count(),1)
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)

    def discovery_owner_race(self):
        from uuid import UUID
        from orders import customer
        from orders.contracts import OrderAction
        from storefront.tests.fixtures import guest,quote
        from payments.models import ProviderResource
        self.lost()
        owner=guest();quoted=quote(owner,self.f['variants'][0],'1','EACH')
        order=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),
            payload={'quote_id':quoted['id'],'channel':customer.CHANNEL,'method':'PICKUP'},payment_terms=self.f['terms'])['result']
        receipt=provider.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(order['id']),terms=self.f['terms'])
        foreign=UUID(receipt['result']['command_id']);original=self.f['port'].discover
        def during_get(terms,resource):
            self.assertFalse(connection.in_atomic_block)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'")
                self.assertEqual(cursor.fetchone()[0],0)
            result=original(terms,resource)
            ProviderResource.objects.create(provider=terms.provider,mode=terms.mode,receiver=terms.receiver,
                kind='ORDER',external_id=resource,attempt_id=foreign)
            return result
        return foreign,during_get

    def test_edge_R02_discovery_owner_race_preserves_verified_money(self):
        from inventory.models import StockReservation
        from payments.models import ProviderResource
        foreign,during_get=self.discovery_owner_race()
        reservations=StockReservation.objects.count()
        with patch.object(self.f['port'],'discover',side_effect=during_get):
            self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DEFERRED')
        self.assertEqual(ProviderJob.objects.get().reason,'DISCOVERY_OWNER_CONFLICT')
        entry=ProviderFetch.objects.filter(attempt_id=self.f['command']).get()
        self.assertEqual(entry.snapshot['observation']['paid_ars'],self.value['total_amount'])
        self.assertEqual(entry.snapshot['observation']['reference'],self.value['external_reference'])
        self.assertEqual(ProviderResource.objects.get(kind='ORDER').attempt_id,foreign)
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertEqual(StockReservation.objects.count(),reservations)
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'PENDING')
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])

    def pending_orders_quarantine(self):
        self.capture();self.unpaid()
        with patch('audit.application.record_order_event',side_effect=RuntimeError('fictional Orders Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.f['transport'].resources[self.value['id']]=deepcopy(self.value)

    def test_edge_R01_worker_recovers_quarantine_before_new_generation(self):
        self.pending_orders_quarantine()
        receive(**notice(self.ctx,resource=self.value['id']))
        self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'REVIEW')
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        self.assertEqual(PaidReservationCommitment.objects.count(),1)

    def test_edge_R01_recovery_failure_prevents_new_get_and_repeat_is_idempotent(self):
        from audit.models import OrderAuditEntry
        self.pending_orders_quarantine();requests=len(self.f['transport'].requests)
        before=OrderAuditEntry.objects.count()
        with patch('audit.application.record_order_event',side_effect=RuntimeError('fictional Orders Audit outage')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.assertEqual(len(self.f['transport'].requests),requests)
        self.lookup();self.lookup();self.lookup()
        self.assertEqual(OrderAuditEntry.objects.count(),before+1)
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_edge_R01_pending_journal_and_new_query_race(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event,current_thread
        from django.db import connections
        from audit import application as audit
        self.capture();self.unpaid()
        reader_in_get=Event();writer_failed=Event()
        original_get=self.f['port'].lookup;original_audit=audit.record_order_event
        def get(context,resource=None):
            self.assertFalse(connection.in_atomic_block)
            if current_thread().name=='fictional-negative-writer':
                self.assertTrue(reader_in_get.wait(10));return original_get(context,resource)
            reader_in_get.set();self.assertTrue(writer_failed.wait(10))
            self.f['transport'].resources[self.value['id']]=deepcopy(self.value)
            return original_get(context,resource)
        def order_audit(**kwargs):
            if current_thread().name=='fictional-negative-writer':raise RuntimeError('fictional Orders Audit outage')
            return original_audit(**kwargs)
        def run(writer):
            connections.close_all();current_thread().name='fictional-negative-writer' if writer else 'fictional-positive-reader'
            try:
                if writer:
                    with self.assertRaises(RuntimeError):self.lookup()
                else:self.lookup()
            finally:
                if writer:writer_failed.set()
                connections.close_all()
        with patch.object(self.f['port'],'lookup',side_effect=get),patch.object(audit,'record_order_event',side_effect=order_audit),ThreadPoolExecutor(max_workers=2) as pool:
            writer=pool.submit(run,True);reader=pool.submit(run,False)
            writer.result(timeout=25);reader.result(timeout=25)
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'BLOCKED')
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        self.assertEqual(PaidReservationCommitment.objects.count(),1)
        self.assertEqual(ProviderFetch.objects.count(),3)

    def test_edge_R02_unverifiable_owner_conflict_keeps_only_bounded_exception(self):
        from payments.models import ProviderResource
        foreign,during_get=self.discovery_owner_race()
        self.f['transport'].resources[self.value['id']]['total_paid_amount']='99999.00'
        with patch.object(self.f['port'],'discover',side_effect=during_get):
            self.assertEqual(worker.run_once(context=self.ctx,port=self.f['port']),'DEFERRED')
        self.assertEqual(ProviderJob.objects.get().reason,'UNVERIFIED_DISCOVERED_RESOURCE')
        self.assertFalse(ProviderFetch.objects.exists())
        self.assertEqual(ProviderResource.objects.get(kind='ORDER').attempt_id,foreign)
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())

    def test_edge_R02_conflict_journal_survives_audit_outage(self):
        from payments.models import ProviderResource
        foreign,during_get=self.discovery_owner_race()
        with patch.object(self.f['port'],'discover',side_effect=during_get),patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Payment Audit outage')):
            with self.assertRaises(RuntimeError):worker.run_once(context=self.ctx,port=self.f['port'])
        entry=ProviderFetch.objects.get()
        self.assertEqual(entry.snapshot['observation']['paid_ars'],self.value['total_amount'])
        self.assertEqual(ProviderResource.objects.get(kind='ORDER').attempt_id,foreign)
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])

    def test_edge_R02_conflict_replay_is_idempotent_and_cannot_apply(self):
        from payments.models import ProviderResource
        from audit.models import ProviderIntakeAuditEntry
        foreign,during_get=self.discovery_owner_race();claim=worker.claim_next()
        with patch.object(self.f['port'],'discover',side_effect=during_get):
            self.assertEqual(worker.process_claim(claim=claim,context=self.ctx,port=self.f['port']),'DEFERRED')
        entry=ProviderFetch.objects.get();snapshot=(entry.snapshot,entry.snapshot_sha256)
        counts=(ProviderApplication.objects.count(),PaymentAuditEntry.objects.count(),ProviderIntakeAuditEntry.objects.count())
        worker._discovery_conflict(claim,entry.pk);worker._discovery_conflict(claim,entry.pk)
        self.assertEqual((ProviderApplication.objects.count(),PaymentAuditEntry.objects.count(),ProviderIntakeAuditEntry.objects.count()),counts)
        self.assertEqual(worker.apply_fetch(claim=claim,fetch_id=entry.pk),'STALE')
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertEqual(ProviderResource.objects.get(kind='ORDER').attempt_id,foreign)
        entry.refresh_from_db();self.assertEqual((entry.snapshot,entry.snapshot_sha256),snapshot)
