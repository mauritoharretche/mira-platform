from unittest.mock import patch
from uuid import uuid4
from django.conf import settings
from django.test import TestCase, Client, override_settings, SimpleTestCase
from django.db import connection
from identity.guests import GuestCredential, guest_owner
from .fixtures import prepare_storefront

ORIGIN='http://127.0.0.1:3000'


@override_settings(ALLOWED_HOSTS=['testserver','localhost','127.0.0.1'], STOREFRONT_PUBLIC_ORIGIN=ORIGIN, CSRF_TRUSTED_ORIGINS=[ORIGIN], SESSION_COOKIE_SECURE=False)
class StorefrontHTTPTests(TestCase):
    def setUp(self):
        self.preparer, _, _, self.variants, self.publications = prepare_storefront()
        self.client=Client(enforce_csrf_checks=True)
        csrf=self.client.get('/api/v1/storefront/csrf')
        self.assertEqual(csrf.status_code,200)
        self.token=csrf.json()['csrf_token']

    def post(self,path,data,client=None,**headers):
        return (client or self.client).post('/api/v1/storefront/'+path,data,content_type='application/json',
            HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=self.token,**headers)

    def session(self):
        result=self.post('session',{})
        self.assertEqual(result.status_code,200)
        return result

    def test_guest_cookie_and_native_csrf_are_distinct_from_operator(self):
        self.assertNotIn(settings.CSRF_COOKIE_NAME,self.client.cookies)
        result=self.session();cookie=result.cookies['mira_storefront_guest']
        self.assertTrue(cookie['httponly']);self.assertEqual(cookie['samesite'],'Lax')
        self.assertEqual(cookie['path'],'/api/v1/storefront/')
        self.assertNotIn('token',result.json());self.assertNotIn(settings.SESSION_COOKIE_NAME,result.cookies)
        self.assertEqual(self.client.get('/api/v1/operator/auth/session').json()['authenticated'],False)
        self.assertEqual(self.client.get('/api/v1/storefront/session').json()['owner_id'],result.json()['owner_id'])
        self.assertEqual(result['Cache-Control'],'no-store');self.assertEqual(result['X-Robots-Tag'],'noindex, nofollow')

    def test_csrf_origin_host_and_content_type_denial(self):
        self.assertEqual(self.client.post('/api/v1/storefront/session',{},content_type='application/json',HTTP_ORIGIN=ORIGIN).status_code,403)
        self.assertEqual(self.client.post('/api/v1/storefront/session',{},content_type='application/json',HTTP_ORIGIN='http://localhost:4444',HTTP_X_CSRFTOKEN=self.token).status_code,403)
        self.assertEqual(self.client.post('/api/v1/storefront/session',{},HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=self.token).status_code,403)
        self.assertEqual(self.client.get('/api/v1/storefront/catalog',HTTP_HOST='evil.example').status_code,400)

    def test_operator_csrf_cookie_cannot_authorize_guest_post(self):
        from django.middleware.csrf import _get_new_csrf_string, _mask_cipher_secret
        secret=_get_new_csrf_string()
        self.client.cookies[settings.CSRF_COOKIE_NAME]=secret
        self.client.cookies.pop('mira_storefront_csrf')
        result=self.client.post('/api/v1/storefront/session',{},content_type='application/json',HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=_mask_cipher_secret(secret))
        self.assertEqual(result.status_code,403)

    def test_guest_session_cannot_open_operator_surface(self):
        self.session()
        for path in ('orders','customer-orders','catalog/products/'+str(self.variants[0].product_id)+'/storefront'):
            self.assertEqual(self.client.get('/api/v1/operator/'+path).status_code,403)
        self.assertEqual(self.post('orders',{'operation_id':str(uuid4()),'payload':{}}).status_code,400)

    def test_http_quote_create_lookup_and_cross_guest_denial(self):
        self.session()
        op=str(uuid4())
        quoted=self.post('quotes',{'operation_id':op,'payload':{'lines':[{'variant_id':str(self.variants[0].pk),'quantity':'1','unit':'EACH'}]}})
        self.assertEqual(quoted.status_code,200);self.assertEqual(quoted.json()['outcome'],'COMMITTED')
        quote=quoted.json()['result'];operation=str(uuid4())
        created=self.post('orders',{'operation_id':operation,'payload':{'quote_id':quote['id'],'channel':'ISOLATED_STOREFRONT','method':'PICKUP'}})
        self.assertEqual(created.status_code,200);self.assertEqual(created.json()['outcome'],'COMMITTED')
        self.assertEqual(self.client.get('/api/v1/storefront/operations/'+operation).json(),created.json())
        self.assertNotIn('actor_id',created.json());self.assertNotIn('allocations',str(created.json()))
        second=Client(enforce_csrf_checks=True)
        second_token=second.get('/api/v1/storefront/csrf').json()['csrf_token']
        second.post('/api/v1/storefront/session',{},content_type='application/json',HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=second_token)
        for path in ('orders/'+created.json()['result']['id'],'quotes/'+quote['id'],'operations/'+operation):
            self.assertEqual(second.get('/api/v1/storefront/'+path).status_code,404)

    def test_session_rotation_and_no_fixation(self):
        self.client.cookies['mira_storefront_guest']='attacker-selected-token'
        old=self.session();original=self.client.cookies['mira_storefront_guest'].value
        rotated=self.post('session/rotate',{})
        self.assertEqual(rotated.json()['owner_id'],old.json()['owner_id'])
        self.assertNotEqual(original,self.client.cookies['mira_storefront_guest'].value)
        with self.assertRaises(PermissionError): guest_owner(principal=GuestCredential(original))
        self.assertEqual(self.post('session/logout',{}).status_code,200)
        self.assertEqual(self.client.get('/api/v1/storefront/session').status_code,403)

    def test_query_bounds_and_private_cache(self):
        for suffix in ('?unknown=x','?query=a&query=b','?query='+('a'*91),'?sort=cost','?after=999'):
            response=self.client.get('/api/v1/storefront/catalog'+suffix)
            self.assertEqual(response.status_code,400);self.assertEqual(response['Cache-Control'],'no-store')
        response=self.client.get('/api/v1/storefront/products/'+self.publications[0]['slug'])
        self.assertEqual(response.status_code,200);self.assertNotIn('internal',str(response.json()))


class StorefrontFailClosedTests(SimpleTestCase):
    def test_disabled_setting_denies_before_sql_or_session(self):
        with override_settings(STOREFRONT_TEST_ENABLED=False):
            for path in ('/api/v1/storefront/catalog','/api/v1/storefront/session','/api/v1/operator/customer-orders'):
                self.assertEqual(Client().get(path).status_code,404)

    def test_non_native_environment_cannot_enable_storefront(self):
        import os
        with patch.dict(os.environ,{'DJANGO_SETTINGS_MODULE':'config.settings.operational_test'}),override_settings(STOREFRONT_TEST_ENABLED=True):
            self.assertEqual(Client().get('/api/v1/storefront/catalog').status_code,404)


class IndependentStorefrontProcessTests(SimpleTestCase):
    def test_native_settings_without_runner_cannot_open_any_new_surface(self):
        import os, subprocess, sys, json
        from pathlib import Path
        env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR') if k in os.environ}
        env.update(DJANGO_SETTINGS_MODULE='config.settings.test',DJANGO_SECRET_KEY='fictional-independent',POSTGRES_DB='mira',
            POSTGRES_USER='fictional',POSTGRES_PASSWORD='fictional-independent',POSTGRES_HOST='127.0.0.1',POSTGRES_PORT='55432')
        worker='import sys;sys.path.insert(0,'+repr(str(settings.BASE_DIR))+')\n'+'''
import django,json
from unittest.mock import patch
django.setup()
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import Client
paths=['/api/v1/storefront/'+p for p in ('csrf','session','session/rotate','session/logout','catalog','categories','products/invalid','estimate','quotes','quotes/invalid','orders','orders/invalid','operations/invalid')]
paths+=['/api/v1/operator/catalog/products/invalid/storefront','/api/v1/operator/customer-orders','/api/v1/operator/customer-orders/invalid','/api/v1/operator/customer-orders/operations/invalid']+['/api/v1/operator/customer-orders/invalid/'+p for p in ('prepare','ready','fulfill','cancel','reconcile')]
with patch.object(BaseDatabaseWrapper,'ensure_connection',side_effect=AssertionError('No SQL permitted')) as db,patch('django.contrib.sessions.middleware.SessionMiddleware.process_request',side_effect=AssertionError('No session calls')) as session:
 client=Client()
 for p in paths:
  assert client.get(p).status_code==404
  assert client.post(p,{},content_type='application/json').status_code==404
 db.assert_not_called();session.assert_not_called()
print(json.dumps({'rejected':len(paths)*2,'connections':0,'session_calls':0}))
'''
        process=subprocess.run([sys.executable,'-I','-B','-c',worker],cwd=settings.BASE_DIR,env=env,capture_output=True,text=True,timeout=20)
        # -I deliberately omits cwd; insert the trusted API path explicitly without environment imports.
        if process.returncode:
            self.fail('Independent storefront isolation subprocess failed')
        self.assertEqual(json.loads(process.stdout),{'rejected':44,'connections':0,'session_calls':0})


@override_settings(ALLOWED_HOSTS=['testserver'],STOREFRONT_PUBLIC_ORIGIN=ORIGIN,CSRF_TRUSTED_ORIGINS=[ORIGIN])
class SeparateStaffSessionTests(TestCase):
    def test_authenticated_staff_session_never_substitutes_for_guest_credential(self):
        from django.contrib.auth import get_user_model
        user=get_user_model().objects.create_superuser(username='fictional-staff-not-guest',password='fictional-test-only')
        client=Client(enforce_csrf_checks=True);client.force_login(user)
        token=client.get('/api/v1/storefront/csrf').json()['csrf_token']
        response=client.post('/api/v1/storefront/quotes',{'operation_id':str(uuid4()),'payload':{}},content_type='application/json',HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code,403)
