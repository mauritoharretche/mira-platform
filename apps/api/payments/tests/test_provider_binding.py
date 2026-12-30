from copy import deepcopy
from datetime import timedelta
from uuid import UUID, uuid4
from unittest.mock import patch

from django.db import connection, transaction, IntegrityError
from django.test import TransactionTestCase
from django.utils import timezone
from django.contrib.auth.models import Permission
from audit.models import PaymentAuditEntry
from identity.contracts import AccessDenied, AuthenticationRequired
from identity.guests import guest_owner
from identity.models import GuestIdentity
from inventory.models import StockMovement, PaidReservationCommitment
from orders.models import OrderFunding, ExternalPaymentTerms as StoredTerms
from orders.web_policy import ExternalPaymentTerms
from payments import provider_service, application
from payments.contracts import PaymentConflictError, PaymentValidationError
from payments.models import (PaymentCommand, PaymentIntent, ProviderAttempt, ProviderBinding,
                             ProviderObservation, ProviderResource, PaymentEvent)
from payments.providers.contracts import CreateOutcome, LookupOutcome, RestResponse
from payments.providers.fake import FakeRestTransport
from payments.providers.mercadopago import MercadoPagoOrders
from payments.contracts import canonical
from .provider_fixtures import prepared, captured_resource


class ProviderBindingTests(TransactionTestCase):
    def setUp(self):self.f=prepared()

    def dispatch(self):return provider_service.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
    def lookup(self):return provider_service.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
    def prepare_again(self,operation=None,terms=None):
        return provider_service.prepare(principal=self.f['manager'],operation_id=operation or uuid4(),
            order_id=UUID(self.f['order']['id']),terms=terms or self.f['terms'])

    def test_same_operation_replays_same_immutable_receipt(self):
        self.assertEqual(self.prepare_again(self.f['operation']),self.f['receipt'])
        self.assertEqual((PaymentIntent.objects.count(),ProviderBinding.objects.count(),ProviderAttempt.objects.count()),(1,1,1))
        self.assertEqual(self.f['transport'].requests,[])

    def test_same_identity_changed_receiver_and_second_attempt_rejected(self):
        with self.assertRaises(PaymentConflictError):self.prepare_again(self.f['operation'],ExternalPaymentTerms('10002','20001'))
        with self.assertRaises(PaymentConflictError):self.prepare_again()

    def test_missing_configuration_and_permission_denied(self):
        with self.assertRaises(PaymentValidationError):provider_service.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(self.f['order']['id']),terms=None)
        self.f['manager'].user_permissions.remove(Permission.objects.get(content_type__app_label='payments',codename='manage_provider'))
        self.f['manager'].groups.clear()
        with self.assertRaises(AccessDenied):self.dispatch()
        self.assertFalse(self.f['transport'].requests)

    def test_lost_effect_empty_search_and_explicit_recovery_never_resend(self):
        self.f['transport'].scenario='LOST'
        self.assertEqual(self.dispatch().outcome,CreateOutcome.UNKNOWN)
        self.f['transport'].enqueue(RestResponse(200,canonical({'data':[],'paging':{'total':'1','total_pages':'1','offset':'0','limit':'20'}}).encode()))
        self.assertEqual(self.lookup().outcome,LookupOutcome.NOT_OBSERVED)
        with self.assertRaises(PaymentConflictError):self.prepare_again()
        self.assertEqual(self.lookup().outcome,LookupOutcome.OBSERVED)
        with self.assertRaises(PaymentConflictError):self.dispatch()
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def test_request_rejection_does_not_unlock_an_economic_retry(self):
        self.f['transport'].scenario='REJECTED';self.assertEqual(self.dispatch().outcome,CreateOutcome.REJECTED)
        command=PaymentCommand.objects.get(pk=self.f['command']);self.assertEqual(command.state,'UNKNOWN')
        with self.assertRaises(PaymentConflictError):self.prepare_again()

    def test_capture_observation_does_not_apply_authoritative_funding_in_B(self):
        self.dispatch();value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value;self.lookup()
        attempt=ProviderAttempt.objects.get(pk=self.f['command']);self.assertEqual(attempt.knowledge,'CAPTURE_OBSERVED')
        funding=OrderFunding.objects.get(order_id=self.f['order']['id']);self.assertEqual((funding.state,str(funding.secured_ars)),('PENDING','0.00'))
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists());self.assertFalse(PaidReservationCommitment.objects.exists())
        with self.assertRaises(PaymentConflictError):self.prepare_again()

    def test_provider_resources_are_scoped_and_no_raw_sensitive_response_is_persisted(self):
        self.dispatch();value=captured_resource(self.f['transport']);value['payer']={'email':'never-store@example.invalid'};value['client_token']='fictional-do-not-persist';self.f['transport'].resources[value['id']]=value;self.lookup()
        self.assertEqual(ProviderResource.objects.count(),2)
        for row in ProviderObservation.objects.all():
            self.assertNotIn('never-store',str(row.snapshot));self.assertNotIn('client_token',str(row.snapshot))

    def test_terminal_unpaid_order_requires_explicit_new_operation(self):
        self.dispatch();row=next(iter(self.f['transport'].resources.values()));row.update(status='failed',status_detail='rejected')
        self.lookup()
        with self.assertRaises(PaymentConflictError):self.prepare_again()
        row.update(status='canceled',status_detail='canceled');self.lookup()
        second=self.prepare_again();self.assertNotEqual(second['result']['command_id'],str(self.f['command']))
        self.assertEqual(PaymentIntent.objects.count(),1);self.assertEqual(ProviderAttempt.objects.count(),2)
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def test_stale_pending_cannot_regress_capture_knowledge(self):
        self.dispatch();old=next(iter(self.f['transport'].resources.values())).copy();value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value;self.lookup()
        self.f['transport'].resources[value['id']]=old;self.lookup()
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'CAPTURE_OBSERVED')

    def test_recovery_does_not_need_guest_session(self):
        self.dispatch()
        with patch('django.utils.timezone.now',return_value=timezone.now()+timedelta(seconds=3601)):
            with self.assertRaises(AuthenticationRequired):guest_owner(principal=self.f['owner'])
            self.assertEqual(self.lookup().outcome,LookupOutcome.OBSERVED)
        self.assertTrue(PaymentAuditEntry.objects.filter(actor_id__startswith='integration:mercadopago:').exists())

    def test_audit_failure_rolls_back_provider_knowledge_but_preserves_effect(self):
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional audit failure')):
            with self.assertRaises(RuntimeError):self.dispatch()
        # Failure was at claim audit, so it happened before provider I/O.
        self.assertFalse(self.f['transport'].requests)
        self.assertEqual(PaymentCommand.objects.get(pk=self.f['command']).state,'QUEUED')
        self.dispatch()
        value=captured_resource(self.f['transport']);self.f['transport'].resources[value['id']]=value
        old_count=ProviderObservation.objects.count()
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional application gap')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.assertEqual(ProviderObservation.objects.count(),old_count)
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'PENDING')
        self.lookup();self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'CAPTURE_OBSERVED')

    def test_database_binding_payload_and_observation_immutability(self):
        self.dispatch();attempt=ProviderAttempt.objects.get(pk=self.f['command'])
        changes=[lambda:ProviderBinding.objects.update(receiver='999'),
                 lambda:ProviderAttempt.objects.update(request_body={}),
                 lambda:ProviderObservation.objects.update(snapshot={}),
                 lambda:ProviderResource.objects.update(external_id='OTHER'),
                 lambda:StoredTerms.objects.update(context={}),
                 lambda:OrderFunding.objects.update(state='COVERED',secured_ars=PaymentIntent.objects.get().amount_ars),
                 lambda:PaymentCommand.objects.filter(pk=attempt.pk).update(state='CAPTURED',revision=3)]
        for mutation in changes:
            with self.subTest(mutation=changes.index(mutation)),self.assertRaises(IntegrityError),transaction.atomic():mutation()

    def test_simulator_cannot_operate_an_external_intent_or_command(self):
        for action,value in [('attempt',{'intent_id':self.f['receipt']['result']['intent_id'],'scenario':'APPROVE'}),
                             ('dispatch',{'command_id':str(self.f['command'])})]:
            # The guest does not inherit provider or staff simulator authority.
            with self.subTest(action=action),self.assertRaises(AccessDenied):
                application.execute(principal=self.f['owner'],operation_id=uuid4(),action=action,value=value)
        self.assertEqual(PaymentCommand.objects.count(),1)

    def test_dispatch_delay_checks_original_deadline_before_io(self):
        attempt=ProviderAttempt.objects.get(pk=self.f['command'])
        with patch('django.utils.timezone.now',return_value=attempt.deadline-timedelta(seconds=179)):
            with self.assertRaises(PaymentConflictError):self.dispatch()
        self.assertFalse(self.f['transport'].requests)

    def test_database_external_command_requires_binding_and_no_fake_scenario(self):
        intent=PaymentIntent.objects.get()
        with self.assertRaises(IntegrityError),transaction.atomic():
            PaymentCommand.objects.create(intent=intent,kind='CHARGE',provider='SIMULATOR',scenario='APPROVE',amount_ars=intent.amount_ars)

    def test_duplicate_generation_cannot_duplicate_audit_or_rewrite_snapshot(self):
        self.dispatch();row=ProviderObservation.objects.get();before=PaymentEvent.objects.count()
        provider_service._record(self.f['command'],row.generation,row.result,row.snapshot['observation'],row.snapshot['reason'])
        self.assertEqual(ProviderObservation.objects.count(),1);self.assertEqual(PaymentEvent.objects.count(),before)
        with self.assertRaises(PaymentConflictError):
            provider_service._record(self.f['command'],row.generation,row.result,None,'contradictory')

    def test_malformed_observation_cannot_rebind_an_existing_external_resource(self):
        self.dispatch();original=next(iter(self.f['transport'].resources.values())).copy()
        from storefront.tests.fixtures import guest,quote
        from orders import customer
        from orders.contracts import OrderAction
        owner=guest();quoted=quote(owner,self.f['variants'][0])
        order=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),
            payload={'quote_id':quoted['id'],'channel':customer.CHANNEL,'method':'PICKUP'},payment_terms=self.f['terms'])['result']
        receipt=provider_service.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(order['id']),terms=self.f['terms'])
        command=UUID(receipt['result']['command_id']);other=ProviderAttempt.objects.get(pk=command)
        original['external_reference']=other.external_reference
        transport=FakeRestTransport(self.f['terms']);transport.enqueue(RestResponse(201,canonical(original).encode()))
        provider_service.dispatch(principal=self.f['manager'],command_id=command,port=MercadoPagoOrders(transport=transport))
        self.assertEqual(ProviderAttempt.objects.get(pk=command).knowledge,'REVIEW')
        self.assertEqual(ProviderResource.objects.filter(kind='ORDER').count(),1)

    def _contradictory_unpaid_after_observed_money(self, partial):
        self.dispatch()
        pending=deepcopy(next(iter(self.f['transport'].resources.values())))
        captured=captured_resource(self.f['transport'])
        if partial:
            captured.update(status='processing',status_detail='in_process',total_paid_amount='0.01')
            captured['transactions']['payments'][0].update(status='processing',status_detail='in_process',paid_amount='0.01')
        self.f['transport'].resources[captured['id']]=captured;self.lookup()
        pending.update(status='canceled',status_detail='canceled')
        self.f['transport'].resources[pending['id']]=pending
        self.lookup();self.lookup()
        with self.assertRaises(PaymentConflictError):self.prepare_again()
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
        self.assertEqual(PaymentCommand.objects.count(),1)
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)
        # Even a damaged derived projection cannot replace immutable money history.
        with transaction.atomic():
            ProviderAttempt.objects.filter(pk=self.f['command']).update(knowledge='CLOSED_UNPAID')
            command=PaymentCommand.objects.get(pk=self.f['command'])
            command.state='REJECTED';command.revision+=1;command.save(update_fields=['state','revision'])
        with self.assertRaises(PaymentConflictError):self.prepare_again()

    def test_capture_then_repeated_unpaid_observations_cannot_allow_new_attempt(self):
        self._contradictory_unpaid_after_observed_money(False)

    def test_partial_paid_then_unpaid_observations_cannot_allow_new_attempt(self):
        self._contradictory_unpaid_after_observed_money(True)

    def test_stale_positive_paid_observation_blocks_successor_despite_closed_projection(self):
        self.dispatch()
        attempt=ProviderAttempt.objects.get(pk=self.f['command'])
        from payments.providers.mercadopago import normalize
        captured=normalize(captured_resource(self.f['transport']),provider_service._context(attempt))
        # An older read is in flight while a newer read reports a closed order.
        attempt.generation+=1;attempt.save(update_fields=['generation'])
        older_generation=attempt.generation
        row=next(iter(self.f['transport'].resources.values()))
        row.update(status='canceled',status_detail='canceled');self.lookup()
        self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'CLOSED_UNPAID')
        provider_service._record(self.f['command'],older_generation,LookupOutcome.OBSERVED.value,captured,'')
        self.assertFalse(ProviderObservation.objects.get(attempt=attempt,generation=older_generation).applied_to_knowledge)
        with self.assertRaises(PaymentConflictError):self.prepare_again()
        self.assertEqual(PaymentCommand.objects.count(),1)
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def _successor_before_late_paid_history(self):
        self.dispatch();old=ProviderAttempt.objects.get(pk=self.f['command'])
        from payments.providers.mercadopago import normalize
        captured=normalize(captured_resource(self.f['transport']),provider_service._context(old))
        old.generation+=1;old.save(update_fields=['generation'])
        row=next(iter(self.f['transport'].resources.values()))
        row.update(status='canceled',status_detail='canceled');self.lookup()
        second=UUID(self.prepare_again()['result']['command_id'])
        return second,old.generation,captured

    def test_paid_history_arriving_after_prepare_blocks_dispatch(self):
        second,generation,captured=self._successor_before_late_paid_history()
        provider_service._record(self.f['command'],generation,LookupOutcome.OBSERVED.value,captured,'')
        with self.assertRaises(PaymentConflictError):
            provider_service.dispatch(principal=self.f['manager'],command_id=second,port=self.f['port'])
        self.assertEqual(PaymentCommand.objects.get(pk=second).state,'QUEUED')
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def test_paid_history_arriving_after_claim_blocks_provider_io(self):
        second,generation,captured=self._successor_before_late_paid_history()
        latest=provider_service._latest_send
        def arrival(attempt):
            latest(attempt)
            if not connection.in_atomic_block:
                provider_service._record(self.f['command'],generation,LookupOutcome.OBSERVED.value,captured,'')
        with patch.object(provider_service,'_latest_send',side_effect=arrival):
            with self.assertRaises(PaymentConflictError):
                provider_service.dispatch(principal=self.f['manager'],command_id=second,port=self.f['port'])
        self.assertEqual(PaymentCommand.objects.get(pk=second).state,'DISPATCHING')
        with self.assertRaises(PaymentConflictError):self.prepare_again()
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)


class ResourceConflictReviewTests(TransactionTestCase):
    def setUp(self):self.f=prepared()
    def dispatch(self):return provider_service.dispatch(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
    def lookup(self):return provider_service.lookup(principal=self.f['manager'],command_id=self.f['command'],port=self.f['port'])
    def prepare_again(self):return provider_service.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(self.f['order']['id']),terms=self.f['terms'])

    def conflict_value(self, positive=True):
        from storefront.tests.fixtures import guest,quote
        from orders import customer
        from orders.contracts import OrderAction
        owner=guest();q=quote(owner,self.f['variants'][0])
        other=customer.execute(principal=owner,action=OrderAction.CREATE,operation_id=uuid4(),
            payload={'quote_id':q['id'],'channel':customer.CHANNEL,'method':'PICKUP'},payment_terms=self.f['terms'])['result']
        receipt=provider_service.prepare(principal=self.f['manager'],operation_id=uuid4(),order_id=UUID(other['id']),terms=self.f['terms'])
        foreign=ProviderResource.objects.create(attempt_id=UUID(receipt['result']['command_id']),provider='MERCADO_PAGO',mode='SANDBOX',
            receiver=self.f['terms'].receiver,kind='PAYMENT',external_id='PAY'+uuid4().hex)
        self.dispatch();pending=deepcopy(next(iter(self.f['transport'].resources.values())));value=captured_resource(self.f['transport'])
        value['transactions']['payments'][0]['id']=foreign.external_id
        value['payer']={'email':'never-store-conflict@example.invalid'};value['client_token']='fictional-never-store-conflict'
        if not positive:
            value.update(status='created',status_detail='created',total_paid_amount='0.00')
            value['transactions']['payments'][0].update(status='failed',status_detail='rejected',paid_amount='0.00')
        return foreign,pending,value

    def test_positive_conflict_preserves_sanitized_economic_input_and_owner(self):
        foreign,pending,value=self.conflict_value();owner=foreign.attempt_id
        self.f['transport'].resources[value['id']]=value;result=self.lookup()
        row=ProviderObservation.objects.filter(attempt_id=self.f['command']).order_by('-generation').first()
        self.assertEqual(row.snapshot['observation'],result.observation)
        self.assertEqual(row.snapshot['observation']['paid_ars'],value['total_paid_amount'])
        self.assertEqual(row.snapshot['reason'],result.reason);self.assertTrue(row.snapshot['resource_identity_conflict'])
        self.assertNotIn('never-store-conflict',str(row.snapshot));self.assertNotIn('client_token',str(row.snapshot))
        foreign.refresh_from_db();self.assertEqual(foreign.attempt_id,owner)
        self.assertFalse(ProviderResource.objects.filter(attempt_id=self.f['command'],kind='PAYMENT').exists())
        event=PaymentEvent.objects.get(command_id=self.f['command'],action='provider.observed',details__generation=str(row.generation))
        self.assertEqual(event.details['reason'],'RESOURCE_IDENTITY_CONFLICT')
        self.assertEqual(PaymentAuditEntry.objects.get(event_id=event.pk).actor_id,event.actor_id)
        self.assertTrue(event.actor_id.startswith('integration:mercadopago:'))
        funding=OrderFunding.objects.get(order_id=self.f['order']['id'])
        self.assertEqual((funding.state,str(funding.secured_ars)),('PENDING','0.00'))
        self.assertFalse(PaidReservationCommitment.objects.exists())
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def _unpaid_after_conflict(self,positive):
        foreign,pending,value=self.conflict_value(positive);owner=foreign.attempt_id
        self.f['transport'].resources[value['id']]=value;self.lookup()
        pending.update(status='canceled',status_detail='canceled');self.f['transport'].resources[pending['id']]=pending
        for _ in range(3):
            self.lookup()
            self.assertEqual(ProviderAttempt.objects.get(pk=self.f['command']).knowledge,'REVIEW')
            with self.assertRaises(PaymentConflictError):self.prepare_again()
        foreign.refresh_from_db();self.assertEqual(foreign.attempt_id,owner)
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def test_paid_conflict_survives_one_and_multiple_unpaid_reads(self):self._unpaid_after_conflict(True)
    def test_zero_paid_identity_conflict_also_requires_explicit_resolution(self):self._unpaid_after_conflict(False)

    def test_exact_conflict_replay_keeps_original_input_without_duplicate_audit(self):
        foreign,pending,value=self.conflict_value();self.f['transport'].resources[value['id']]=value;result=self.lookup()
        row=ProviderObservation.objects.filter(attempt_id=self.f['command']).order_by('-generation').first();snapshot=deepcopy(row.snapshot)
        before=(ProviderObservation.objects.count(),PaymentEvent.objects.count(),PaymentAuditEntry.objects.count(),ProviderResource.objects.count())
        for _ in range(2):provider_service._record(self.f['command'],row.generation,result.outcome.value,result.observation,result.reason)
        self.assertEqual(before,(ProviderObservation.objects.count(),PaymentEvent.objects.count(),PaymentAuditEntry.objects.count(),ProviderResource.objects.count()))
        row.refresh_from_db();self.assertEqual(row.snapshot,snapshot)
        with self.assertRaises(PaymentConflictError):provider_service._record(self.f['command'],row.generation,result.outcome.value,result.observation,'changed-input')
        self.assertEqual(PaymentAuditEntry.objects.count(),before[2])

    def _successor_before_conflict(self):
        from payments.providers.mercadopago import normalize
        foreign,pending,value=self.conflict_value(False)
        old=ProviderAttempt.objects.get(pk=self.f['command']);normalized=normalize(value,provider_service._context(old))
        old.generation+=1;old.save(update_fields=['generation'])
        pending.update(status='canceled',status_detail='canceled');self.f['transport'].resources[pending['id']]=pending;self.lookup()
        second=UUID(self.prepare_again()['result']['command_id'])
        return second,old.generation,normalized,foreign

    def test_stale_zero_paid_conflict_blocks_an_already_prepared_successor(self):
        second,generation,observation,foreign=self._successor_before_conflict()
        provider_service._record(self.f['command'],generation,LookupOutcome.OBSERVED.value,observation,'')
        row=ProviderObservation.objects.get(attempt_id=self.f['command'],generation=generation)
        self.assertFalse(row.applied_to_knowledge);self.assertTrue(row.snapshot['resource_identity_conflict'])
        with self.assertRaises(PaymentConflictError):provider_service.dispatch(principal=self.f['manager'],command_id=second,port=self.f['port'])
        self.assertEqual(PaymentCommand.objects.get(pk=second).state,'QUEUED')
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)
        foreign.refresh_from_db();self.assertNotEqual(foreign.attempt_id,self.f['command'])

    def test_late_conflict_after_successor_claim_blocks_io_and_keeps_identity(self):
        second,generation,observation,foreign=self._successor_before_conflict();latest=provider_service._latest_send
        before=ProviderAttempt.objects.get(pk=second)
        def arrival(attempt):
            latest(attempt)
            if not connection.in_atomic_block:provider_service._record(self.f['command'],generation,LookupOutcome.OBSERVED.value,observation,'')
        with patch.object(provider_service,'_latest_send',side_effect=arrival):
            with self.assertRaises(PaymentConflictError):provider_service.dispatch(principal=self.f['manager'],command_id=second,port=self.f['port'])
        after=ProviderAttempt.objects.get(pk=second)
        self.assertEqual((after.pk,after.idempotency_key,after.request_sha256),(before.pk,before.idempotency_key,before.request_sha256))
        self.assertEqual(PaymentCommand.objects.get(pk=second).state,'DISPATCHING')
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)

    def test_conflict_evidence_and_audit_rollback_and_recovery_are_atomic(self):
        foreign,pending,value=self.conflict_value();self.f['transport'].resources[value['id']]=value
        before=(ProviderObservation.objects.count(),PaymentEvent.objects.count(),PaymentAuditEntry.objects.count())
        with patch('audit.application.record_payment_event',side_effect=RuntimeError('fictional conflict audit failure')):
            with self.assertRaises(RuntimeError):self.lookup()
        self.assertEqual(before,(ProviderObservation.objects.count(),PaymentEvent.objects.count(),PaymentAuditEntry.objects.count()))
        self.lookup();row=ProviderObservation.objects.filter(attempt_id=self.f['command']).order_by('-generation').first()
        self.assertTrue(row.snapshot['resource_identity_conflict']);self.assertEqual(row.snapshot['observation']['paid_ars'],value['total_paid_amount'])
        # Both distinct GET generations are now durable, including the one
        # whose business projection rolled back. Each is audited exactly once.
        from payments.models import ProviderFetch
        self.assertEqual(ProviderFetch.objects.filter(attempt_id=self.f['command'],job__isnull=True).count(),2)
        self.assertEqual(PaymentAuditEntry.objects.count(),before[2]+2)
        self.assertEqual(ProviderObservation.objects.filter(attempt_id=self.f['command']).count(),before[0]+2)
        counts=(ProviderObservation.objects.count(),PaymentAuditEntry.objects.count())
        from payments import provider_reconciliation
        with transaction.atomic():provider_reconciliation._journal_observations(ProviderAttempt.objects.get(pk=self.f['command']))
        self.assertEqual(counts,(ProviderObservation.objects.count(),PaymentAuditEntry.objects.count()))
        self.assertEqual(sum(r.method=='POST' for r in self.f['transport'].requests),1)
