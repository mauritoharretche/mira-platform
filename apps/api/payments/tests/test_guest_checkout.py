"""PAY-03D exercises real native PostgreSQL, the fake port, and C's journal."""
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch
from uuid import UUID, uuid4
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from identity.contracts import AccessDenied, AuthenticationRequired
from identity.guests import invalidate_guest
from orders import customer
from orders.contracts import OrderNotFoundError
from orders.models import OrderFunding
from payments import guest_checkout as checkout, checkout_contracts as contract, provider_service, provider_reconciliation as worker
from payments.contracts import PaymentConflictError
from payments.models import PaymentCommand, PaymentOperation, ProviderApplication, ProviderFetch
from payments.provider_intake import receive
from payments.tests.provider_fixtures import prepared, captured_resource
from payments.tests.test_provider_reconciliation import notice
from payments.webhook_auth import WebhookContext
from storefront.tests.fixtures import guest, create, quote
from audit.models import PaymentAuditEntry
from inventory.models import PaidReservationCommitment, StockMovement


@override_settings(STOREFRONT_PROVIDER_CHECKOUT_ENABLED=True)
class GuestCheckoutTests(TransactionTestCase):
    def setUp(self):
        self.f = prepared(accept=False)
        self.request = dict(principal=self.f['owner'], order_id=UUID(self.f['order']['id']),
            operation_id=uuid4(), expected_version='1')
        self.port_patch = patch.object(contract, 'port', return_value=self.f['port'])
        self.port_patch.start(); self.addCleanup(self.port_patch.stop)

    def start(self, **changes):
        return checkout.start(**(self.request | changes))

    def reconcile(self):
        resource = captured_resource(self.f['transport'])
        self.f['transport'].resources[resource['id']] = resource
        context = WebhookContext(self.f['terms'], 'fictional-webhook-test-material-2026')
        receive(**notice(context, resource=resource['id'], reference=resource['external_reference']))
        return worker.run_once(context=context, port=self.f['port'])

    def test_first_acceptance_replay_and_queries_never_resubmit(self):
        result = self.start(); self.assertEqual(result['projection']['state'], 'PENDING')
        audit = PaymentAuditEntry.objects.count()
        self.assertEqual(self.start()['receipt'], result['receipt'])
        self.assertEqual(checkout.recover(principal=self.f['owner'], operation_id=self.request['operation_id'])['receipt'], result['receipt'])
        self.assertEqual(len(self.f['transport'].requests), 1)
        self.assertEqual(PaymentAuditEntry.objects.count(), audit)
        self.assertEqual(PaymentCommand.objects.count(), 1)
        self.assertNotIn('terms', result['receipt']); self.assertNotIn('actor_id', result['receipt'])
        self.assertEqual(result['receipt']['checkout_path'], '/tienda/checkout-ficticio/'+str(self.request['operation_id']))

    def test_owner_version_mode_and_staff_authority_are_not_borrowed(self):
        with self.assertRaises(OrderNotFoundError): self.start(principal=guest())
        with self.assertRaises(PaymentConflictError): self.start(expected_version='2')
        with self.assertRaises(AccessDenied): self.start(principal=self.f['manager'])
        self.assertFalse(PaymentOperation.objects.exists())
        legacy = create(self.f['owner'], quote(self.f['owner'], self.f['variants'][0], '1', 'EACH'))['result']
        with self.assertRaises(PaymentConflictError): self.start(order_id=UUID(legacy['id']))
        self.assertFalse(self.f['transport'].requests)

    def test_receipt_reuse_with_changed_version_and_new_attempt_are_rejected(self):
        self.start()
        with self.assertRaises(PaymentConflictError): self.start(expected_version='2')
        with self.assertRaises(PaymentConflictError): self.start(operation_id=uuid4(), expected_version='2')
        self.assertEqual(len(self.f['transport'].requests), 1)

    def test_lost_response_retains_one_identity_and_does_not_resend(self):
        self.f['transport'].scenario = 'LOST'
        response = self.start(); self.assertEqual(response['projection']['state'], 'UNCERTAIN')
        self.start()
        self.assertEqual(len(self.f['transport'].requests), 1)
        self.assertEqual(len(self.f['transport'].resources), 1)

    def test_interrupt_after_acceptance_preserves_receipt_without_auto_resume(self):
        with patch.object(provider_service, 'dispatch', side_effect=RuntimeError('fictional interruption')):
            with self.assertRaises(RuntimeError): self.start()
        result = self.start()
        self.assertEqual(result['projection']['state'], 'UNCERTAIN')
        self.assertEqual(PaymentCommand.objects.get().state, 'QUEUED')
        self.assertFalse(self.f['transport'].requests)

    def test_cancel_before_claim_does_not_send(self):
        original = provider_service.dispatch
        def cancel_then_dispatch(**kwargs):
            from orders.contracts import OrderAction
            from storefront.tests.fixtures import customer_staff
            cancelled = customer.execute(principal=customer_staff(), action=OrderAction.CANCEL, operation_id=uuid4(),
                payload={'order_id':self.f['order']['id'], 'expected_version':'2', 'reason':'Fictional cancellation'})
            self.assertEqual(cancelled['outcome'], 'COMMITTED')
            self.assertEqual(cancelled['result']['state'], 'CANCELLED')
            return original(**kwargs)
        with patch.object(provider_service, 'dispatch', side_effect=cancel_then_dispatch):
            with self.assertRaises(PaymentConflictError): self.start()
        self.assertFalse(self.f['transport'].requests)

    def test_new_session_cannot_read_old_operation(self):
        self.start()
        with self.assertRaises(OrderNotFoundError): checkout.recover(principal=guest(), operation_id=self.request['operation_id'])
        invalidate_guest(principal=self.f['owner'])
        with self.assertRaises(AuthenticationRequired): checkout.recover(principal=self.f['owner'], operation_id=self.request['operation_id'])
        # Internal reconciliation is deliberately independent of guest lifetime.
        self.assertEqual(self.reconcile(), 'DONE')
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')

    def test_capture_requires_c_proof_and_preserves_inventory(self):
        before = StockMovement.objects.count(); self.start()
        self.assertEqual(self.reconcile(), 'DONE')
        result = checkout.projection(principal=self.f['owner'], order_id=self.request['order_id'])
        self.assertEqual(result['state'], 'CREDITED')
        self.assertEqual(PaidReservationCommitment.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(ProviderApplication.objects.filter(kind='APPLIED').count(), 1)

    def test_old_covered_projection_cannot_hide_audit_pending_contradiction(self):
        self.start(); self.reconcile()
        resource = deepcopy(next(iter(self.f['transport'].resources.values())))
        resource.update(status='canceled', status_detail='canceled', total_paid_amount='0.00', transactions={'payments':[]})
        self.f['transport'].resources[resource['id']] = resource
        with patch('orders.provider.block_reconciled_funding', side_effect=RuntimeError('fictional audit unavailable')):
            with self.assertRaises(RuntimeError): provider_service.lookup(principal=self.f['manager'], command_id=PaymentCommand.objects.get().pk, port=self.f['port'])
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')
        count = ProviderFetch.objects.count()
        self.assertEqual(checkout.projection(principal=self.f['owner'], order_id=self.request['order_id'])['state'], 'REQUIRES_REVIEW')
        self.assertEqual(ProviderFetch.objects.count(), count)  # GET did not repair or fetch.

    def test_disabled_start_but_existing_recovery_remains_available(self):
        self.start()
        with override_settings(STOREFRONT_PROVIDER_CHECKOUT_ENABLED=False):
            with self.assertRaises(AccessDenied): self.start()
            self.assertTrue(checkout.recover(principal=self.f['owner'], operation_id=self.request['operation_id'])['receipt']['accepted'])

    def test_deadline_does_not_allow_post_or_invent_payment(self):
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(seconds=800)):
            with self.assertRaises(PaymentConflictError): self.start()
        self.assertFalse(self.f['transport'].requests)


    def test_staff_lookup_and_general_permission_checks_reject_guest_delegation(self):
        from identity.integrations import GuestCheckoutAuthority
        from identity.application import require_capability
        from identity.contracts import Capability
        authority=GuestCheckoutAuthority(self.f['owner'],self.request['order_id'])
        with self.assertRaises(AuthenticationRequired): require_capability(principal=authority,capability=Capability.PAY_PROVIDER)
        with self.assertRaises(AuthenticationRequired): provider_service.prepare(principal=authority,operation_id=uuid4(),order_id=self.request['order_id'],terms=self.f['terms'])
        self.assertFalse(PaymentOperation.objects.exists())
        self.assertFalse(self.f['transport'].requests)
        self.start()
        with self.assertRaises(AuthenticationRequired): provider_service.lookup(principal=authority,command_id=PaymentCommand.objects.get().pk,port=self.f['port'])

    def test_expiration_during_io_preserves_evidence_without_client_authority(self):
        original=self.f['port'].create
        def expire_after_send(*args,**kwargs):
            outcome=original(*args,**kwargs)
            invalidate_guest(principal=self.f['owner'])
            return outcome
        with patch.object(self.f['port'],'create',side_effect=expire_after_send):
            with self.assertRaises(AuthenticationRequired): self.start()
        from payments.models import ProviderObservation
        self.assertEqual(ProviderObservation.objects.count(),1)
        self.assertEqual(PaymentCommand.objects.get().state,'PENDING')
        self.assertEqual(self.reconcile(),'DONE')
        self.assertEqual(OrderFunding.objects.get().state,'COVERED')


    def test_disabled_projection_cannot_offer_a_new_start(self):
        with override_settings(STOREFRONT_PROVIDER_CHECKOUT_ENABLED=False):
            result=checkout.projection(principal=self.f['owner'],order_id=self.request['order_id'])
            self.assertFalse(result['can_start'])
        self.assertFalse(PaymentOperation.objects.exists())
        self.assertFalse(self.f['transport'].requests)

    def test_known_financial_conflict_survives_cancelled_presentation(self):
        from orders.contracts import OrderAction
        from storefront.tests.fixtures import customer_staff
        from payments.models import ProviderObservation,ProviderAttempt
        self.start()
        attempt=ProviderAttempt.objects.get()
        ProviderObservation.objects.create(attempt=attempt,generation=2,result='UNVERIFIABLE',
            snapshot={'resource_identity_conflict':True,'observation':None},applied_to_knowledge=False)
        cancelled=customer.execute(principal=customer_staff(),action=OrderAction.CANCEL,operation_id=uuid4(),
            payload={'order_id':self.f['order']['id'],'expected_version':'2','reason':'Fictional cancellation with review pending'})
        self.assertEqual(cancelled['outcome'],'COMMITTED')
        result=checkout.projection(principal=self.f['owner'],order_id=self.request['order_id'])
        self.assertEqual(result['order_state'],'CANCELLED')
        self.assertEqual(result['state'],'REQUIRES_REVIEW')
        self.assertFalse(result['can_start'])
