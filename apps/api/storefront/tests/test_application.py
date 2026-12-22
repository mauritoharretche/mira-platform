from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from audit.models import OrderAuditEntry, CatalogStorefrontAuditEntry
from catalog import storefront
from catalog.application import CatalogValidationError, VariantNotFoundError, set_variant_price
from catalog.models import Product, Variant, StorefrontPublication, StorefrontPublicationRevision
from identity.application import require_capability
from identity.contracts import AccessDenied, AuthenticationRequired, ActorContext, Capability
from identity.guests import guest_owner, rotate_guest, invalidate_guest, GuestCredential, GuestLimited, create_guest
from inventory.models import StockPosition, StockMovement, StockReservation
from inventory.lot_application import set_lot_status
from inventory.quantities import format_quantity
from orders import application as internal, customer
from orders.contracts import OrderAction, OrderNotFoundError, OrderConflictError
from orders.models import Order, OrderOperation, OrderEvent
from orders.tests.fixtures import operator as internal_operator, quote as internal_quote, create as internal_create
from pos.models import Sale, FinancialOperation
from .fixtures import prepare_storefront, customer_staff, guest, command, quote, create, publication_content


class StorefrontApplicationTests(TestCase):
    def setUp(self):
        self.preparer, self.category, self.location, self.variants, self.publications = prepare_storefront()
        self.guest, self.other, self.staff = guest(), guest(), customer_staff()

    def test_published_projection_unknown_facts_and_no_internal_data(self):
        product = storefront.detail(slug=self.publications[0]['slug'])
        self.assertIsNone(product['allergens']); self.assertIsNone(product['ingredients'])
        self.assertNotIn('sku', str(product)); self.assertNotIn('actor_id', str(product))
        self.assertNotIn('location', str(product)); self.assertNotIn('lot_id', str(product))
        self.assertEqual(product['variants'][0]['unit_price_ars'], '100.00')
        self.assertEqual(len(storefront.browse(query='ÁVENA')['items']), 1)
        self.assertEqual(len(storefront.browse(query='semillas')['items']), 1)
        self.assertEqual(len(storefront.browse(query='inexistente')['items']), 0)
        self.assertEqual(len(storefront.categories()), 1)

    def test_unpublished_and_inactive_and_no_category_do_not_leak(self):
        row = StorefrontPublication.objects.get(pk=self.variants[0].product_id)
        row.published = False; row.save()
        with self.assertRaises(VariantNotFoundError): storefront.detail(slug=row.slug)
        receipt = command(self.guest, 'quote', {'lines': [{'variant_id': str(self.variants[0].pk), 'quantity': '1', 'unit': 'EACH'}]})
        self.assertEqual(receipt['outcome'], 'REJECTED')
        row.published = True; row.save()
        Variant.objects.filter(pk=self.variants[0].pk).update(is_active=False)
        with self.assertRaises(VariantNotFoundError): storefront.detail(slug=row.slug)
        Product.objects.filter(pk=self.variants[1].product_id).update(is_active=False, category=None)
        self.assertEqual(storefront.browse()['items'], [])

    def test_quantity_policy_exact_mass_equivalence_and_rejections(self):
        first = storefront.estimate(variant_id=str(self.variants[1].pk), quantity='125.001', unit='G')
        other = storefront.estimate(variant_id=str(self.variants[1].pk), quantity='0.125001', unit='KG')
        self.assertEqual(first, other); self.assertEqual(first['base_quantity'], '125001')
        self.assertEqual(first['amount_ars'], '12.50')
        for variant, quantity, unit in ((0,'1.5','EACH'), (0,'11','EACH'), (1,'0.0001','G'), (1,'1001','G'), (0,'1','G')):
            with self.subTest(quantity=quantity, unit=unit), self.assertRaises(CatalogValidationError):
                storefront.estimate(variant_id=str(self.variants[variant].pk), quantity=quantity, unit=unit)

    def test_publication_version_noop_slug_and_atomic_audit(self):
        v=self.variants[0]; before=StorefrontPublicationRevision.objects.count()
        values=dict(principal=self.preparer, product_id=v.product_id, expected_version=1,
            title=self.publications[0]['title'], description=self.publications[0]['description'], published=True,
            featured=True, content=publication_content(v))
        self.assertEqual(storefront.save_publication(**values), self.publications[0])
        self.assertEqual(StorefrontPublicationRevision.objects.count(), before)
        renamed=storefront.save_publication(**{**values, 'title': 'Nuevo título ficticio'})
        self.assertEqual(renamed['version'], '2'); self.assertEqual(renamed['slug'], self.publications[0]['slug'])
        self.assertEqual(CatalogStorefrontAuditEntry.objects.count(), before+1)
        with self.assertRaises(CatalogValidationError): storefront.save_publication(**values)
        with patch('catalog.storefront.record_storefront_revision', side_effect=RuntimeError('Fictional failure')):
            with self.assertRaises(RuntimeError): storefront.save_publication(**{**values, 'expected_version': 2, 'title': 'No persistir'})
        self.assertEqual(StorefrontPublication.objects.get(pk=v.product_id).title, renamed['title'])
        with self.assertRaises(IntegrityError), transaction.atomic():
            StorefrontPublicationRevision.objects.all().update(actor_id='changed')
        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogStorefrontAuditEntry.objects.all().delete()

    def test_guest_cannot_borrow_staff_or_forge_actor(self):
        for principal in (self.guest, ActorContext('guest:'+str(uuid4())), GuestCredential('bad')):
            for capability in (Capability.ORDERS_CREATE, Capability.CUSTOMER_PREPARE, Capability.RECEIVE_STOCK, Capability.STOREFRONT_EDIT):
                with self.subTest(principal=type(principal).__name__, capability=capability), self.assertRaises((AccessDenied,AuthenticationRequired)):
                    require_capability(principal=principal, capability=capability)
        with self.assertRaises(AccessDenied): require_capability(principal=self.preparer, capability=Capability.WEB_CREATE)
        with self.assertRaises(AccessDenied): command(self.guest, 'prepare', {})
        with self.assertRaises(AccessDenied): command(self.staff, 'quote', {})

    def test_guest_rotation_invalidates_old_credential_and_preserves_owner(self):
        original=guest_owner(principal=self.guest); rotated, owner=rotate_guest(principal=self.guest)
        self.assertEqual(owner.pk, original.pk); self.assertEqual(owner.expires_at, original.expires_at)
        with self.assertRaises(AuthenticationRequired): guest_owner(principal=self.guest)
        self.assertEqual(guest_owner(principal=rotated).pk, original.pk)
        invalidate_guest(principal=rotated)
        with self.assertRaises(AuthenticationRequired): guest_owner(principal=rotated)

    def test_expired_guest_and_fixed_lifetime(self):
        future=timezone.now()+timedelta(seconds=3601)
        with patch('identity.guests.timezone.now',return_value=future):
            with self.assertRaises(AuthenticationRequired): guest_owner(principal=self.guest)
        owner=guest_owner(principal=self.guest)
        with self.assertRaises(IntegrityError), transaction.atomic():
            type(owner).objects.filter(pk=owner.pk).update(expires_at=owner.expires_at+timedelta(hours=1))

    def test_guest_owner_isolation_and_internal_owner_semantics(self):
        q=quote(self.guest,self.variants[0]); receipt=create(self.guest,q); order=receipt['result']
        self.assertEqual(receipt['outcome'],'COMMITTED'); self.assertNotIn('actor_id',order)
        self.assertNotIn('allocations',str(order)); self.assertNotIn('lot_id',str(order))
        for principal in (self.other,self.preparer):
            with self.assertRaises((OrderNotFoundError,AccessDenied)):
                customer.read_quote(principal=principal,quote_id=UUID(q['id']))
        with self.assertRaises(OrderNotFoundError): customer.read_order(principal=self.other,order_id=UUID(order['id']))
        with self.assertRaises(OrderNotFoundError): customer.lookup_operation(principal=self.other,operation_id=UUID(receipt['operation_id']))
        user, actor=internal_operator()
        with self.assertRaises(OrderNotFoundError): internal.read_order(principal=actor,order_id=UUID(order['id']))
        with self.assertRaises(OrderNotFoundError): internal.lookup_operation(principal=actor,operation_id=UUID(receipt['operation_id']))
        historical=internal_create(actor,internal_quote(actor,self.variants[:1]))
        with self.assertRaises(OrderNotFoundError): customer.read_order(principal=self.staff,order_id=UUID(historical['id']))

    def test_committed_replay_is_prior_to_later_quote_expiry_and_no_duplicate(self):
        q=quote(self.guest,self.variants[0]); op=uuid4(); response=create(self.guest,q,op)
        with patch('orders.application.timezone.now',return_value=timezone.now()+timedelta(seconds=310)):
            self.assertEqual(create(self.guest,q,op),response)
        self.assertEqual(Order.objects.count(),1)
        with self.assertRaises(OrderConflictError): create(self.other,q,op)
        with self.assertRaises(OrderConflictError): command(self.guest,'create',{'quote_id':q['id'],'channel':customer.CHANNEL,'method':'DELIVERY'},op)
        with self.assertRaises(OrderNotFoundError): customer.lookup_operation(principal=self.guest,operation_id=uuid4())

    def test_price_change_rejected_receipt_remains_rejected_after_state_restored(self):
        q=quote(self.guest,self.variants[0]); current=self.publications[0]
        storefront.save_publication(principal=self.preparer,product_id=self.variants[0].product_id,expected_version=1,
            title=current['title'],description='Cambio ficticio revisado',published=True,featured=True,content=publication_content(self.variants[0]))
        op=uuid4(); response=create(self.guest,q,op)
        self.assertEqual(response['outcome'],'REJECTED'); self.assertFalse(Order.objects.exists())
        self.assertEqual(create(self.guest,q,op),response)
        self.assertEqual(customer.lookup_operation(principal=self.guest,operation_id=op),response)
        self.assertEqual(OrderEvent.objects.count(),1); self.assertEqual(OrderAuditEntry.objects.count(),1)

    def test_atomic_inventory_and_audit_rollback(self):
        q=quote(self.guest,self.variants[0]); op=uuid4()
        with patch('orders.application.audit_application.record_order_event',side_effect=RuntimeError('Fictional failure')):
            with self.assertRaises(RuntimeError): create(self.guest,q,op)
        self.assertFalse(Order.objects.exists()); self.assertFalse(StockReservation.objects.exists())
        self.assertFalse(OrderOperation.objects.filter(pk=op).exists())
        self.assertEqual(create(self.guest,q,op)['outcome'],'COMMITTED')

    def test_active_reservation_limit_and_replay(self):
        first=create(self.guest,quote(self.guest,self.variants[0]))
        second=create(self.guest,quote(self.guest,self.variants[0]))
        third=create(self.guest,quote(self.guest,self.variants[0]))
        self.assertEqual(first['outcome'],'COMMITTED'); self.assertEqual(second['outcome'],'COMMITTED')
        self.assertEqual(third['outcome'],'REJECTED'); self.assertEqual(third['result']['code'],'limited')
        self.assertEqual(Order.objects.count(),2)

    def test_session_creation_source_bound_and_owner_unknown(self):
        with self.assertRaises(AccessDenied): create_guest(source='192.0.2.1')
        for _ in range(8): guest()
        with self.assertRaises(GuestLimited): guest()

    def test_guest_quote_expiry_and_reservation_expiry_are_not_renewed(self):
        from orders.models import OrderQuote
        q=quote(self.guest,self.variants[0])
        before=OrderQuote.objects.get(pk=q['id']).expires_at
        with patch('orders.application.timezone.now',return_value=timezone.now()+timedelta(seconds=301)):
            self.assertEqual(create(self.guest,q)['outcome'],'REJECTED')
        self.assertEqual(OrderQuote.objects.get(pk=q['id']).expires_at,before)
        receipt=create(self.guest,quote(self.guest,self.variants[0]));order=receipt['result']
        expiry=Order.objects.get(pk=order['id']).reservation_expires_at
        future=timezone.now()+timedelta(seconds=901)
        with patch('django.utils.timezone.now',return_value=future):
            current=customer.read_order(principal=self.guest,order_id=UUID(order['id']))
            self.assertEqual(current['effective_state'],'EXPIRED')
            response=command(self.staff,'reconcile',{'order_id':order['id'],'expected_version':order['version']})
            self.assertEqual(response['outcome'],'COMMITTED');self.assertEqual(response['result']['state'],'EXPIRED')
        self.assertEqual(Order.objects.get(pk=order['id']).reservation_expires_at,expiry)
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())

    def test_multiple_public_variants_keep_distinct_commercial_identity_and_availability(self):
        from catalog.application import add_variant_to_product,set_variant_measurement_spec
        from catalog.contracts import MeasurementUnit
        from storefront.application import detail
        variant=add_variant_to_product(principal=self.preparer,product_id=self.variants[0].product_id,
            label='Frasco alternativo ficticio',sku='FIC-WEB-ALTERNATE',barcode=None)
        set_variant_price(principal=self.preparer,variant_id=variant.pk,amount=Decimal('120.00'),currency='ARS',expected_revision_id=None)
        set_variant_measurement_spec(principal=self.preparer,variant_id=variant.pk,sale_unit=MeasurementUnit.EACH,
            net_content_amount=None,net_content_unit=None,expected_version=None)
        content=publication_content(self.variants[0]);content['policies'].append({**content['policies'][0],'variant_id':str(variant.pk),'title':'Frasco alternativo ficticio'})
        storefront.save_publication(principal=self.preparer,product_id=variant.product_id,expected_version=1,
            title=self.publications[0]['title'],description=self.publications[0]['description'],published=True,featured=True,content=content)
        result=detail(slug=self.publications[0]['slug']);values={v['id']:v for v in result['variants']}
        self.assertEqual(len(values),2);self.assertTrue(values[str(self.variants[0].pk)]['requestable'])
        self.assertFalse(values[str(variant.pk)]['requestable']);self.assertEqual(values[str(variant.pk)]['unit_price_ars'],'120.00')


class PaidStorefrontFulfillmentTests(TransactionTestCase):
    def setUp(self):
        self.preparer, self.category, self.location, self.variants, self.publications = prepare_storefront()
        self.guest = guest()
        self.staff = customer_staff()

    def test_real_staff_fulfillment_attribution_and_no_pos_records(self):
        for variant, qty, unit in ((self.variants[0],'2','EACH'),(self.variants[1],'125.001','G')):
            q=quote(self.guest,variant,qty,unit); order=create(self.guest,q)['result']
            from payments.storefront import pay
            pay(principal=self.guest, operation_id=uuid4(), order_id=UUID(order['id']), expected_version=order['version'])
            staff=customer.read_order(principal=self.staff,order_id=UUID(order['id']))
            for allocation in staff['reservation']['allocations']:
                line=next(l for l in staff['lines'] if l['variant_id']==allocation['variant_id'])
                amount=format_quantity(int(allocation['base_quantity']),line['accounting_unit'])
                measurement=None if unit=='EACH' else {'id':str(uuid4()),'net':amount,'unit':'G','resolution':'0.001',
                    'observed_at':timezone.now().isoformat(),'provenance':'FICTIONAL_MANUAL','verified':True,'stable':True}
                response=command(self.staff,'prepare',{'order_id':staff['id'],'expected_version':staff['version'],
                    'line_id':line['id'],'allocation_id':allocation['id'],'quantity':amount,'unit':line['accounting_unit'],'measurement':measurement})
                self.assertEqual(response['outcome'],'COMMITTED'); staff=response['result']
            for action in ('ready','fulfill'):
                response=command(self.staff,action,{'order_id':staff['id'],'expected_version':staff['version']})
                self.assertEqual(response['outcome'],'COMMITTED'); staff=response['result']
            self.assertEqual(customer.read_order(principal=self.guest,order_id=UUID(staff['id']))['state'],'FULFILLED')
        self.assertEqual(StockPosition.objects.get(variant=self.variants[0]).on_hand,8)
        self.assertEqual(StockPosition.objects.get(variant=self.variants[1]).on_hand,874999)
        self.assertEqual(StockMovement.objects.filter(kind='CONSUMPTION').count(),2)
        self.assertEqual(OrderEvent.objects.count(),OrderAuditEntry.objects.count())
        self.assertEqual(set(OrderEvent.objects.filter(action='orders.fulfilled').values_list('actor_id',flat=True)),{str(self.staff.pk)})
        self.assertEqual(set(OrderEvent.objects.filter(action='orders.created').values_list('actor_id',flat=True)),{'guest:'+str(guest_owner(principal=self.guest).pk)})
        self.assertFalse(Sale.objects.exists()); self.assertFalse(FinancialOperation.objects.exists())
