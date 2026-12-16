from uuid import uuid4, UUID
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from identity.application import require_capability
from identity.contracts import Capability, AccessDenied
from identity.tests.test_http_authentication import make_operator,operator_client,sign_in,csrf,PREFIX
from catalog import storefront
from .fixtures import prepare_storefront, publication_content, guest, quote, create, customer_staff
from orders import customer


class StorefrontPermissionTests(TestCase):
    def setUp(self):
        self.preparer,_,_,self.variants,self.publications=prepare_storefront()
        self.user=make_operator(permissions=())
        self.client=operator_client();self.assertEqual(sign_in(self.client).status_code,200)

    def test_new_staff_signals_are_independent_direct_group_and_revoked(self):
        pairs=[(Capability.STOREFRONT_EDIT,'catalog','storefront_edit'),(Capability.STOREFRONT_PREVIEW,'catalog','storefront_preview'),
            (Capability.STOREFRONT_PUBLISH,'catalog','storefront_publish')]+[(getattr(Capability,'CUSTOMER_'+a.upper()),'orders','customer_'+a) for a in ('read','prepare','ready','fulfill','cancel','reconcile','recover')]
        for capability,app,code in pairs:
            with self.subTest(capability=capability):
                permission=Permission.objects.get(content_type__app_label=app,codename=code)
                self.assertNotIn(capability.value,self.client.get(PREFIX+'/auth/session',secure=True).json()['capabilities'])
                self.user.user_permissions.add(permission)
                require_capability(principal=self.user,capability=capability)
                self.assertIn(capability.value,self.client.get(PREFIX+'/auth/session',secure=True).json()['capabilities'])
                self.user.user_permissions.remove(permission)
                with self.assertRaises(AccessDenied):require_capability(principal=self.user,capability=capability)
                group=Group.objects.create(name='fictional-'+code);group.permissions.add(permission);self.user.groups.add(group)
                require_capability(principal=self.user,capability=capability)
                self.user.groups.remove(group)
                with self.assertRaises(AccessDenied):require_capability(principal=self.user,capability=capability)

    def test_authorizes_before_invalid_identifiers_or_request_shape(self):
        for path in ('/customer-orders/not-a-uuid','/customer-orders/operations/not-a-uuid','/catalog/products/not-a-uuid/storefront'):
            self.assertEqual(self.client.get(PREFIX+path,secure=True).status_code,403)
        for path in ('/customer-orders/not-a-uuid/prepare','/catalog/products/not-a-uuid/storefront'):
            self.assertEqual(self.client.post(PREFIX+path,{'unapproved':'field'},content_type='application/json',secure=True,HTTP_X_CSRFTOKEN=csrf(self.client)).status_code,403)

    def test_edit_permission_never_publishes_or_reads_without_independent_capability(self):
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label='catalog',codename='storefront_edit'))
        with self.assertRaises(AccessDenied):storefront.preview_publication(principal=self.user,product_id=self.variants[0].product_id)
        with self.assertRaises(AccessDenied):storefront.save_publication(principal=self.user,product_id=uuid4(),expected_version=None,
            title='No publicar',description='Ficticio',published=True,featured=False,content=publication_content(self.variants[0]))
        with self.assertRaises(AccessDenied):storefront.save_publication(principal=self.user,product_id=self.variants[0].product_id,expected_version=1,
            title='No retirar',description='Ficticio',published=False,featured=False,content=publication_content(self.variants[0]))

    def test_customer_staff_read_does_not_grant_prepare_or_internal_orders(self):
        principal=customer_staff('fictional-web-only-read',permissions=['customer_read'])
        visitor=guest();created=create(visitor,quote(visitor,self.variants[0]))['result']
        self.assertEqual(customer.read_order(principal=principal,order_id=UUID(created['id']))['state'],'RESERVED')
        with self.assertRaises(AccessDenied):customer.execute(principal=principal,action=customer.OrderAction.READY,operation_id=uuid4(),payload={})
        from orders.application import read_order
        with self.assertRaises(AccessDenied):read_order(principal=principal,order_id=UUID(created['id']))
