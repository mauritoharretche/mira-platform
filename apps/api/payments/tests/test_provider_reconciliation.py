from copy import deepcopy
from datetime import timedelta
import hashlib,hmac,json
from uuid import UUID,uuid4
from unittest.mock import patch
from django.db import connection,transaction,IntegrityError
from django.test import TransactionTestCase,SimpleTestCase,Client,override_settings
from django.utils import timezone
from audit.models import ProviderIntakeAuditEntry,PaymentAuditEntry
from inventory.models import PaidReservationCommitment,StockMovement
from orders.models import OrderFunding
from payments import provider_service as provider
from payments import provider_reconciliation as worker
from payments.contracts import PaymentValidationError,PaymentConflictError
from payments.models import ProviderReceipt,ProviderJob,ProviderFetch,ProviderApplication,PaymentCommand
from payments.provider_intake import receive
from payments.webhook_auth import WebhookContext,authenticate
from payments.tests.provider_fixtures import prepared,captured_resource
from orders.web_policy import ExternalPaymentTerms


def notice(context,*,resource="ORDfictional",reference="",event=None,instant=None):
    instant=instant or timezone.now();request_id=uuid4().hex;ts=str(int(instant.timestamp()))
    body={"id":event or uuid4().hex,"action":"order.processed","api_version":"v1",
        "application_id":context.terms.application,"live_mode":False,"type":"order",
        "user_id":context.terms.receiver,"data":{"id":resource,"external_reference":reference}}
    raw=json.dumps(body,separators=(",",":")).encode()
    value=f"id:{resource};request-id:{request_id};ts:{ts};"
    digest=hmac.new(context.secret.encode(),value.encode(),hashlib.sha256).hexdigest()
    return dict(context=context,headers=[("x-request-id",request_id),("x-signature",f"ts={ts},v1={digest}")],
                query=[("data.id",resource),("type","order")],body=raw)


class SignatureTests(SimpleTestCase):
    def setUp(self):
        self.context=WebhookContext(ExternalPaymentTerms("10001","20001"),"fictional-webhook-test-material-2026")
        self.message=notice(self.context)
    def auth(self,**overrides):return authenticate(**(self.message|overrides),now=timezone.now())
    def test_valid_signature_preserves_raw_case(self):self.assertTrue(self.auth()["fresh"])
    def test_wrong_secret(self):
        with self.assertRaises(PaymentValidationError):self.auth(context=WebhookContext(self.context.terms,"fictional-other-webhook-material-2026"))
    def test_missing_and_duplicate_headers(self):
        for headers in [[],self.message['headers']*2]:
            with self.subTest(headers=len(headers)),self.assertRaises(PaymentValidationError):self.auth(headers=headers)
    def test_invalid_signature_and_timestamp(self):
        for sig in ['ts=invalid,v1=bad','ts=1234567890,v1='+'0'*64,'ts=1234567890,ts=1234567890,v1='+'0'*64]:
            with self.subTest(sig=sig[:15]),self.assertRaises(PaymentValidationError):self.auth(headers=[('x-request-id','fictional'),('x-signature',sig)])
    def test_repeated_query_rejected(self):
        with self.assertRaises(PaymentValidationError):self.auth(query=self.message['query']*2)
    def test_query_body_and_context_mismatch(self):
        for field,value in [('live_mode',True),('user_id','90001'),('application_id','90002')]:
            body=json.loads(self.message['body']);body[field]=value
            with self.subTest(field=field),self.assertRaises(PaymentValidationError):self.auth(body=json.dumps(body).encode())
    def test_body_duplicate_field_and_size(self):
        for body in [b'{"id":1,"id":2}',b'x'*16385]:
            with self.subTest(size=len(body)),self.assertRaises((PaymentValidationError,ValueError)):self.auth(body=body)
    def test_unknown_old_signal_is_classified_not_silently_fresh(self):
        old=notice(self.context,instant=timezone.now()-timedelta(minutes=16))
        self.assertFalse(authenticate(**old,now=timezone.now())['fresh'])

    def test_millisecond_timestamp_profile(self):
        message=deepcopy(self.message);headers=dict(message['headers']);ts=str(int(timezone.now().timestamp()*1000))
        resource=dict(message['query'])['data.id'];manifest=f"id:{resource};request-id:{headers['x-request-id']};ts:{ts};"
        digest=hmac.new(self.context.secret.encode(),manifest.encode(),hashlib.sha256).hexdigest()
        message['headers']=[('x-request-id',headers['x-request-id']),('x-signature',f'ts={ts},v1={digest}')]
        self.assertTrue(authenticate(**message,now=timezone.now())['fresh'])

    def test_body_id_and_query_resource_conflict(self):
        body=json.loads(self.message['body']);body['data']['id']='ORDdifferent'
        with self.assertRaises(PaymentValidationError):self.auth(body=json.dumps(body).encode())

    def test_metadata_is_not_covered_by_the_signature(self):
        body=json.loads(self.message['body']);body['action']='order.updated'
        # The exact signature authenticates the change signal, not money/action.
        self.assertEqual(self.auth(body=json.dumps(body).encode())['action'],'order.updated')

    def test_secret_must_be_explicitly_fictional(self):
        with self.assertRaises(PaymentValidationError):WebhookContext(self.context.terms,'REPLACE_non_fictional_secret_material')


class DurableReconciliationTests(TransactionTestCase):
    def setUp(self):
        self.f=prepared();self.context=WebhookContext(self.f['terms'],'fictional-webhook-test-material-2026')
        provider.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        self.resource=captured_resource(self.f['transport']);self.f['transport'].resources[self.resource['id']]=self.resource
        self.message=notice(self.context,resource=self.resource['id'],reference=self.resource['external_reference'])
    def receive(self):return receive(**self.message)
    def process(self):return worker.run_once(context=self.context,port=self.f['port'])
    def test_receipt_before_worker_and_full_capture_once(self):
        before=StockMovement.objects.count();self.receive()
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'PENDING')
        self.assertEqual(self.process(),'DONE')
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'COVERED')
        self.assertEqual(PaidReservationCommitment.objects.count(),1)
        self.assertEqual(StockMovement.objects.count(),before)
        counts=(ProviderApplication.objects.filter(kind='APPLIED').count(),PaymentAuditEntry.objects.count())
        self.receive();self.assertEqual(self.process(),'IDLE')
        self.assertEqual(counts,(ProviderApplication.objects.filter(kind='APPLIED').count(),PaymentAuditEntry.objects.count()))
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)
    def test_intake_audit_failure_has_no_receipt_or_job(self):
        with patch('audit.application.record_provider_intake',side_effect=RuntimeError('fictional audit fault')):
            with self.assertRaises(RuntimeError):self.receive()
        self.assertEqual(ProviderReceipt.objects.count(),0);self.assertEqual(ProviderJob.objects.count(),0)
    def test_application_audit_failure_preserves_durable_get(self):
        self.receive()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional audit fault')):
            with self.assertRaises(RuntimeError):self.process()
        self.assertEqual(ProviderFetch.objects.count(),1)
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),0)
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'PENDING')

    def test_audit_writer_outage_after_get_cannot_erase_fetched_money(self):
        self.receive()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Audit outage')),patch('audit.application.record_provider_intake',side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError):self.process()
        self.assertEqual(ProviderFetch.objects.count(),1)
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],self.resource['total_amount'])
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())

    def test_unpaid_read_cannot_erase_unprojected_positive_journal(self):
        from uuid import UUID
        self.receive()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError):self.process()
        unpaid=deepcopy(self.resource);unpaid.update(status='canceled',status_detail='canceled',total_paid_amount='0.00');unpaid['transactions']={'payments':[]}
        self.f['transport'].resources[unpaid['id']]=unpaid
        provider.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
        with self.assertRaises(PaymentConflictError):provider.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(self.f['order']['id']),terms=self.f['terms'])
        self.assertEqual(ProviderFetch.objects.get(job__isnull=False).snapshot['observation']['paid_ars'],self.resource['total_amount'])
        self.assertEqual(ProviderFetch.objects.count(),2)
        self.assertEqual(ProviderFetch.objects.get(job__isnull=True).snapshot['observation']['paid_ars'],'0.00')
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)
    def test_default_disabled_and_loopback_only_endpoint(self):
        c=Client(enforce_csrf_checks=True)
        self.assertEqual(c.post('/api/v1/payments/provider/notifications',data=b'{}',content_type='application/json',HTTP_HOST='localhost').status_code,404)
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context):
            params='&'.join(k+'='+v for k,v in self.message['query']);headers=dict(self.message['headers'])
            response=c.post('/api/v1/payments/provider/notifications?'+params,data=self.message['body'],content_type='application/json',HTTP_HOST='localhost',REMOTE_ADDR='127.0.0.1',HTTP_X_SIGNATURE=headers['x-signature'],HTTP_X_REQUEST_ID=headers['x-request-id'])
            self.assertEqual(response.status_code,200);self.assertEqual(ProviderReceipt.objects.count(),1)
    def test_raw_external_capture_without_proof_rejected(self):
        with self.assertRaises(IntegrityError),transaction.atomic():
            PaymentCommand.objects.filter(pk=self.f['command']).update(state='CAPTURED',revision=100)

    def test_nested_receipt_cannot_ack_before_outer_commit(self):
        with transaction.atomic():
            with self.assertRaises(RuntimeError):self.receive()
        self.assertFalse(ProviderReceipt.objects.exists())

    def test_notification_not_financial_authority(self):
        self.receive()
        self.assertFalse(ProviderFetch.objects.exists())
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).secured_ars,0)
        self.assertFalse(PaidReservationCommitment.objects.exists())

    def test_exact_old_replay_acks_only_existing_receipt(self):
        self.receive()
        with patch('payments.provider_intake.timezone.now',return_value=timezone.now()+timedelta(minutes=30)):
            self.receive()
        self.assertEqual(ProviderReceipt.objects.count(),1)
        self.assertEqual(ProviderIntakeAuditEntry.objects.count(),1)
        unknown=notice(self.context,instant=timezone.now()-timedelta(minutes=30))
        with self.assertRaises(PaymentValidationError):receive(**unknown)

    def test_same_event_changed_content_is_quarantined(self):
        self.receive();body=json.loads(self.message['body']);body['action']='order.updated'
        changed=self.message|{'body':json.dumps(body).encode()}
        for _ in range(2):
            with self.assertRaises(PaymentConflictError):receive(**changed)
        self.assertEqual(ProviderApplication.objects.filter(reason='RECEIPT_IDENTITY_CONFLICT').count(),1)
        self.assertEqual(self.process(),'REVIEW')
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())

    def test_unsigned_event_id_cannot_amplify_one_signed_replay(self):
        self.receive()
        for _ in range(5):
            body=json.loads(self.message['body']);body['id']=uuid4().hex
            with self.assertRaises(PaymentConflictError):receive(**(self.message|{'body':json.dumps(body).encode()}))
        self.assertEqual(ProviderReceipt.objects.count(),1);self.assertEqual(ProviderJob.objects.count(),1)
        self.assertEqual(ProviderApplication.objects.filter(reason='RECEIPT_IDENTITY_CONFLICT').count(),1)
        self.assertEqual(ProviderIntakeAuditEntry.objects.count(),2)

    def test_unknown_type_is_durable_review_without_get(self):
        message=deepcopy(self.message);body=json.loads(message['body']);body['type']='future_topic';body['action']='future.changed'
        message['query'][1]=('type','future_topic');message['body']=json.dumps(body).encode()
        receive(**message);self.assertEqual(self.process(),'IDLE')
        self.assertEqual(ProviderJob.objects.get().state,'REVIEW')
        self.assertEqual(len(self.f['transport'].requests),1)

    def test_partial_capture_is_preserved_without_coverage(self):
        from decimal import Decimal
        partial=format(Decimal(self.resource['total_amount'])/2,'.2f')
        self.resource.update(status='processing',status_detail='in_process',total_paid_amount=partial)
        self.resource['transactions']['payments'][0].update(paid_amount=partial,status='processing',status_detail='in_process')
        self.receive();self.assertEqual(self.process(),'REVIEW')
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],partial)
        self.assertEqual(OrderFunding.objects.get(order_id=self.f['order']['id']).state,'PENDING')

    def cancel_order(self):
        from orders import customer
        from orders.contracts import OrderAction
        from orders.models import Order
        row=Order.objects.get(pk=self.f['order']['id'])
        result=customer.execute(principal=self.f['preparer'],action=OrderAction.CANCEL,operation_id=uuid4(),
            payload={'order_id':str(row.pk),'expected_version':str(row.version),'reason':'Fictional reconciliation cancellation'})
        self.assertEqual(result['outcome'],'COMMITTED')

    def assert_late_exception(self):
        before=StockMovement.objects.count();self.receive();self.assertEqual(self.process(),'REVIEW')
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],self.resource['total_amount'])
        self.assertEqual(StockMovement.objects.count(),before)
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_capture_after_cancel_preserves_money_and_never_reopens(self):
        from orders.models import Order
        self.cancel_order();self.assert_late_exception()
        self.assertEqual(Order.objects.get(pk=self.f['order']['id']).state,'CANCELLED')

    def test_capture_after_release_never_reallocates(self):
        from inventory import reservations
        from orders.models import Order
        row=Order.objects.get(pk=self.f['order']['id'])
        reservations.release_reservation(principal=self.f['preparer'],operation_id=uuid4(),reservation_id=row.reservation_id)
        self.assert_late_exception()

    def test_capture_after_expiry_is_exception(self):
        with patch('django.utils.timezone.now',return_value=timezone.now()+timedelta(seconds=901)):
            self.message=notice(self.context,resource=self.resource['id'],reference=self.resource['external_reference'])
            self.assert_late_exception()

    def test_capture_after_lot_invalidation_is_exception(self):
        from inventory import lot_application
        from inventory.models import StockReservation
        from orders.models import Order
        row=Order.objects.get(pk=self.f['order']['id']);allocation=StockReservation.objects.get(pk=row.reservation_id).allocations.select_related('balance__lot').first()
        lot=allocation.balance.lot
        lot_application.set_lot_status(principal=self.f['preparer'],lot_id=lot.pk,status='BLOCKED',expected_version=lot.version,reason='Fictional safety review')
        self.assert_late_exception()

    def test_money_does_not_take_stock_reassigned_to_other_order(self):
        from storefront.tests.fixtures import guest,quote
        from orders import customer
        from orders.contracts import OrderAction
        from inventory.models import StockReservation
        self.cancel_order();owner=guest();quoted=quote(owner,self.f['variants'][0],'10','EACH')
        other=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),payload={'quote_id':quoted['id'],'channel':customer.CHANNEL,'method':'PICKUP'})['result']
        self.assert_late_exception()
        from orders.models import Order
        self.assertEqual(StockReservation.objects.get(pk=Order.objects.get(pk=other['id']).reservation_id).state,'ACTIVE')

    def test_get_retries_exhaust_with_backoff_and_no_post(self):
        from payments.providers.contracts import RestResponse
        self.receive()
        for _ in range(5):
            self.f['transport'].enqueue(RestResponse(503,b'{}'))
            self.assertEqual(self.process(),'RETRY')
            row=ProviderJob.objects.get();self.assertGreater(row.due_at,timezone.now())
            if row.state!='REVIEW':ProviderJob.objects.filter(pk=row.pk).update(due_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(ProviderJob.objects.get().state,'REVIEW')
        self.assertEqual(self.process(),'IDLE')
        self.assertEqual(ProviderFetch.objects.count(),5)
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_expired_empty_claim_recovers_with_new_token(self):
        self.receive();old=worker.claim_next()
        ProviderJob.objects.filter(pk=old.job_id).update(lease_until=timezone.now()-timedelta(seconds=1))
        fresh=worker.claim_next();self.assertNotEqual(old.token,fresh.token);self.assertEqual(fresh.fence,old.fence+1)
        self.assertEqual(worker.process_claim(claim=old,context=self.context,port=self.f['port']),'DEFERRED')
        self.assertEqual(worker.process_claim(claim=fresh,context=self.context,port=self.f['port']),'DONE')

    def test_journal_survives_restart_after_business_audit_failure(self):
        self.receive()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional apply audit fault')):
            with self.assertRaises(RuntimeError):self.process()
        self.assertEqual(ProviderFetch.objects.count(),1)
        ProviderJob.objects.update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.process(),'DONE')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        self.assertEqual(ProviderFetch.objects.count(),2)

    def test_expired_guest_and_no_browser_needed(self):
        from identity.models import GuestIdentity
        future=timezone.now()+timedelta(seconds=3601)
        self.assertFalse(GuestIdentity.objects.filter(expires_at__gt=future).exists())
        with patch('django.utils.timezone.now',return_value=future),patch('identity.guests.guest_owner',side_effect=AssertionError('No guest session may be borrowed')):
            self.message=notice(self.context,resource=self.resource['id'],reference=self.resource['external_reference'])
            self.receive();self.assertEqual(self.process(),'REVIEW')
        # The original900-second reservation also expired; never extend it just
        # to make a guest-expiry test cover money. Evidence/attribution survives.
        self.assertTrue(PaymentAuditEntry.objects.filter(action='provider.observed',actor_id__startswith='integration:mercadopago:').exists())
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],self.resource['total_amount'])

    def test_browser_closed_capture_with_original_reservation(self):
        self.receive()
        with patch('identity.guests.guest_owner',side_effect=AssertionError('No guest browser/session dependency')):
            self.assertEqual(self.process(),'DONE')
        self.assertTrue(PaymentAuditEntry.objects.filter(action='evidence.applied',actor_id__startswith='integration:mercadopago:').exists())

    def test_reconciled_capture_still_does_not_authorize_external_delivery(self):
        from orders.models import Order
        from orders.payments import require_coverage
        from orders.contracts import OrderConflictError
        self.receive();self.assertEqual(self.process(),'DONE')
        with self.assertRaises(OrderConflictError):require_coverage(Order.objects.get(pk=self.f['order']['id']))

    def test_new_event_on_same_resource_not_deduped_as_old(self):
        self.receive();self.assertEqual(self.process(),'DONE')
        self.message=notice(self.context,resource=self.resource['id'],reference=self.resource['external_reference'])
        self.receive();self.assertEqual(self.process(),'DONE')
        self.assertEqual(ProviderReceipt.objects.count(),2)
        self.assertEqual(ProviderFetch.objects.count(),2)
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)

    def test_fetch_outside_transaction_and_inventory_lock(self):
        original=self.f['transport'].send
        def guarded(request):
            self.assertFalse(connection.in_atomic_block)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'")
                self.assertEqual(cursor.fetchone()[0],0)
            return original(request)
        self.receive()
        with patch.object(self.f['transport'],'send',side_effect=guarded):self.assertEqual(self.process(),'DONE')

    def test_normalized_get_contains_no_raw_provider_pii(self):
        self.resource['payer']={'email':'fictional-payer@example.invalid','first_name':'Fictional'}
        self.receive();self.process();self.assertNotIn('payer',json.dumps(ProviderFetch.objects.get().snapshot))

    def test_receipt_and_application_facts_are_immutable(self):
        self.receive();self.process()
        for model,field,value in [(ProviderReceipt,'action','order.updated'),(ProviderFetch,'snapshot',{}),(ProviderApplication,'reason','changed')]:
            with self.subTest(model=model.__name__),self.assertRaises(IntegrityError),transaction.atomic():model.objects.all().update(**{field:value})

    def post(self,client=None):
        client=client or Client(enforce_csrf_checks=True);headers=dict(self.message['headers'])
        query='&'.join(k+'='+v for k,v in self.message['query'])
        return client.post('/api/v1/payments/provider/notifications?'+query,data=self.message['body'],content_type='application/json',
            HTTP_HOST='localhost',REMOTE_ADDR='127.0.0.1',HTTP_X_SIGNATURE=headers['x-signature'],HTTP_X_REQUEST_ID=headers['x-request-id'])

    def test_commit_failure_never_acknowledges_success(self):
        from django.db import DatabaseError
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context),patch.object(connection,'commit',side_effect=DatabaseError('fictional commit fault')):
            self.assertEqual(self.post().status_code,503)
        self.assertFalse(ProviderReceipt.objects.exists());self.assertFalse(ProviderJob.objects.exists())

    def test_job_insert_failure_rolls_back_receipt_and_ack(self):
        from django.db import DatabaseError
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context),patch('payments.provider_intake.ProviderJob.objects.create',side_effect=DatabaseError('fictional job persistence fault')):
            self.assertEqual(self.post().status_code,503)
        self.assertFalse(ProviderReceipt.objects.exists());self.assertFalse(ProviderIntakeAuditEntry.objects.exists())

    def test_non_loopback_request_is_rejected(self):
        c=Client(enforce_csrf_checks=True);headers=dict(self.message['headers'])
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context):
            response=c.post('/api/v1/payments/provider/notifications',data=self.message['body'],content_type='application/json',HTTP_HOST='localhost',REMOTE_ADDR='192.0.2.1',HTTP_X_SIGNATURE=headers['x-signature'],HTTP_X_REQUEST_ID=headers['x-request-id'])
        self.assertEqual(response.status_code,401);self.assertFalse(ProviderReceipt.objects.exists())

    def test_lost_ack_after_commit_replays_the_existing_receipt(self):
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context):
            with patch('payments.provider_webhook_http.JsonResponse',side_effect=RuntimeError('fictional lost ACK')):
                with self.assertRaises(RuntimeError):self.post()
            self.assertEqual(ProviderReceipt.objects.count(),1)
            self.assertEqual(self.post().status_code,200)
        self.assertEqual(ProviderIntakeAuditEntry.objects.filter(action='provider.received').count(),1)

    def test_ack_observer_sees_committed_receipt_and_job(self):
        from django.http import JsonResponse
        seen=[]
        def after_commit(*args,**kwargs):
            self.assertFalse(connection.in_atomic_block)
            seen.append((ProviderReceipt.objects.count(),ProviderJob.objects.count()))
            return JsonResponse(*args,**kwargs)
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context),patch('payments.provider_webhook_http.JsonResponse',side_effect=after_commit):
            self.assertEqual(self.post().status_code,200)
        self.assertEqual(seen,[(1,1)])

    def test_uncorrelated_resource_one_safe_probe_then_durable_review(self):
        self.message=notice(self.context,resource='ORDnotyetknown',reference='')
        self.receive();self.assertEqual(self.process(),'DEFERRED')
        row=ProviderJob.objects.get();self.assertEqual((row.state,row.attempts),('REVIEW',1))
        self.assertIsNone(row.attempt_id);self.assertEqual(self.process(),'IDLE')
        self.assertEqual([r.method for r in self.f['transport'].requests],['POST','GET'])
        self.assertFalse(ProviderFetch.objects.exists())
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())

    def test_resource_conflict_keeps_positive_money_and_original_owner(self):
        from storefront.tests.fixtures import guest,quote
        from orders import customer
        from orders.contracts import OrderAction
        from uuid import UUID
        from payments.models import ProviderResource
        owner=guest();q=quote(owner,self.f['variants'][0])
        other=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),payload={'quote_id':q['id'],'channel':customer.CHANNEL,'method':'PICKUP'},payment_terms=self.f['terms'])['result']
        receipt=provider.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(other['id']),terms=self.f['terms'])
        foreign=ProviderResource.objects.create(attempt_id=receipt['result']['command_id'],provider='MERCADO_PAGO',mode='SANDBOX',receiver=self.f['terms'].receiver,kind='PAYMENT',external_id='PAYforeign')
        self.resource['transactions']['payments'][0]['id']=foreign.external_id
        self.receive();self.assertEqual(self.process(),'REVIEW');foreign.refresh_from_db()
        self.assertEqual(str(foreign.attempt_id),receipt['result']['command_id'])
        self.assertEqual(ProviderFetch.objects.get().snapshot['observation']['paid_ars'],self.resource['total_amount'])
        with self.assertRaises(PaymentConflictError):provider.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(self.f['order']['id']),terms=self.f['terms'])

    def test_later_unpaid_blocks_coverage_without_erasing_capture(self):
        self.receive();self.assertEqual(self.process(),'DONE')
        unpaid=deepcopy(self.resource);unpaid.update(status='canceled',status_detail='canceled',total_paid_amount='0.00');unpaid['transactions']={'payments':[]}
        self.f['transport'].resources[unpaid['id']]=unpaid
        self.message=notice(self.context,resource=unpaid['id'],reference=unpaid['external_reference']);self.receive()
        self.assertEqual(self.process(),'REVIEW')
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'CAPTURED')
        funding=OrderFunding.objects.get(order_id=self.f['order']['id']);self.assertEqual(funding.state,'BLOCKED');self.assertGreater(funding.secured_ars,0)
        with self.assertRaises(IntegrityError),transaction.atomic():OrderFunding.objects.filter(pk=funding.pk).update(state='PENDING',secured_ars=0)

    def test_restart_with_preserved_rows_uses_original_identities(self):
        from django.db import connections
        self.receive();claim=worker.claim_next();checkout,resource,attempt,generation=worker._prepare_get(claim,self.context)
        result=self.f['port'].lookup(checkout,resource);fid=worker._store_fetch(claim,attempt,generation,result)
        digest=ProviderFetch.objects.get(pk=fid).snapshot_sha256
        ProviderJob.objects.filter(pk=claim.job_id).update(lease_until=timezone.now()-timedelta(seconds=1));connections.close_all()
        self.assertEqual(self.process(),'DONE');self.assertEqual(ProviderFetch.objects.get(pk=fid).snapshot_sha256,digest)
        self.assertEqual(PaymentCommand.objects.get(pk=attempt).state,'CAPTURED')
        self.assertEqual([r.method for r in self.f['transport'].requests].count('POST'),1)

    def test_bounded_management_command_needs_explicit_fake_port(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from io import StringIO
        with self.assertRaises(CommandError):call_command('reconcile_provider',stdout=StringIO())
        self.receive()
        with override_settings(PAYMENT_WEBHOOK_TEST_ENABLED=True,PAYMENT_WEBHOOK_TEST_CONTEXT=self.context,PAYMENT_RECONCILIATION_TEST_PORT=self.f['port']):
            output=StringIO();call_command('reconcile_provider',limit=2,stdout=output)
            self.assertIn('DONE',output.getvalue());self.assertIn('IDLE',output.getvalue())

    def _prior_attempt_pair(self):
        f=self.f
        old=captured_resource(f['transport']);unpaid=deepcopy(old);unpaid.update(status='canceled',status_detail='canceled',total_paid_amount='0.00',transactions={'payments':[]})
        f['transport'].resources[old['id']]=unpaid
        provider.lookup(principal=f['manager'],command_id=f['command'],port=f['port'])
        second=provider.prepare(principal=f['manager'],operation_id=uuid4(),order_id=UUID(f['order']['id']),terms=f['terms'])
        provider.dispatch(principal=f['manager'],command_id=UUID(second['result']['command_id']),port=f['port'])
        new=deepcopy(next(v for k,v in f['transport'].resources.items() if k!=old['id']))
        new.update(status='processed',status_detail='accredited',total_paid_amount=new['total_amount'])
        new['transactions']={'payments':[{'id':'PAY'+uuid4().hex.upper(),'amount':new['total_amount'],'paid_amount':new['total_amount'],'status':'processed','status_detail':'accredited'}]}
        f['transport'].resources[old['id']]=old;f['transport'].resources[new['id']]=new
        ctx=WebhookContext(f['terms'],'fictional-webhook-test-material-2026')
        receive(**notice(ctx,resource=old['id'],reference=old['external_reference']))
        claim=worker.claim_next();checkout,resource,attempt,generation=worker._prepare_get(claim,ctx)
        result=f['port'].lookup(checkout,resource)
        return f,old,new,ctx,claim,attempt,generation,result

    def test_other_attempt_unprojected_positive_journal_blocks_capture(self):
        f,old,new,ctx,claim,attempt,generation,result=self._prior_attempt_pair()
        worker._store_fetch(claim,attempt,generation,result)
        receive(**notice(ctx,resource=new['id'],reference=new['external_reference']))
        self.assertEqual(worker.run_once(context=ctx,port=f['port']),'REVIEW')
        self.assertFalse(ProviderApplication.objects.filter(kind='APPLIED').exists())
        self.assertEqual(OrderFunding.objects.get(order_id=f['order']['id']).state,'PENDING')

    def test_expired_prior_worker_quarantines_successor_coverage(self):
        f,old,new,ctx,claim,attempt,generation,result=self._prior_attempt_pair()
        receive(**notice(ctx,resource=new['id'],reference=new['external_reference']))
        self.assertEqual(worker.run_once(context=ctx,port=f['port']),'DONE')
        ProviderJob.objects.filter(pk=claim.job_id).update(lease_until=timezone.now()-timedelta(seconds=1))
        fetch=worker._store_fetch(claim,attempt,generation,result)
        self.assertEqual(worker.apply_fetch(claim=claim,fetch_id=fetch),'STALE')
        self.assertEqual(OrderFunding.objects.get(order_id=f['order']['id']).state,'BLOCKED')
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(),1)
        funding=OrderFunding.objects.get(order_id=f['order']['id'])
        self.assertEqual(format(funding.secured_ars,'.2f'),new['total_amount'])
        proof=ProviderApplication.objects.get(kind='APPLIED')
        self.assertEqual(PaymentCommand.objects.get(pk=proof.attempt_id).state,'CAPTURED')
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)
        receive(**notice(ctx,resource=new['id'],reference=new['external_reference']))
        self.assertEqual(worker.run_once(context=ctx,port=f['port']),'REVIEW')
        self.assertEqual(OrderFunding.objects.get(order_id=f['order']['id']).state,'BLOCKED')
        self.assertEqual(PaymentAuditEntry.objects.filter(action='evidence.applied').count(),1)
