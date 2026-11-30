from uuid import uuid4
from django.contrib.auth.models import Permission,Group
from django.test import TestCase
from identity.tests.test_http_authentication import operator_client,sign_in
from pos.models import Sale,FinancialOperation
from .test_financial import FinancialFixture
from .fixtures import PASSWORD

PREFIX='/api/v1/operator/pos'


class FinancialHttpTests(FinancialFixture,TestCase):
    def setUp(self):
        super().setUp();self.client=operator_client();self.csrf=sign_in(self.client,username=self.user.username,password=PASSWORD).json()['csrf_token']

    def post(self,path,data,csrf=True):
        return self.client.post(PREFIX+path,data,content_type='application/json',secure=True,**({'HTTP_X_CSRFTOKEN':self.csrf} if csrf else {}))

    def payload(self):
        q=self.quote()
        return {'operation_id':str(uuid4()),'session_id':self.session['id'],'quote_id':q['id'],'tenders':[{'kind':'CASH','applied_ars':'100.00','received_ars':'200.00'}]}

    def test_real_csrf_settle_lookup_preview_return_and_financial_history(self):
        data=self.payload();self.assertEqual(self.post('/settlements',data,False).status_code,403)
        r=self.post('/settlements',data);self.assertEqual(r.status_code,200,r.json());sale=r.json()['sale'];settlement=r.json()['settlement']
        self.assertEqual(self.client.get(PREFIX+'/financial-operations/'+data['operation_id'],secure=True).json(),r.json())
        self.assertEqual(self.client.get(PREFIX+'/financial-history',secure=True).json()['items'][0]['sale_id'],sale['id'])
        lines=[{'line_id':sale['lines'][0]['line_id'],'quantity':'1','unit':'EACH','disposition':'PENDING_INSPECTION','location_id':str(self.location.pk)}]
        preview=self.post('/sales/'+sale['id']+'/return-preview',{'lines':lines});self.assertEqual(preview.status_code,200,preview.json())
        before=FinancialOperation.objects.count()
        self.assertEqual(self.post('/sales/'+sale['id']+'/return-preview',{'lines':lines}).json(),preview.json());self.assertEqual(FinancialOperation.objects.count(),before)
        result=self.post('/returns',{'operation_id':str(uuid4()),'session_id':self.session['id'],'sale_id':sale['id'],'lines':lines,'refunds':[{'tender_id':settlement['tenders'][0]['id'],'amount_ars':'100.00'}],'expected_return_state':preview.json()['expected_return_state'],'reason':'Fictional inspected later'})
        self.assertEqual(result.status_code,200,result.json());self.assertEqual(result.json()['return']['lines'][0]['stock_trace'][0]['status'],'QUARANTINE')
        self.reconcile_financial()

    def test_session_open_deposit_blind_count_review_close_and_permissions(self):
        session=self.session['id']
        move=self.post('/sessions/'+session+'/movements',{'operation_id':str(uuid4()),'kind':'DEPOSIT','amount_ars':'1.00','reason':'Fictional float','expected_version':'1'});self.assertEqual(move.status_code,200,move.json())
        counted=self.post('/sessions/'+session+'/counts',{'operation_id':str(uuid4()),'counted_ars':'1000.00','expected_version':'2'});self.assertEqual(counted.status_code,200,counted.json())
        read=self.client.get(PREFIX+'/sessions/'+session,secure=True).json();self.assertEqual(read['review']['variance_ars'],'-1.00')
        self.user.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename='close_cash_session'))
        payload={'operation_id':str(uuid4()),'count_id':counted.json()['count']['id'],'expected_version':'3','reason':'Fictional variance'}
        self.assertEqual(self.post('/sessions/'+session+'/close',payload).status_code,403)
        group=Group.objects.create(name='Fictional close reviewers');group.permissions.add(Permission.objects.get(content_type__app_label='pos',codename='close_cash_session'));self.user.groups.add(group)
        self.assertEqual(self.post('/sessions/'+session+'/close',payload).status_code,200)
        group.permissions.clear();self.assertNotIn('pos.close_cash_session',self.client.get('/api/v1/operator/auth/session',secure=True).json()['capabilities'])
        self.assertNotIn('inventory.consume_reservation',self.client.get('/api/v1/operator/auth/session',secure=True).json()['capabilities'])

    def test_all_capabilities_deny_before_payload_or_identifier_existence(self):
        self.user.user_permissions.clear()
        for path in ['/registers','/sessions','/sessions/invalid','/financial-operations/invalid','/sales/invalid/financials','/return-locations','/financial-history']:
            self.assertEqual(self.client.get(PREFIX+path,secure=True).status_code,403,path)
        for path in ['/registers','/sessions','/settlements','/returns','/sessions/invalid/movements','/sessions/invalid/counts','/sessions/invalid/close','/sales/invalid/return-preview']:
            self.assertEqual(self.post(path,{'unexpected':True}).status_code,403,path)

    def test_partial_permissions_session_signals_and_legacy_denied(self):
        keep=['settle_sale','quote_sale','read_cash_session','recover_financial_operation']
        self.user.user_permissions.set(Permission.objects.filter(content_type__app_label='pos',codename__in=keep))
        capabilities=self.client.get('/api/v1/operator/auth/session',secure=True).json()['capabilities']
        self.assertIn('pos.settle_sale',capabilities);self.assertNotIn('pos.move_cash',capabilities)
        self.assertEqual(self.post('/sales',{'unexpected':True}).status_code,403)
        result=self.post('/settlements',self.payload());self.assertEqual(result.status_code,200,result.json())
        self.user.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename='settle_sale'))
        self.assertEqual(self.post('/settlements',{'unexpected':True}).status_code,403)

    def test_strict_unknown_fields_non_strings_precision_and_duplicate_query(self):
        data=self.payload()
        for bad in [True,1,1.1,'1e2','100.001','-1.00']:
            with self.subTest(value=bad):
                payload={**data,'tenders':[{'kind':'CASH','applied_ars':bad,'received_ars':'100.00'}]}
                self.assertEqual(self.post('/settlements',payload).status_code,400)
        self.assertEqual(self.post('/settlements',{**data,'provider_authorization':'fictional-forbidden'}).status_code,400)
        self.assertEqual(self.client.get(PREFIX+'/financial-history?after=a&after=b',secure=True).status_code,400)
        self.assertFalse(Sale.objects.exists())
