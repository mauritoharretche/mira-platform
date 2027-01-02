from unittest.mock import patch
from uuid import UUID,uuid4
from django.test import Client,TransactionTestCase,override_settings
from identity.guests import GuestCredential
from payments import checkout_contracts as contract
from payments.models import PaymentCommand
from storefront.tests.fixtures import prepare_storefront,guest,quote
from orders import customer
from orders.contracts import OrderAction

ORIGIN='http://127.0.0.1:3000'
@override_settings(ALLOWED_HOSTS=['testserver'],STOREFRONT_PUBLIC_ORIGIN=ORIGIN,
    CSRF_TRUSTED_ORIGINS=[ORIGIN],SESSION_COOKIE_SECURE=False,STOREFRONT_PROVIDER_CHECKOUT_ENABLED=True)
class ProviderCheckoutHTTPTests(TransactionTestCase):
    def setUp(self):
        _,_,_,self.variants,_=prepare_storefront(prefix='FIC-D-HTTP')
        self.client=Client(enforce_csrf_checks=True)
        self.token=self.client.get('/api/v1/storefront/csrf').json()['csrf_token']
        self.assertEqual(self.post('session',{}).status_code,200)
        self.principal=GuestCredential(self.client.cookies['mira_storefront_guest'].value)
        q=quote(self.principal,self.variants[0],'1','EACH')
        self.create_body={'operation_id':str(uuid4()),'payload':{'quote_id':q['id'],'channel':customer.CHANNEL,'method':'PICKUP'}}
    def post(self,path,body):return self.client.post('/api/v1/storefront/'+path,body,content_type='application/json',HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=self.token)
    def test_new_explicit_profile_frozen_and_old_receipt_replayed(self):
        r=self.post('checkout-orders',self.create_body);self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['result']['payment_profile'],contract.PROFILE)
        self.assertEqual(self.post('checkout-orders',self.create_body).json(),r.json())
        self.assertEqual(self.client.get('/api/v1/storefront/operations/'+self.create_body['operation_id']).json(),r.json())
        self.assertEqual(self.post('orders',self.create_body).status_code,409)
    def test_exact_http_start_recovery_and_security_headers(self):
        created=self.post('checkout-orders',self.create_body).json()['result'];id=created['id'];op=str(uuid4())
        body={'operation_id':op,'payload':{'expected_version':'1'}};url='orders/'+id+'/checkout'
        for key in ('amount_ars','currency','provider','owner_id','return_url','checkout_url'):
            self.assertEqual(self.post(url,{**body,'payload':{**body['payload'],key:'unexpected'}}).status_code,400)
        self.assertEqual(self.client.post('/api/v1/storefront/'+url,body,content_type='application/json',HTTP_ORIGIN=ORIGIN).status_code,403)
        contract.port.cache_clear();self.addCleanup(contract.port.cache_clear)
        result=self.post(url,body);self.assertEqual(result.status_code,200)
        self.assertEqual(result['Cache-Control'],'no-store');self.assertEqual(result['X-Robots-Tag'],'noindex, nofollow')
        self.assertEqual(self.client.get('/api/v1/storefront/checkout-operations/'+op).json()['receipt'],result.json()['receipt'])
        self.assertEqual(self.client.get('/api/v1/storefront/'+url+'?approved=true').status_code,400)
        for secret in ('payer','email','request_sha256','external_reference','receiver','idempotency_key','checkout_url'):
            self.assertNotIn(secret,result.content.decode())
        self.assertEqual(PaymentCommand.objects.count(),1)
        other=Client(enforce_csrf_checks=True);token=other.get('/api/v1/storefront/csrf').json()['csrf_token']
        other.post('/api/v1/storefront/session',{},content_type='application/json',HTTP_ORIGIN=ORIGIN,HTTP_X_CSRFTOKEN=token)
        self.assertEqual(other.get('/api/v1/storefront/checkout-operations/'+op).status_code,404)
        self.assertEqual(other.get('/api/v1/storefront/'+url).status_code,404)
    def test_default_disabled_and_no_payload_configuration(self):
        with override_settings(STOREFRONT_PROVIDER_CHECKOUT_ENABLED=False):
            self.assertEqual(self.post('checkout-orders',self.create_body).status_code,403)
        for key in ('payment_terms','provider','email'):
            self.assertEqual(self.post('checkout-orders',{**self.create_body,'payload':{**self.create_body['payload'],key:'unexpected'}}).status_code,400)
