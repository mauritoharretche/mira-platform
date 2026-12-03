from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from types import SimpleNamespace
from uuid import UUID, uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from audit.models import OrderAuditEntry
from catalog.application import CatalogValidationError, set_product_category, set_variant_price, set_variant_measurement_spec
from catalog.contracts import MeasurementUnit, PriceBasis
from catalog.models import Category, Product, Variant
from identity.contracts import AccessDenied
from inventory.models import StockPosition, StockMovement, StockReservation, ReservationAllocation, StockLot
from inventory.lot_application import set_lot_status
from inventory.contracts import InventoryUnit
from orders import application
from orders.contracts import OrderAction, OrderConflictError, OrderValidationError, OrderNotFoundError
from orders.models import Order, OrderLine, OrderOperation, OrderQuote, OrderEvent, OrderMeasurement
from pos.models import Sale, FinancialOperation
from pos.tests.fixtures import prepare_catalog_stock
from .fixtures import operator, command, quote, create, transition, prepare


class OrderApplicationTests(TestCase):
    def setUp(self):
        self.preparer, self.category, self.location, self.variants = prepare_catalog_stock(prefix='FIC-ORDERS')
        self.user, self.actor = operator()

    def test_each_quote_is_snapshot_without_inventory_reservation_or_stock_write(self):
        before = StockMovement.objects.count()
        result = quote(self.actor, self.variants[:1], '2')
        self.assertEqual(result['total_ars'], '200.00')
        self.assertFalse(StockReservation.objects.exists())
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(OrderAuditEntry.objects.count(), 1)

    def test_exact_mass_quote_kg_g_and_half_even_rounding(self):
        first = quote(self.actor, self.variants[1:], '125.001', 'G')
        second = quote(self.actor, self.variants[1:], '0.125001', 'KG')
        self.assertEqual(first['total_ars'], second['total_ars'])
        self.assertEqual(first['lines'][0]['base_quantity'], '125001')
        self.assertFalse(first['lines'][0]['requested_mass_is_measurement'])
        set_variant_price(principal=self.preparer, variant_id=self.variants[1].pk, amount=Decimal('5.00'), currency='ARS',
            expected_revision_id=UUID(first['lines'][0]['commercial']['price']['id']), price_basis=PriceBasis.PER_KG)
        self.assertEqual(quote(self.actor, self.variants[1:], '1.000', 'G')['total_ars'], '0.00')

    def test_complete_pickup_consumes_original_reservation_once_without_pos_finance(self):
        q = quote(self.actor, self.variants[:1], '2')
        order = create(self.actor, q); reservation_id = order['reservation']['id']
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[0].pk).on_hand, 10)
        order = transition(self.actor, prepare(self.actor, order), 'ready')
        payload = {'order_id': order['id'], 'expected_version': order['version']}; op = uuid4()
        receipt = command(self.actor, 'fulfill', payload, op)
        self.assertEqual(receipt['result']['state'], 'FULFILLED')
        self.assertEqual(receipt['result']['reservation']['id'], reservation_id)
        self.assertEqual(receipt['result']['reservation']['state'], 'CONSUMED')
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[0].pk).on_hand, 8)
        self.assertEqual(command(self.actor, 'fulfill', payload, op), receipt)
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 1)
        self.assertFalse(Sale.objects.exists()); self.assertFalse(FinancialOperation.objects.exists())
        self.assertEqual(OrderEvent.objects.count(), OrderAuditEntry.objects.count())

    def test_fictional_mass_delivery_requires_verified_matching_preparation(self):
        order = create(self.actor, quote(self.actor, self.variants[1:], '125.000', 'G'), 'DELIVERY')
        with self.assertRaises(OrderConflictError):
            transition(self.actor, order, 'ready')
        prepared = prepare(self.actor, order)
        ready = transition(self.actor, prepared, 'ready')
        fulfilled = transition(self.actor, ready, 'fulfill')
        self.assertEqual(fulfilled['designation'], 'FICTIONAL_UNSETTLED')
        self.assertEqual(fulfilled['method'], 'DELIVERY')
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[1].pk).on_hand, 875000)
        self.assertEqual(OrderMeasurement.objects.count(), 1)

    def test_category_assignment_activation_and_reassignment_contract(self):
        eligible = quote(self.actor, self.variants[:1])
        other = Category.objects.create(name='Fictional reassignment', name_key='fictional reassignment')
        set_product_category(principal=self.preparer, product_id=self.variants[0].product_id, category_id=other.pk)
        with self.assertRaises(OrderConflictError):
            create(self.actor, eligible)
        v = self.variants[0]
        Variant.objects.filter(pk=v.pk).update(is_active=False)
        with self.assertRaises(OrderConflictError): quote(self.actor, (v,))
        Variant.objects.filter(pk=v.pk).update(is_active=True)
        Product.objects.filter(pk=v.product_id).update(is_active=False)
        with self.assertRaises(OrderConflictError): quote(self.actor, (v,))
        # Respect Catalog's active-product-has-category constraint.
        Product.objects.filter(pk=v.product_id).update(category=None)
        with self.assertRaises(OrderConflictError): quote(self.actor, (v,))
        commercial = eligible['lines'][0]['commercial']; stock = SimpleNamespace(unit=InventoryUnit.EACH)
        self.assertFalse(application._eligible({**commercial, 'category_id': None}, stock))
        self.assertEqual(OrderQuote.objects.get(pk=eligible['id']).snapshot['lines'][0]['commercial']['category_id'], str(self.category.pk))

    def test_price_and_measurement_changes_require_new_explicit_quote(self):
        q = quote(self.actor, self.variants[:1]); row = q['lines'][0]['commercial']
        set_variant_price(principal=self.preparer, variant_id=self.variants[0].pk, amount=Decimal('101.00'), currency='ARS', expected_revision_id=UUID(row['price']['id']))
        with self.assertRaises(OrderConflictError): create(self.actor, q)
        q = quote(self.actor, self.variants[:1])
        set_variant_measurement_spec(principal=self.preparer, variant_id=self.variants[0].pk, sale_unit=MeasurementUnit.EACH,
            net_content_amount=Decimal('1.000000'), net_content_unit=MeasurementUnit.G, expected_version=int(q['lines'][0]['commercial']['measurement']['version']))
        with self.assertRaises(OrderConflictError): create(self.actor, q)

    def test_expired_quote_and_double_consumption_rejected(self):
        q = quote(self.actor, self.variants[:1])
        with patch('orders.application.timezone.now', return_value=timezone.now() + timedelta(seconds=301)):
            with self.assertRaises(OrderConflictError): create(self.actor, q)
        create(self.actor, q)
        with self.assertRaises(OrderConflictError): create(self.actor, q)
        self.assertEqual(Order.objects.count(), 1)

    def test_cancel_releases_reserved_stock_without_physical_movement(self):
        before = StockMovement.objects.count(); order = create(self.actor, quote(self.actor, self.variants[:1], '3'))
        cancelled = transition(self.actor, order, 'cancel', reason='Fictional cancellation')
        self.assertEqual(cancelled['state'], 'CANCELLED')
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[0].pk).on_hand, 10)
        with self.assertRaises(OrderConflictError): prepare(self.actor, cancelled)

    def test_read_is_not_expiry_mutation_and_explicit_reconciliation_expires(self):
        order = create(self.actor, quote(self.actor, self.variants[:1])); events = OrderEvent.objects.count()
        with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(seconds=901)):
            read = application.read_order(principal=self.actor, order_id=UUID(order['id']))
            self.assertEqual(read['state'], 'RESERVED'); self.assertEqual(read['effective_state'], 'EXPIRED')
            self.assertEqual(OrderEvent.objects.count(), events)
            with self.assertRaises(OrderConflictError): prepare(self.actor, order)
            expired = transition(self.actor, order, 'reconcile')
            self.assertEqual(expired['state'], 'EXPIRED')
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(), 0)

    def test_inventory_safety_invalidation_and_commercial_invalidation_reconcile(self):
        order = create(self.actor, quote(self.actor, self.variants[:1]))
        lot = StockLot.objects.get(variant_id=self.variants[0].pk)
        set_lot_status(principal=self.preparer, lot_id=lot.pk, status='BLOCKED', expected_version=lot.version, reason='Fictional safety hold')
        self.assertEqual(application.read_order(principal=self.actor, order_id=UUID(order['id']))['effective_state'], 'INVALIDATED')
        with self.assertRaises(OrderConflictError): prepare(self.actor, order)
        invalidated = transition(self.actor, order, 'reconcile')
        self.assertEqual(invalidated['state'], 'INVALIDATED')

    def test_multiline_atomic_reservation_and_audit_failure_rollback(self):
        q = command(self.actor, 'quote', {'lines': [{'variant_id': str(v.pk), 'quantity': '1' if i == 0 else '1.000', 'unit': 'EACH' if i == 0 else 'G'} for i, v in enumerate(self.variants)]})['result']
        with patch('audit.application.record_order_event', side_effect=RuntimeError('fictional Audit outage')):
            with self.assertRaises(RuntimeError): create(self.actor, q)
        self.assertFalse(Order.objects.exists()); self.assertFalse(StockReservation.objects.exists())
        self.assertEqual(OrderQuote.objects.get(pk=q['id']).state, 'QUOTED')
        self.assertEqual(OrderOperation.objects.count(), 1)

    def test_insufficient_second_line_rolls_back_complete_creation(self):
        rows = [{'variant_id': str(v.pk), 'quantity': '1' if i == 0 else '1.000', 'unit': 'EACH' if i == 0 else 'G'} for i, v in enumerate(self.variants)]
        quoted = command(self.actor, 'quote', {'lines': rows})['result']
        create(self.actor, quote(self.actor, self.variants[1:], '1000.000', 'G'))
        before = StockReservation.objects.count()
        from inventory.contracts import StockConflictError
        with self.assertRaises(StockConflictError): create(self.actor, quoted)
        self.assertEqual(StockReservation.objects.count(), before)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderQuote.objects.get(pk=quoted['id']).state, 'QUOTED')

    def test_fulfillment_audit_failure_rolls_back_existing_reservation_consumption(self):
        ready = transition(self.actor, prepare(self.actor, create(self.actor, quote(self.actor, self.variants[:1]))), 'ready')
        before = StockMovement.objects.count()
        with patch('audit.application.record_order_event', side_effect=RuntimeError('fictional Audit failure')):
            with self.assertRaises(RuntimeError): transition(self.actor, ready, 'fulfill')
        self.assertEqual(Order.objects.get(pk=ready['id']).state, 'READY')
        self.assertEqual(StockReservation.objects.get(pk=ready['reservation']['id']).state, 'ACTIVE')
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[0].pk).on_hand, 10)

    def test_operation_identity_fingerprint_actor_action_replay_and_lookup(self):
        op = uuid4(); payload = {'lines': [{'variant_id': str(self.variants[0].pk), 'quantity': '1', 'unit': 'EACH'}]}
        result = command(self.actor, 'quote', payload, op)
        self.assertEqual(command(self.actor, 'quote', payload, op), result)
        with self.assertRaises(OrderConflictError): command(self.actor, 'quote', {'lines': [{**payload['lines'][0], 'quantity': '2'}]}, op)
        _, other = operator('fictional-other-orders')
        with self.assertRaises(OrderConflictError): command(other, 'quote', payload, op)
        with self.assertRaises(OrderNotFoundError): application.lookup_operation(principal=other, operation_id=op)
        self.assertEqual(application.lookup_operation(principal=self.actor, operation_id=op), result)
        with self.assertRaises(OrderNotFoundError): application.lookup_operation(principal=self.actor, operation_id=uuid4())

    def test_bad_quantities_unknown_fields_and_money_overflow_rejected(self):
        for amount in (1.1, '0', '1e2', '-1', '9223372036854775808'):
            with self.subTest(amount=amount), self.assertRaises(OrderValidationError): quote(self.actor, self.variants[:1], amount)
        with self.assertRaises(OrderValidationError): command(self.actor, 'quote', {'lines': [], 'total_ars': '1.00'})
        with self.assertRaises(OrderValidationError): quote(self.actor, self.variants[1:], '0.0001', 'G')

    def test_snapshot_history_operation_and_audit_are_database_immutable(self):
        q = quote(self.actor, self.variants[:1]); order = create(self.actor, q)
        for model, kwargs in ((OrderLine, {'snapshot': {}}), (OrderOperation, {'result': {}}), (OrderEvent, {'details': {}}), (OrderAuditEntry, {'action': 'orders.cancelled'}), (OrderQuote, {'snapshot': {}}), (Order, {'total_ars': Decimal('0.00')})):
            with self.subTest(model=model.__name__), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.all().update(**kwargs)

    def test_missing_permissions_and_cross_actor_order_reads_denied(self):
        q = quote(self.actor, self.variants[:1]); order = create(self.actor, q)
        _, other = operator('fictional-orders-outsider')
        with self.assertRaises(OrderNotFoundError): application.read_order(principal=other, order_id=UUID(order['id']))
        _, denied = operator('fictional-orders-no-rights', permissions=[])
        with self.assertRaises(AccessDenied): command(denied, 'quote', {})

    def test_preparation_overpick_missing_evidence_stale_and_reuse_rejected(self):
        order = create(self.actor, quote(self.actor, self.variants[1:], '10.000', 'G'))
        line = order['lines'][0]; allocation = order['reservation']['allocations'][0]
        payload = {'line_id': line['id'], 'allocation_id': allocation['id'], 'quantity': '10.000', 'unit': 'G', 'measurement': None}
        with self.assertRaises(OrderValidationError): transition(self.actor, order, 'prepare', **payload)
        prepared = prepare(self.actor, order)
        evidence = prepared['lines'][0]['preparation'][0]['measurement']
        with self.assertRaises(OrderConflictError): transition(self.actor, prepared, 'prepare', **{**payload, 'measurement': evidence})
        with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(seconds=121)):
            with self.assertRaises(OrderConflictError): transition(self.actor, prepared, 'ready')
        self.assertEqual(OrderMeasurement.objects.count(), 1)

    def test_overpick_partial_progress_stale_version_and_terminal_changes_are_rejected(self):
        order = create(self.actor, quote(self.actor, self.variants[:1], '3'))
        line, allocation = order['lines'][0], order['reservation']['allocations'][0]
        payload = {'line_id': line['id'], 'allocation_id': allocation['id'], 'quantity': '4', 'unit': 'EACH', 'measurement': None}
        with self.assertRaises(OrderConflictError): transition(self.actor, order, 'prepare', **payload)
        partial = transition(self.actor, order, 'prepare', **{**payload, 'quantity': '1'})
        with self.assertRaises(OrderConflictError): transition(self.actor, partial, 'ready')
        with self.assertRaises(OrderConflictError): transition(self.actor, order, 'prepare', **{**payload, 'quantity': '2'})
        complete = transition(self.actor, partial, 'prepare', **{**payload, 'quantity': '3'})
        with self.assertRaises(OrderConflictError): transition(self.actor, complete, 'prepare', **{**payload, 'quantity': '2'})
        ready = transition(self.actor, complete, 'ready')
        with self.assertRaises(OrderConflictError): transition(self.actor, ready, 'ready')
        cancelled = transition(self.actor, ready, 'cancel', reason='Fictional terminal check')
        with self.assertRaises(OrderConflictError): transition(self.actor, cancelled, 'fulfill')

    def test_commercial_change_after_reservation_preserves_history_and_requires_reconciliation(self):
        order = create(self.actor, quote(self.actor, self.variants[:1]))
        previous = order['lines'][0]['commercial']['category_id']
        category = Category.objects.create(name='Fictional new category', name_key='fictional new category')
        set_product_category(principal=self.preparer, product_id=self.variants[0].product_id, category_id=category.pk)
        with self.assertRaises(OrderConflictError): prepare(self.actor, order)
        invalid = transition(self.actor, order, 'reconcile')
        self.assertEqual((invalid['state'], invalid['reservation']['state']), ('INVALIDATED', 'RELEASED'))
        self.assertEqual(invalid['lines'][0]['commercial']['category_id'], previous)
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_incompatible_measurement_and_money_overflow_fail_without_quote_or_reservation(self):
        v = self.variants[0]
        set_variant_measurement_spec(principal=self.preparer, variant_id=v.pk, sale_unit=MeasurementUnit.KG,
            net_content_amount=None, net_content_unit=None, expected_version=1)
        with self.assertRaises(OrderConflictError): quote(self.actor, (v,))
        set_variant_measurement_spec(principal=self.preparer, variant_id=v.pk, sale_unit=MeasurementUnit.EACH,
            net_content_amount=None, net_content_unit=None, expected_version=2)
        current = quote(self.actor, (v,))['lines'][0]['commercial']['price']['id']
        set_variant_price(principal=self.preparer, variant_id=v.pk, amount=Decimal('999999999999.99'), currency='ARS', expected_revision_id=UUID(current))
        with self.assertRaises((OrderValidationError, CatalogValidationError)):
            quote(self.actor, (v,), '10')
        self.assertFalse(StockReservation.objects.exists())
