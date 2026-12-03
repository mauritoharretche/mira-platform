import os
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import TestCase

from identity.contracts import AccessDenied
from orders import application
from orders.safety import destination_metadata_safe
from orders.models import OrderOperation
from pos.tests.fixtures import prepare_catalog_stock
from system.http import _orders_destination_is_safe
from identity.tests.test_http_authentication import operator_client, sign_in
from .fixtures import operator, PASSWORD, quote, create

PREFIX = '/api/v1/operator/orders'


class OrderHTTPTests(TestCase):
    def setUp(self):
        _, _, _, self.variants = prepare_catalog_stock(prefix='FIC-ORDER-HTTP')
        self.user, self.actor = operator()
        self.client = operator_client()
        self.token = sign_in(self.client, username=self.user.username, password=PASSWORD).json()['csrf_token']

    def post(self, path, action_payload, operation_id=None):
        return self.client.post(PREFIX + path, {'operation_id': str(operation_id or uuid4()), 'payload': action_payload},
            content_type='application/json', secure=True, HTTP_X_CSRFTOKEN=self.token)

    def test_real_http_quote_create_read_and_explicit_rejection(self):
        payload = {'lines': [{'variant_id': str(self.variants[0].pk), 'quantity': '1', 'unit': 'EACH'}]}
        quoted = self.post('/quotes', payload)
        self.assertEqual(quoted.status_code, 200)
        created = self.post('', {'quote_id': quoted.json()['result']['id'], 'channel': 'INTERNAL_OPERATOR', 'method': 'PICKUP'})
        self.assertEqual(created.status_code, 200)
        order = created.json()['result']
        self.assertEqual(self.client.get(PREFIX + '/' + order['id'], secure=True).status_code, 200)
        rejected = self.post('/' + order['id'] + '/fulfill', {'order_id': order['id'], 'expected_version': order['version']})
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()['rejection']['status'], 'REJECTED')
        self.assertFalse(OrderOperation.objects.filter(pk=rejected.json()['rejection']['operation_id']).exists())
        self.assertEqual(self.client.get(PREFIX + '/operations/' + created.json()['operation_id'], secure=True).json(), created.json())

    def test_csrf_and_method_restrictions_remain_enforced(self):
        denied = self.client.post(PREFIX + '/quotes', {}, content_type='application/json', secure=True)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()['error']['code'], 'csrf_failed')
        self.assertEqual(self.client.patch(PREFIX, '{}', content_type='application/json', secure=True, HTTP_X_CSRFTOKEN=self.token).status_code, 405)

    def test_capability_denial_precedes_invalid_identifiers_and_payload(self):
        self.user.user_permissions.clear()
        response = self.post('/invalid/prepare', {'unexpected': 'fictional'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error']['code'], 'access_denied')

    def test_session_capabilities_direct_group_and_revocation(self):
        self.user.user_permissions.clear()
        permission = Permission.objects.get(content_type__app_label='orders', codename='read')
        group = Group.objects.create(name='fictional-orders-read-group'); group.permissions.add(permission); self.user.groups.add(group)
        session = self.client.get('/api/v1/operator/auth/session', secure=True).json()
        self.assertIn('orders.read', session['capabilities']); self.assertNotIn('orders.create', session['capabilities'])
        self.assertEqual(self.client.get(PREFIX, secure=True).status_code, 200)
        self.assertEqual(self.post('/quotes', {}).status_code, 403)
        self.user.groups.clear()
        self.assertEqual(self.client.get(PREFIX, secure=True).status_code, 403)

    def test_reads_are_actor_scoped_and_query_contract_is_bounded(self):
        _, other = operator('fictional-orders-http-other')
        order = create(other, quote(other, self.variants[:1]))
        self.assertEqual(self.client.get(PREFIX + '/' + order['id'], secure=True).status_code, 404)
        self.assertEqual(self.client.get(PREFIX + '?search=a&search=b', secure=True).status_code, 400)
        self.assertEqual(self.client.get(PREFIX + '?unexpected=1', secure=True).status_code, 400)
        self.assertEqual(self.client.get(PREFIX, secure=True).json()['items'], [])

    def test_unsafe_metadata_rejected_before_sessions_or_any_connection(self):
        original = deepcopy(settings.DATABASES['default'])
        cases = [dict(original, HOST='db.invalid'), dict(original, PORT='5433'), dict(original, NAME='mira'),
            dict(original, TEST={'NAME': 'other'}), dict(original, TEST={'NAME': 'test_mira', 'MIRROR': 'other'}),
            dict(original, OPTIONS={'service': 'fictional'}), dict(original, OPTIONS={'options': '-c search_path=other'})]
        for destination in cases:
            with self.subTest(destination_keys=list(destination)), self.assertNumQueries(0), patch.dict(settings.DATABASES, {'default': destination}), patch.object(BaseDatabaseWrapper, 'ensure_connection', side_effect=AssertionError('Unsafe connection refused')) as connect:
                self.assertEqual(self.client.get(PREFIX, secure=True).status_code, 503)
                with self.assertRaises(AccessDenied): application.list_orders(principal=self.actor)
                connect.assert_not_called()
        for module in ('config.settings.operational_test', 'config.settings.staging', 'config.settings.production'):
            with self.subTest(module=module), self.assertNumQueries(0), patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': module}):
                self.assertEqual(self.client.get(PREFIX, secure=True).status_code, 503)
                with self.assertRaises(AccessDenied): application.list_orders(principal=self.actor)

    def test_native_ports_predicates_match_without_connecting_unknown_destinations(self):
        for port in ('5432', '55432'):
            valid = {**deepcopy(settings.DATABASES['default']), 'PORT': port}
            with self.subTest(port=port), patch.dict(settings.DATABASES, {'default': valid}), patch.object(connection, 'settings_dict', valid), patch.object(BaseDatabaseWrapper, 'ensure_connection', side_effect=AssertionError('Metadata must not connect')) as connect:
                self.assertTrue(destination_metadata_safe()); self.assertTrue(_orders_destination_is_safe())
                connect.assert_not_called()

    def test_ambient_routing_denied_without_queries(self):
        for key in ('PGSERVICE', 'PGSERVICEFILE', 'PGDATABASE', 'PGHOST', 'PGPORT', 'PGOPTIONS'):
            with self.subTest(key=key), self.assertNumQueries(0), patch.dict(os.environ, {key: 'fictional-unapproved'}):
                self.assertFalse(destination_metadata_safe()); self.assertFalse(_orders_destination_is_safe())
                self.assertEqual(self.client.get(PREFIX, secure=True).status_code, 503)
