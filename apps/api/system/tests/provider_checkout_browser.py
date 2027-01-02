"""PAY-03D workload inside the existing Django-owned LiveServer lifecycle.

Control is bounded test-process IPC, never an HTTP financial/control endpoint.
The driver changes only its own fictional peer and runs the authentic C pipeline.
"""
import json,os,re,secrets,shutil,socket,subprocess,tempfile,time
from copy import deepcopy
from pathlib import Path
from queue import Queue,Empty
from threading import Thread
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import UUID,uuid4
from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from .test_browser_workflow import assert_browser_database,_assert_browser_exit,_stop_owned_process
from .storefront_browser import read_guest_window,wait_guest_read_window


def run_provider_checkout_browser(test,*,password,frontend_origin):
    assert_browser_database(test)
    from storefront.tests.fixtures import prepare_storefront,publication_content
    from catalog.storefront import save_publication
    from orders.models import Order,OrderFunding
    from identity.models import GuestIdentity,GuestSession
    from inventory.models import StockMovement,PaidReservationCommitment
    from audit.models import OrderAuditEntry,PaymentAuditEntry
    from payments import checkout_contracts as contract,provider_reconciliation as worker
    from payments.models import ProviderBinding,PaymentCommand,ProviderApplication,ProviderReceipt
    from payments.provider_intake import receive
    from payments.tests.test_provider_reconciliation import notice
    from payments.webhook_auth import WebhookContext
    variants={}
    for project in ('desktop','mobile'):
        for case in ('journey','recovery'):
            preparer,_,_,items,_=prepare_storefront(prefix=f'FIC-D-{project}-{case}')
            variant=items[1 if case=='recovery' else 0];variants[project,case]=variant.pk
            current=__import__('catalog.models',fromlist=['StorefrontPublication']).StorefrontPublication.objects.get(product_id=variant.product_id)
            save_publication(principal=preparer,product_id=variant.product_id,expected_version=current.version,
                title=f'Proveedor ficticio {project} {case}',description='Alimento ficticio aislado. Sin datos reales.',
                published=True,featured=True,content=publication_content(variant,mass=case=='recovery'))
    baseline_movements=StockMovement.objects.count()
    artifacts=Path(tempfile.mkdtemp(prefix='mira-pay03d-browser-'));artifacts.chmod(0o700)
    print('PAY03D_BROWSER_ARTIFACTS='+str(artifacts),flush=True)
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(),current_setting('server_version')")
        database,server_version=cursor.fetchone()
    test.assertEqual(database,'test_mira')
    (artifacts/'native-database-preflight.json').write_text(json.dumps({'database':database,'server_version':server_version,'native_owner_pid':os.getpid(),'workers':1,'retries':0,'standalone_browser':False}))
    web=Path(settings.BASE_DIR).resolve().parents[1]/'apps/web'
    parsed=urlsplit(frontend_origin);test.assertEqual((parsed.scheme,parsed.hostname,parsed.path,parsed.query,parsed.fragment),('http','localhost','','',''))
    port=parsed.port;test.assertIsNotNone(port)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);probe.bind(('127.0.0.1',port))
    pnpm=shutil.which('pnpm');test.assertIsNotNone(pnpm)
    env={key:os.environ[key] for key in ('PATH','HOME','TMPDIR','PLAYWRIGHT_BROWSERS_PATH') if key in os.environ}
    env.update(MIRA_API_BASE_URL=test.live_server_url.replace('localhost','127.0.0.1'),NEXT_TELEMETRY_DISABLED='1',
        MIRA_E2E_BASE_URL=frontend_origin,MIRA_E2E_ARTIFACT_DIR=str(artifacts),MIRA_E2E_PASSWORD=password,
        MIRA_RUN_BROWSER_TESTS='1',MIRA_PROVIDER_CONTROL_DIR=str(artifacts))
    server=None;browser=None;browsers=[];reports=[];control_events=[]
    contract.port.cache_clear()
    with override_settings(STOREFRONT_PROVIDER_CHECKOUT_ENABLED=True,OPERATOR_PUBLIC_ORIGIN=frontend_origin,
        STOREFRONT_PUBLIC_ORIGIN=frontend_origin,CSRF_TRUSTED_ORIGINS=[frontend_origin],SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False):
        try:
            peer=contract.port().transport
            with (artifacts/'next.log').open('x') as log:
                server=subprocess.Popen([pnpm,'exec','next','start','--hostname','127.0.0.1','--port',str(port)],cwd=web,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                ready=time.monotonic()+30
                while time.monotonic()<ready:
                    test.assertIsNone(server.poll(),'PAY03D frontend exited')
                    try:
                        with urlopen(frontend_origin+'/login',timeout=1) as response:
                            if response.status==200:break
                    except OSError:time.sleep(.1)  # Bounded owned server readiness only.
                else:test.fail('PAY03D frontend readiness deadline exceeded')
                deadline=time.monotonic()+420
                for project in ('desktop','mobile'):
                    for case in ('journey','recovery'):
                        print('PAY03D_READ_BARRIER='+json.dumps(wait_guest_read_window(lambda:read_guest_window(test),deadline=deadline)),flush=True)
                        report=artifacts/f'playwright-{project}-{case}.json';reports.append(report)
                        fd=os.open(report,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
                        browser=subprocess.Popen([pnpm,'exec','playwright','test','provider-checkout.spec.ts',f'--project={project}',
                            '--grep',f'provider-checkout-{case}$','--reporter=list,json'],cwd=web,
                            env={**env,'MIRA_PROVIDER_CASE':case,'PLAYWRIGHT_JSON_OUTPUT_FILE':str(report)},stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,start_new_session=True)
                        browsers.append(browser);lines=Queue()
                        def consume(stream=browser.stdout):
                            for line in stream:lines.put(line)
                        reader=Thread(target=consume,daemon=True);reader.start()
                        with (artifacts/f'browser-{project}-{case}.log').open('x') as output:
                            while reader.is_alive() or not lines.empty() or browser.poll() is None:
                                test.assertLess(time.monotonic(),deadline,'PAY03D workload deadline')
                                try:line=lines.get(timeout=.2)
                                except Empty:continue
                                output.write(line.replace(password,'[REDACTED]'));output.flush()
                                marker='MIRA_PROVIDER_CONTROL='
                                if marker not in line:continue
                                raw=line.partition(marker)[2].strip();test.assertLess(len(raw),1000)
                                command=json.loads(raw);test.assertEqual(set(command),{'action','order_id','nonce'})
                                test.assertIn(command['action'],{'capture','expire'});test.assertRegex(command['nonce'],r'^[0-9a-f]{32}$')
                                assert_browser_database(test)
                                order=Order.objects.get(pk=UUID(command['order_id']),channel='ISOLATED_STOREFRONT',lines__variant_id=variants[project,case])
                                test.assertEqual(order.actor_id,'guest:'+str(order.guest_owner_id))
                                if command['action']=='expire':
                                    GuestIdentity.objects.filter(pk=order.guest_owner_id).update(invalidated_at=timezone.now())
                                    GuestSession.objects.filter(owner_id=order.guest_owner_id).update(invalidated_at=timezone.now())
                                else:
                                    binding=ProviderBinding.objects.get(intent__order_id=order.pk)
                                    attempt=binding.attempts.get();resource=deepcopy(next(v for v in peer.resources.values() if v['external_reference']==attempt.external_reference))
                                    resource.update(status='processed',status_detail='accredited',total_paid_amount=resource['total_amount'])
                                    resource['transactions']={'payments':[{'id':'PAY'+uuid4().hex.upper(),'amount':resource['total_amount'],'paid_amount':resource['total_amount'],'status':'processed','status_detail':'accredited'}]}
                                    with peer._lock:peer.resources[resource['id']]=resource
                                    context=WebhookContext(contract.terms(),'fictional-webhook-test-material-2026')
                                    receive(**notice(context,resource=resource['id'],reference=resource['external_reference']))
                                    test.assertEqual(worker.run_once(context=context,port=contract.port()),'DONE')
                                control_events.append({'project':project,'case':case,'action':command['action'],'order_id':str(order.pk)})
                                fd=os.open(artifacts/(command['nonce']+'.ack'),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
                        _assert_browser_exit(test,browser,report,artifacts);_stop_owned_process(browser);browser=None
                        print(f'PAY03D_BROWSER_CASE_PASS={project}:{case}',flush=True)
        finally:
            try:_stop_owned_process(browser)
            finally:_stop_owned_process(server)
            for path in reports:path.unlink(missing_ok=True)
            for path in artifacts.glob('playwright-results/**/error-context*.md'):path.unlink()
            with socket.socket() as probe:released=probe.connect_ex(('127.0.0.1',port))!=0
            test.assertTrue(released,'PAY03D frontend port not released')
            (artifacts/'lifecycle.json').write_text(json.dumps({'frontend_stopped':server is None or server.poll() is not None,
                'browsers_stopped':all(p.poll() is not None for p in browsers),'frontend_port_released':released}))
            contract.port.cache_clear()
    ids=list(variants.values());orders=Order.objects.filter(lines__variant_id__in=ids).distinct();test.assertEqual(orders.count(),4)
    test.assertEqual(StockMovement.objects.count(),baseline_movements)
    for order in orders:
        funding=OrderFunding.objects.get(order=order);test.assertEqual((funding.state,funding.secured_ars),('COVERED',order.total_ars))
        binding=ProviderBinding.objects.get(intent__order_id=order.pk);command=PaymentCommand.objects.get(intent=binding.intent)
        test.assertEqual(command.state,'CAPTURED');test.assertEqual(ProviderApplication.objects.filter(intent=binding.intent,kind='APPLIED').count(),1)
        test.assertTrue(PaidReservationCommitment.objects.filter(reservation_id=order.reservation_id).exists())
        for event in binding.intent.events.all():test.assertTrue(PaymentAuditEntry.objects.filter(event_id=event.pk,actor_id=event.actor_id).exists())
        for event in order.events.all():test.assertTrue(OrderAuditEntry.objects.filter(event_id=event.pk,actor_id=event.actor_id).exists())
    test.assertEqual([r.method for r in peer.requests].count('POST'),4)
    (artifacts/'persistence.json').write_text(json.dumps({'orders':4,'captures':4,'provider_posts':4,'no_stock_movements':True,'audit_matched':True,'controls':control_events}))
    print('PAY03D_BROWSER_PERSISTENCE_PASS=4 orders/captures,4 provider POSTs,original paid allocations,Audit matched; no new stock movements',flush=True)
