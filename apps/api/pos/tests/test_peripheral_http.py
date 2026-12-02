from uuid import UUID,uuid4
from django.contrib.auth.models import Permission
from django.test import TestCase
from pos import peripherals as p
from pos.models import PeripheralDevice,PeripheralJob
from .fixtures import cashier,PASSWORD
from identity.tests.test_http_authentication import operator_client,sign_in
from .test_financial import FinancialFixture
PREFIX='/api/v1/operator/'

class PeripheralHttpTests(FinancialFixture,TestCase):
    def setUp(self):
        super().setUp();self.client=operator_client();self.csrf=sign_in(self.client,username=self.user.username,password=PASSWORD).json()["csrf_token"]

    def get(self,url):return self.client.get(url,secure=True)

    def post(self,url,payload,**kwargs):return self.client.post(url,payload,secure=True,HTTP_X_CSRFTOKEN=self.csrf,**kwargs)

    def test_strict_configuration_and_own_session_context(self):
        payload={'operation_id':str(uuid4()),'register_id':self.register['id'],'code':'FIC-HTTP','kind':'PRINTER','resolution_mg':'1'}
        response=self.post(PREFIX+'pos/peripherals',payload,content_type='application/json');self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['device']['provenance'],'SIMULATED');self.assertFalse(response.json()['device']['physically_verified'])
        self.assertEqual(self.post(PREFIX+'pos/peripherals',{**payload,'operation_id':str(uuid4()),'code':'FIC-BAD','serial_command':'unapproved'},content_type='application/json').status_code,400)
        self.assertEqual(PeripheralDevice.objects.count(),1)
        session=self.get(PREFIX+'auth/session').json();self.assertEqual(session['actor_id'],str(self.user.pk));self.assertNotIn('username',session)

    def test_denial_before_payload_or_record_existence(self):
        self.user.user_permissions.clear()
        for path in ['pos/peripherals','pos/measurements','pos/outputs','pos/peripherals/invalid/connection','pos/outputs/invalid/resolve','pos/sales/invalid/receipt','catalog/pos-lookups','pos/label-profiles']:
            self.assertEqual(self.post(PREFIX+path,{'unexpected':'fictional'},content_type='application/json').status_code,403,path)
        for path in ['pos/peripherals','pos/peripheral-operations/invalid','pos/scans?code=fictional','pos/sales/invalid/receipt']:
            self.assertEqual(self.get(PREFIX+path).status_code,403,path)
        self.assertFalse(PeripheralDevice.objects.exists())

    def test_peripheral_actions_do_not_grant_drawer_or_inventory_privileges(self):
        self.user.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename='open_drawer'))
        self.assertEqual(self.post(PREFIX+'pos/outputs',{'kind':'DRAWER','device_id':'invalid'},content_type='application/json').status_code,403)
        self.assertEqual(self.get(PREFIX+'inventory/locations').status_code,403);self.assertFalse(PeripheralJob.objects.exists())

    def test_other_operator_lookup_is_not_disclosed(self):
        result=p.configure(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),code='FIC-OWNER',kind='PRINTER',resolution_mg=1)
        user,_=cashier('fictional-other-peripheral');user.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename='supervise_cash'));self.csrf=sign_in(self.client,username=user.username,password=PASSWORD).json()["csrf_token"]
        self.assertEqual(self.get(PREFIX+'pos/peripheral-operations/'+result['operation_id']).status_code,404)
        self.assertEqual(self.get(PREFIX+'pos/peripherals').json()['devices'],[])

    def test_revocation_prevents_commands_and_recovery(self):
        result=p.configure(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),code='FIC-REVOKE',kind='PRINTER',resolution_mg=1)
        self.user.user_permissions.remove(*Permission.objects.filter(content_type__app_label='pos',codename__in=['manage_peripheral','read_peripheral']))
        self.assertEqual(self.get(PREFIX+'pos/peripheral-operations/'+result['operation_id']).status_code,403)
        self.assertEqual(self.post(PREFIX+'pos/peripherals',{},content_type='application/json').status_code,403)

    def test_session_expiration_never_permits_lookup(self):
        self.client.logout();response=self.get(PREFIX+'pos/peripherals');self.assertEqual(response.status_code,403);self.assertEqual(response.json()['error']['code'],'authentication_required')
