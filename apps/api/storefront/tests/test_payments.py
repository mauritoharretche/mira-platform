"""Native PostgreSQL only. Simulator effects must commit outside the Orders transaction."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone

from audit.models import PaymentAuditEntry
from identity.contracts import AccessDenied
from inventory.models import StockMovement
from orders import customer
from orders.contracts import OrderNotFoundError
from orders.models import Order, OrderFunding
from payments import application as engine, simulator
from payments.contracts import PaymentConflictError
from payments.models import PaymentIntent, PaymentCommand, PaymentOperation, PaymentEvent, SimulatorResource, InboxEvidence
from payments.storefront import pay
from pos.models import FinancialOperation, Sale
from .fixtures import command, create, customer_staff, guest, prepare_storefront, quote


class WebPaymentTests(TransactionTestCase):
    def setUp(self):
        _, _, _, variants, _ = prepare_storefront()
        self.owner = guest()
        self.staff = customer_staff()
        self.created = create(self.owner, quote(self.owner, variants[1], '250', 'G'))['result']
        self.key = UUID(self.created['id'])
        self.request = dict(principal=self.owner, order_id=self.key, operation_id=uuid4(),
                            expected_version=self.created['version'])

    def test_amount_identity_retry_and_no_pos_or_consumption(self):
        self.assertEqual(self.created['web_payment'], 'REQUIRED')
        with patch.object(simulator, 'submit', wraps=simulator.submit) as submit:
            receipt = pay(**self.request)
            self.assertEqual(receipt['outcome'], 'ACCEPTED')
            self.assertEqual(pay(**self.request), receipt)
            self.assertEqual(pay(**self.request, recover=True), receipt)
            submit.assert_called_once()
        self.assertEqual(set(receipt), {'order_id', 'operation_id', 'expected_version', 'outcome', 'provenance'})
        self.assertEqual(OrderFunding.objects.get(order_id=self.key).secured_ars, Decimal('25.00'))
        self.assertEqual(customer.read_order(principal=self.owner, order_id=self.key)['web_payment'], 'COVERED')
        self.assertEqual(PaymentCommand.objects.get().state, 'CAPTURED')
        self.assertEqual(InboxEvidence.objects.filter(applied=True).count(), 1)
        self.assertEqual(PaymentAuditEntry.objects.count(), 5)
        self.assertFalse(FinancialOperation.objects.exists())
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        with self.assertRaises(PaymentConflictError):
            pay(**{**self.request, 'expected_version': '2'})

    def test_foreign_owner_operator_stale_and_absent_recovery(self):
        with self.assertRaises(OrderNotFoundError):
            pay(**{**self.request, 'principal': guest()})
        with self.assertRaises(AccessDenied):
            pay(**{**self.request, 'principal': self.staff})
        with self.assertRaises(PaymentConflictError):
            pay(**self.request, recover=True)
        stale = {**self.request, 'expected_version': '2'}
        self.assertEqual(pay(**stale)['outcome'], 'REJECTED')
        self.assertEqual(pay(**stale, recover=True)['outcome'], 'REJECTED')
        self.assertFalse(PaymentIntent.objects.exists())
        self.assertFalse(SimulatorResource.objects.exists())

    def test_lost_effect_recovered_by_query_without_second_submit(self):
        with patch.object(simulator, 'read', return_value=None):
            pay(**self.request)
        self.assertEqual(PaymentCommand.objects.get().state, 'UNKNOWN')
        self.assertEqual(OrderFunding.objects.get().state, 'PENDING')
        with patch.object(simulator, 'submit', side_effect=AssertionError('Resubmission')):
            pay(**self.request, recover=True)
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')
        self.assertEqual(SimulatorResource.objects.count(), 1)

    def test_expired_reservation_and_late_evidence(self):
        with patch.object(simulator, 'read', return_value=None):
            pay(**self.request)
        with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(seconds=901)):
            pay(**self.request, recover=True)
            self.assertEqual(customer.read_order(principal=self.owner, order_id=self.key)['effective_state'], 'EXPIRED')
        self.assertEqual(OrderFunding.objects.get().state, 'EXCEPTION')
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_cancel_before_capture_application(self):
        with patch.object(simulator, 'read', return_value=None):
            pay(**self.request)
        current = customer.read_order(principal=self.staff, order_id=self.key)
        result = command(self.staff, 'cancel', {'order_id': current['id'],
            'expected_version': current['version'], 'reason': 'Fictional cancellation during payment'})
        self.assertEqual(result['outcome'], 'COMMITTED')
        pay(**self.request, recover=True)
        self.assertEqual(Order.objects.get(pk=self.key).state, 'CANCELLED')
        self.assertEqual(OrderFunding.objects.get().state, 'EXCEPTION')
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    @override_settings(ALLOWED_HOSTS=['testserver'], STOREFRONT_PUBLIC_ORIGIN='http://127.0.0.1:3000',
                       CSRF_TRUSTED_ORIGINS=['http://127.0.0.1:3000'], SESSION_COOKIE_SECURE=False)
    def test_guest_http_contract_csrf_and_server_total(self):
        client = Client(enforce_csrf_checks=True)
        client.cookies['mira_storefront_guest'] = self.owner.token
        token = client.get('/api/v1/storefront/csrf').json()['csrf_token']
        url = f'/api/v1/storefront/orders/{self.key}/payment'
        def submit(payload, csrf=token):
            return client.post(url, {'operation_id': str(self.request['operation_id']), 'payload': payload},
                content_type='application/json', HTTP_ORIGIN='http://127.0.0.1:3000', HTTP_X_CSRFTOKEN=csrf)
        body = {'action': 'pay', 'expected_version': '1'}
        self.assertEqual(submit(body, '').status_code, 403)
        for key in ('amount_ars', 'state', 'owner_id', 'scenario', 'currency'):
            self.assertEqual(submit({**body, key: 'unexpected'}).status_code, 400)
        self.assertFalse(PaymentIntent.objects.exists())
        response = submit(body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response.json()['outcome'], 'ACCEPTED')
        self.assertEqual(submit({**body, 'action': 'recover'}).json(), response.json())
        self.assertEqual(PaymentCommand.objects.count(), 1)

    def test_atomic_claim_audit_failure_rolls_back_all_local_effects(self):
        with patch.object(engine.audit, 'record_payment_event', side_effect=RuntimeError('Fictional audit failure')):
            with self.assertRaises(RuntimeError): pay(**self.request)
        for model in (PaymentIntent, PaymentCommand, PaymentOperation, PaymentEvent, OrderFunding, SimulatorResource):
            self.assertFalse(model.objects.exists(), model.__name__)

    def test_crash_after_claim_absence_is_unknown_not_permission_to_resend(self):
        with patch.object(simulator, 'submit', side_effect=RuntimeError('Fictional interruption')):
            with self.assertRaises(RuntimeError): pay(**self.request)
        self.assertEqual(PaymentCommand.objects.get().state, 'DISPATCHING')
        with self.assertRaises(PaymentConflictError): pay(**self.request, recover=True)
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(seconds=31)):
            with patch.object(simulator, 'submit', side_effect=AssertionError('Never submit again')):
                pay(**self.request, recover=True)
        self.assertEqual(OrderFunding.objects.get().state, 'PENDING')
        self.assertFalse(SimulatorResource.objects.exists())
        self.assertEqual(pay(**{**self.request, 'operation_id': uuid4(), 'expected_version': '2'})['outcome'], 'REJECTED')
        self.assertEqual(PaymentCommand.objects.count(), 1)

    def test_effect_survives_publication_failure_and_recovers_once(self):
        with patch.object(engine, '_publish', side_effect=RuntimeError('Fictional publication interruption')):
            with self.assertRaises(RuntimeError): pay(**self.request)
        self.assertEqual(SimulatorResource.objects.count(), 1)
        self.assertFalse(InboxEvidence.objects.exists())
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(seconds=31)):
            with patch.object(simulator, 'submit', side_effect=AssertionError('Never submit again')):
                pay(**self.request, recover=True)
                pay(**self.request, recover=True)
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')
        self.assertEqual(InboxEvidence.objects.filter(applied=True).count(), 1)
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())

    def test_inbox_survives_apply_audit_failure_without_partial_funding(self):
        original = engine.audit.record_payment_event
        def fail_apply(**kwargs):
            if kwargs['action'] == 'evidence.applied': raise RuntimeError('Fictional apply audit failure')
            return original(**kwargs)
        with patch.object(engine.audit, 'record_payment_event', side_effect=fail_apply):
            with self.assertRaises(RuntimeError): pay(**self.request)
        self.assertEqual(InboxEvidence.objects.get().applied, False)
        self.assertEqual(PaymentCommand.objects.get().state, 'DISPATCHING')
        self.assertEqual(OrderFunding.objects.get().state, 'PENDING')
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(seconds=31)):
            pay(**self.request, recover=True)
        self.assertTrue(InboxEvidence.objects.get().applied)
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())

    def test_interrupted_remote_effect_is_recovered_by_read_only(self):
        original = simulator.submit
        def interrupted(**kwargs): return original(**{**kwargs, 'scenario': 'INTERRUPTED'})
        with patch.object(simulator, 'submit', side_effect=interrupted): pay(**self.request)
        self.assertEqual(PaymentCommand.objects.get().state, 'UNKNOWN')
        with patch.object(simulator, 'submit', side_effect=AssertionError('No second submit')):
            pay(**self.request, recover=True)
        self.assertEqual(PaymentCommand.objects.get().state, 'CAPTURED')
        self.assertEqual(SimulatorResource.objects.count(), 1)

    def test_duplicate_out_of_order_evidence_cannot_regress_confirmed_funding(self):
        from identity.application import require_capability
        from identity.contracts import Capability
        original = simulator.submit
        def pending(**kwargs): return original(**{**kwargs, 'scenario': 'PENDING'})
        with patch.object(simulator, 'submit', side_effect=pending): pay(**self.request)
        row = PaymentCommand.objects.get()
        old = simulator.read(row.pk)
        simulator.advance(row.pk, 'CAPTURED')
        pay(**self.request, recover=True)
        actor = require_capability(principal=self.owner, capability=Capability.WEB_PAY)
        stale_id = uuid4()
        engine._publish(actor, row, old, stale_id, old['revision'])
        engine._apply(self.owner, stale_id, authority=Capability.WEB_PAY)
        count = PaymentEvent.objects.count()
        engine._apply(self.owner, stale_id, authority=Capability.WEB_PAY)
        self.assertEqual(PaymentEvent.objects.count(), count)
        row.refresh_from_db()
        self.assertEqual((row.state, row.revision), ('CAPTURED', 2))
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())

    def test_rotated_and_expired_sessions_cannot_recover_other_identity(self):
        from identity.guests import rotate_guest
        from identity.contracts import AuthenticationRequired
        with patch.object(simulator, 'read', return_value=None): pay(**self.request)
        replacement, _ = rotate_guest(principal=self.owner)
        with self.assertRaises(AuthenticationRequired): pay(**self.request, recover=True)
        with patch('django.utils.timezone.now', return_value=timezone.now()+timedelta(seconds=3601)):
            with self.assertRaises(AuthenticationRequired):
                pay(**{**self.request, 'principal': replacement}, recover=True)
        with patch.object(simulator, 'submit', side_effect=AssertionError('No new charge')):
            pay(**{**self.request, 'principal': replacement}, recover=True)
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')

    @override_settings(ALLOWED_HOSTS=['testserver'], STOREFRONT_PUBLIC_ORIGIN='http://127.0.0.1:3000',
                       CSRF_TRUSTED_ORIGINS=['http://127.0.0.1:3000'], SESSION_COOKIE_SECURE=False)
    def test_authorization_precedes_payload_and_query_validation(self):
        client = Client(enforce_csrf_checks=True)
        token = client.get('/api/v1/storefront/csrf').json()['csrf_token']
        response = client.post(f'/api/v1/storefront/orders/{self.key}/payment?unexpected=1', {},
            content_type='application/json', HTTP_ORIGIN='http://127.0.0.1:3000', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(PaymentOperation.objects.exists())

    def test_pending_dispatch_does_not_hold_inventory_gate_during_remote_effect(self):
        from queue import Queue
        from threading import Event, Thread
        from django.db import close_old_connections
        entered, release = Event(), Event()
        result = Queue()
        original = simulator.submit
        def held(**kwargs):
            entered.set()
            if not release.wait(10): raise AssertionError('Concurrent cancellation could not progress')
            return original(**kwargs)
        def dispatch():
            close_old_connections()
            try: result.put(('result', pay(**self.request)))
            except BaseException as e: result.put(('error', type(e).__name__))
            finally: close_old_connections()
        with patch.object(simulator, 'submit', side_effect=held):
            thread = Thread(target=dispatch); thread.start()
            try:
                self.assertTrue(entered.wait(10))
                current = customer.read_order(principal=self.staff, order_id=self.key)
                cancelled = command(self.staff, 'cancel', {'order_id': current['id'],
                    'expected_version': current['version'], 'reason': 'Fictional concurrent cancellation'})
                self.assertEqual(cancelled['outcome'], 'COMMITTED')
            finally:
                release.set(); thread.join(15)
            self.assertFalse(thread.is_alive())
        status, value = result.get_nowait()
        self.assertEqual(status, 'result', value)
        self.assertEqual(Order.objects.get(pk=self.key).state, 'CANCELLED')
        self.assertEqual(OrderFunding.objects.get().state, 'EXCEPTION')
        self.assertEqual(SimulatorResource.objects.count(), 1)
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_each_mass_and_mixed_server_rounding_and_zero_total(self):
        from catalog.application import set_variant_price
        from catalog.models import Variant
        from inventory.models import StockReservation
        variants = list(Variant.objects.order_by('sku'))
        each = next(v for v in variants if v.sku.endswith('EACH'))
        mass = next(v for v in variants if v.sku.endswith('MASS'))
        # Exact scale normalization: G and KG represent the same 125001 mg.
        orders = []
        for quantity, unit in [('125.001', 'G'), ('0.125001', 'KG')]:
            owner = guest()
            result = create(owner, quote(owner, mass, quantity, unit))
            self.assertEqual(result['outcome'], 'COMMITTED')
            orders.append((result['result'], owner))
        mixed = command(self.owner, 'quote', {'lines': [
            {'variant_id': str(each.pk), 'quantity': '1', 'unit': 'EACH'},
            {'variant_id': str(mass.pk), 'quantity': '125.001', 'unit': 'G'}]})['result']
        orders.append((create(self.owner, mixed)['result'], self.owner))
        self.assertEqual([o['total_ars'] for o, _ in orders], ['12.50', '12.50', '112.50'])
        for o, owner in orders:
            pay(principal=owner, order_id=UUID(o['id']), operation_id=uuid4(), expected_version=o['version'])
            self.assertEqual(OrderFunding.objects.get(order_id=o['id']).secured_ars, Decimal(o['total_ars']))
        from django.contrib.auth import get_user_model
        preparer = get_user_model().objects.get(is_superuser=True)
        from catalog.models import VariantPriceRevision
        revision = VariantPriceRevision.objects.filter(variant=mass).order_by('-recorded_at').first()
        from catalog.contracts import PriceBasis
        # A positive valid unit price can round a small mass line to zero cents.
        # Do not bypass Catalog's strictly-positive price constraint for the fixture.
        set_variant_price(principal=preparer, variant_id=mass.pk, amount=Decimal('0.01'),
                          currency='ARS', expected_revision_id=revision.pk, price_basis=PriceBasis.PER_KG)
        zero_owner = guest()
        zero = quote(zero_owner, mass, '25', 'G')
        self.assertEqual(zero['total_ars'], '0.00')
        count = StockReservation.objects.count()
        self.assertEqual(create(zero_owner, zero)['outcome'], 'REJECTED')
        self.assertEqual(StockReservation.objects.count(), count)
        self.assertFalse(PaymentIntent.objects.filter(amount_ars=0).exists())

    def test_local_bounded_query_and_lock_baseline(self):
        import json
        import time
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from catalog.models import Variant
        from inventory.quantities import format_quantity
        samples = []
        def sample(name, call):
            waits, holds, acquired = [], [], [None]
            def observe_sql(execute, sql, params, many, context):
                if 'pg_advisory_xact_lock' not in sql: return execute(sql, params, many, context)
                started = time.perf_counter_ns()
                value = execute(sql, params, many, context)
                finished = time.perf_counter_ns()
                waits.append((finished-started)/1_000_000)
                if acquired[0] is None: acquired[0] = finished
                return value
            original_commit = connection.commit
            def observe_commit():
                value = original_commit()
                if acquired[0] is not None:
                    holds.append((time.perf_counter_ns()-acquired[0])/1_000_000)
                    acquired[0] = None
                return value
            start = time.perf_counter_ns()
            with CaptureQueriesContext(connection) as queries, connection.execute_wrapper(observe_sql), patch.object(connection, 'commit', side_effect=observe_commit):
                value = call()
            self.assertIsNone(acquired[0], 'Measured gate transaction did not commit')
            samples.append({'operation': name, 'duration_ms': (time.perf_counter_ns()-start)/1_000_000,
                'sql_count': len(queries), 'inventory_gate_acquisition_ms': waits,
                'gate_held_transaction_intervals_ms': holds,
                'policy_queries': sum('orders_orderevent' in q['sql'] and 'SELECT' in q['sql'] for q in queries)})
            return value
        sample('quote', lambda: quote(self.owner, Variant.objects.get(pk=Order.objects.get(pk=self.key).lines.get().variant_id), '125.001', 'G'))
        sample('accept-and-apply', lambda: pay(**self.request))
        sample('recover-matched', lambda: pay(**self.request, recover=True))
        for _ in range(3): sample('read-order', lambda: customer.read_order(principal=self.owner, order_id=self.key))
        detail = customer.read_order(principal=self.staff, order_id=self.key)
        allocation = detail['reservation']['allocations'][0]
        line = detail['lines'][0]
        quantity = format_quantity(int(allocation['base_quantity']), 'G')
        evidence = {'id': str(uuid4()), 'net': quantity, 'unit': 'G', 'resolution': '0.001',
            'observed_at': timezone.now().isoformat(), 'provenance': 'FICTIONAL_MANUAL', 'verified': True, 'stable': True}
        detail = sample('prepare', lambda: command(self.staff, 'prepare', {'order_id': detail['id'],
            'expected_version': detail['version'], 'line_id': line['id'], 'allocation_id': allocation['id'],
            'quantity': quantity, 'unit': 'G', 'measurement': evidence}))['result']
        for action in ('ready', 'fulfill'):
            detail = sample(action, lambda: command(self.staff, action,
                {'order_id': detail['id'], 'expected_version': detail['version']}))['result']
        print('PAY02_LOCAL_PERFORMANCE='+json.dumps({'workload': 'fictional 2 variants, 1 measured web order, loopback PostgreSQL 18.6, warm local Python, no production extrapolation',
            'lock_method': 'all actual advisory acquisition SQL wall times (nested calls included), first acquisition completion through connection commit per gate transaction; includes driver/client overhead, not server-only lock wait; protocol unchanged',
            'samples': samples}, sort_keys=True), flush=True)
        self.assertEqual(detail['state'], 'FULFILLED')
        self.assertEqual(OrderFunding.objects.get().state, 'COVERED')
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 1)

    def test_wrong_destination_and_disabled_surface_are_rejected_before_sql(self):
        from django.db import connection
        with patch.dict(connection.settings_dict, {'NAME': 'mira'}), patch.object(connection, 'cursor', side_effect=AssertionError('Unsafe SQL attempted')):
            with self.assertRaises(AccessDenied): pay(**self.request)
        with override_settings(STOREFRONT_TEST_ENABLED=False), patch.object(connection, 'cursor', side_effect=AssertionError('Disabled surface opened SQL')):
            with self.assertRaises(AccessDenied): pay(**self.request)
        self.assertFalse(PaymentIntent.objects.exists())
