"""Additional WEB-01 workload owned by the existing native LiveServer test.

Called after the original 27+27 scenarios and every persistence assertion passed.
Never clears throttle windows, replaces the runner, or launches standalone tests.
"""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from uuid import UUID
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from .test_browser_workflow import (assert_browser_database, _assert_browser_exit,
    _read_global_login_window, _wait_for_login_capacity, _stop_owned_process)


# A batch begins with the real read window naturally expired. The expanded
# financial journey must not exhaust another case's 120/60s guest read budget.
# This is test scheduling only: no production limit or throttle row is changed.
def wait_guest_read_window(read_window, *, deadline, now=None, monotonic=time.monotonic, wait=time.sleep):
    from django.utils import timezone
    now = now or timezone.now
    started = monotonic()
    barrier_deadline = min(deadline, started + 65)
    original = read_window()
    def capacity(window):
        if window is None: return 120, 0.0
        if (not isinstance(window, tuple) or len(window) != 2 or type(window[0]) is not int
                or not 1 <= window[0] <= 120 or not timezone.is_aware(window[1])):
            raise AssertionError('Invalid native guest read budget')
        remaining = (window[1] - now()).total_seconds()
        if remaining > 60: raise AssertionError('Contradictory guest read expiry')
        return (120 if remaining <= 0 else 120-window[0]), max(remaining, 0.0)
    before, remaining = capacity(original)
    while remaining > 0:
        if monotonic()+remaining > barrier_deadline:
            raise AssertionError('Native guest read window deadline exceeded')
        wait(remaining)  # Exact stored expiry, never a fixed test sleep or POST retry.
        current = read_window()
        if current != original: raise AssertionError('Competing guest read activity during native barrier')
        _, remaining = capacity(current)
    return {'limit': 120, 'before_available': before, 'after_available': 120,
            'waited_seconds': monotonic()-started}


def read_guest_window(test):
    assert_browser_database(test)
    from django.utils.crypto import salted_hmac
    from identity.models import GuestAttemptWindow
    key = salted_hmac('mira.storefront.resource', 'read:session', algorithm='sha256').hexdigest()
    row = GuestAttemptWindow.objects.filter(pk=key).values_list('attempts', 'expires_at').first()
    return row


def run_storefront_browser(test, *, password, build=False, frontend_origin=None):
    assert_browser_database(test)
    from storefront.tests.fixtures import prepare_storefront, publication_content
    from catalog.storefront import save_publication
    from catalog.models import StorefrontPublication
    from identity.models import GuestIdentity
    from orders.models import Order, OrderEvent, OrderOperation, OrderMeasurement
    from audit.models import OrderAuditEntry, CatalogStorefrontAuditEntry, InventoryMovementAuditEntry
    from inventory.models import StockPosition, StockMovement, StockLotBalance, StockReservation
    from pos.models import Sale, FinancialOperation
    baseline_financial=(Sale.objects.count(),FinancialOperation.objects.count())
    baseline_guest=GuestIdentity.objects.count()
    variants=[];actors={};categories=[];public_categories=None
    for project in ('desktop','mobile'):
        for case in ('compra','recuperacion'):
            preparer,category,_,prepared,publications=prepare_storefront(prefix=f'WEB-{project}-{case}')
            variants.extend(prepared);categories.append(category.pk)
            from catalog.application import create_category, set_product_category
            if public_categories is None:
                public_categories=[create_category(principal=preparer,name=name) for name in ('Despensa ficticia','A granel ficticio')]
            for index,variant in enumerate(prepared):
                set_product_category(principal=preparer,product_id=variant.product_id,category_id=public_categories[index].pk)
            for index,variant in enumerate(prepared):
                # Change only reviewed merchandising text through its owner command.
                save_publication(principal=preparer,product_id=variant.product_id,expected_version=1,
                    title=f'{"Semillas" if index else "Avena"} ficticias {project} {case} {"MASS" if index else "EACH"}',
                    description='Alimento ficticio para pruebas aisladas. Sin venta ni datos reales.',published=True,
                    featured=True,content=publication_content(variant,mass=bool(index)))
            username=f'fictional-{project}-storefront-{case}'
            user=get_user_model().objects.create_user(username=username,password=password)
            permissions=['orders.customer_'+a for a in ('read','prepare','ready','fulfill','cancel','reconcile','recover')]
            if case=='recuperacion':permissions+=['catalog.set_variant_price','catalog.view_variantpricerevision']
            for value in permissions:
                app,code=value.split('.');user.user_permissions.add(Permission.objects.get(content_type__app_label=app,codename=code))
            actors[project,case]=str(user.pk)
    web=Path(settings.BASE_DIR).resolve().parents[1]/'apps/web'
    artifacts=Path(tempfile.mkdtemp(prefix='mira-phase-1.13-browser-'));artifacts.chmod(0o700)
    print('WEB01_BROWSER_ARTIFACTS='+str(artifacts),flush=True)
    if frontend_origin is None:
        with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
        origin=f'http://localhost:{port}'
    else:
        from urllib.parse import urlsplit
        parsed=urlsplit(frontend_origin)
        test.assertEqual((parsed.scheme,parsed.hostname,parsed.path,parsed.query,parsed.fragment),('http','localhost','','',''))
        test.assertIsNone(parsed.username);test.assertIsNone(parsed.password)
        port=parsed.port;test.assertIsNotNone(port)
        # Reuse the preceding native frontend origin after its verified shutdown.
        # Django's existing CSRF middleware caches trusted origins per instance;
        # changing origin mid-LiveServer does not create a new middleware chain.
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            probe.bind(('127.0.0.1',port))
        origin=frontend_origin
    env={key:os.environ[key] for key in ('PATH','HOME','TMPDIR','PLAYWRIGHT_BROWSERS_PATH','MIRA_E2E_MANUAL_CHROME') if key in os.environ}
    env.update(MIRA_API_BASE_URL=test.live_server_url.replace('localhost','127.0.0.1'),NEXT_TELEMETRY_DISABLED='1',
        MIRA_E2E_BASE_URL=origin,MIRA_E2E_ARTIFACT_DIR=str(artifacts),MIRA_E2E_PASSWORD=password,MIRA_RUN_BROWSER_TESTS='1')
    pnpm=shutil.which('pnpm');test.assertIsNotNone(pnpm)
    server=None;browser=None;browsers=[];reports=[]
    with override_settings(OPERATOR_PUBLIC_ORIGIN=origin,STOREFRONT_PUBLIC_ORIGIN=origin,
        CSRF_TRUSTED_ORIGINS=[origin],SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False):
        try:
            if build:
                with (artifacts/'build.log').open('x') as log:
                    subprocess.run([pnpm,'build'],cwd=web,env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
            # The final full run reuses its own preceding core build and LiveServer.
            with (artifacts/'next.log').open('x') as log:
                server=subprocess.Popen([pnpm,'exec','next','start','--hostname','127.0.0.1','--port',str(port)],cwd=web,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                ready=time.monotonic()+30
                from urllib.request import urlopen
                while time.monotonic()<ready:
                    test.assertIsNone(server.poll(),'WEB isolated frontend exited')
                    try:
                        with urlopen(origin+'/login',timeout=1) as response:
                            if response.status==200:break
                    except OSError:time.sleep(.1)  # Bounded server readiness, not a test synchronization delay.
                else:test.fail('WEB isolated frontend readiness deadline exceeded')
                # Additional workload has its own 240s bound, retaining the original core420s.
                deadline=time.monotonic()+240
                for project in ('desktop','mobile'):
                    window=_read_global_login_window(test)
                    budget=({'before_available':30,'after_available':30,'waited_seconds':0.0,'window':'absent'} if window is None else _wait_for_login_capacity(lambda:_read_global_login_window(test),required=2,deadline=deadline))
                    print('WEB01_LOGIN_BUDGET='+json.dumps(budget,sort_keys=True),flush=True)
                    for case in ('storefront-purchase', 'storefront-recovery'):
                        read_budget=wait_guest_read_window(lambda:read_guest_window(test),deadline=deadline)
                        print('PAY02_GUEST_READ_BARRIER='+json.dumps({'project':project,'case':case,**read_budget},sort_keys=True),flush=True)
                        path=artifacts/f'playwright-{project}-{case}.json';reports.append(path)
                        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
                        with (artifacts/f'browser-{project}-{case}.log').open('x') as browser_log:
                            browser=subprocess.Popen([pnpm,'exec','playwright','test','storefront.spec.ts',f'--project={project}', '--grep', case+'$', '--reporter=list,json'],cwd=web,env={**env,'MIRA_E2E_STOREFRONT_CASE':case,'PLAYWRIGHT_JSON_OUTPUT_FILE':str(path)},stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,start_new_session=True)
                            browsers.append(browser)
                            try:
                                output,_=browser.communicate(timeout=max(1,deadline-time.monotonic()))
                                browser_log.write(output.replace(password,'[REDACTED]'));browser_log.flush()
                            except subprocess.TimeoutExpired:
                                _stop_owned_process(browser)
                                output,_=browser.communicate(timeout=5)
                                browser_log.write(output.replace(password,'[REDACTED]'));browser_log.flush()
                                test.fail('WEB browser workload exceeded its bounded deadline')
                            _assert_browser_exit(test,browser,path,artifacts)
                            report=json.loads((artifacts/f'web-{project}-{case}-results.json').read_text())
                            test.assertEqual(report,{'project':project,'cases':[case],'workers':1,'retries':0})
                            _stop_owned_process(browser);browser=None
                    print(f'WEB01_BROWSER_BATCH_PASS={project}:2/2',flush=True)

        finally:
            try:_stop_owned_process(browser)
            finally:_stop_owned_process(server)
            for path in reports:path.unlink(missing_ok=True)
            # Failure contexts can include filled password fields. Keep only the
            # sanitized bounded case/line summary and redacted process output.
            for path in artifacts.glob('playwright-results/**/error-context*.md'):
                path.unlink()
            released=False;until=time.monotonic()+5
            while time.monotonic()<until:
                with socket.socket() as probe:
                    if probe.connect_ex(('127.0.0.1',port))!=0:released=True;break
                time.sleep(.1)
            test.assertTrue(released,'WEB frontend port remained bound')
            (artifacts/'lifecycle.json').write_text(json.dumps({'frontend_pid':server.pid if server else None,
                'browser_pids':[p.pid for p in browsers],'frontend_port':port,'frontend_stopped':server is None or server.poll() is not None,
                'browser_stopped':all(p.poll() is not None for p in browsers),'frontend_port_released':released},sort_keys=True))
    ids=[v.pk for v in variants]
    orders=Order.objects.filter(channel='ISOLATED_STOREFRONT',lines__variant_id__in=ids).distinct()
    test.assertEqual(orders.count(),10)
    test.assertEqual(orders.filter(state='FULFILLED').count(),6)
    test.assertEqual(orders.filter(state='RESERVED').count(),2)
    test.assertEqual(orders.filter(state='CANCELLED').count(),2)
    test.assertEqual((Sale.objects.count(),FinancialOperation.objects.count()),baseline_financial)
    test.assertEqual(GuestIdentity.objects.count()-baseline_guest,6)
    test.assertEqual(StorefrontPublication.objects.filter(product_id__in=[v.product_id for v in variants]).count(),8)
    test.assertEqual(CatalogStorefrontAuditEntry.objects.filter(product_id__in=[v.product_id for v in variants]).count(),16)
    test.assertEqual(OrderMeasurement.objects.filter(line__order__in=orders).count(),4)
    from payments.models import PaymentIntent, PaymentEvent, SimulatorResource, InboxEvidence
    from orders.models import OrderFunding
    from audit.models import PaymentAuditEntry
    test.assertEqual(PaymentIntent.objects.filter(order_id__in=orders.values('pk')).count(),
                     orders.exclude(state='RESERVED').count())
    for order in orders:
        if order.state != 'RESERVED':
            intent = PaymentIntent.objects.get(order_id=order.pk, actor_id=order.actor_id)
            charge = intent.commands.get(kind='CHARGE')
            test.assertEqual((charge.state, charge.amount_ars), ('CAPTURED', order.total_ars))
            test.assertTrue(OrderFunding.objects.filter(order=order, intent_id=intent.pk,
                state='COVERED', secured_ars=order.total_ars).exists())
            if order.state == 'CANCELLED':
                # Persistent capture remains historical; effective terminal coverage is exceptional.
                from orders.payments import web_status
                test.assertEqual(web_status(order)['web_payment'], 'EXCEPTION')
            test.assertTrue(SimulatorResource.objects.filter(pk=charge.pk, kind='CHARGE',
                amount_ars=order.total_ars, state='CAPTURED').exists())
            test.assertEqual(InboxEvidence.objects.filter(command=charge, applied=True).count(), 1)
            events = PaymentEvent.objects.filter(intent=intent)
            test.assertEqual(events.count(), 5)
            for event in events:
                test.assertTrue(PaymentAuditEntry.objects.filter(event_id=event.pk,
                    intent_id=intent.pk, actor_id=order.actor_id, action=event.action).exists())
        test.assertEqual(order.actor_id,'guest:'+str(order.guest_owner_id))
        reservation=StockReservation.objects.get(pk=order.reservation_id)
        test.assertEqual((reservation.source,reservation.reference),('ORDERS-WEB',str(order.pk)))
        test.assertEqual(reservation.state,'CONSUMED' if order.state=='FULFILLED' else 'RELEASED' if order.state=='CANCELLED' else 'ACTIVE')
        for event in order.events.all():
            audit=OrderAuditEntry.objects.get(event_id=event.pk)
            test.assertEqual((audit.actor_id,audit.action),(event.actor_id,event.action))
            if event.action in ('orders.prepared','orders.ready','orders.fulfilled'):
                test.assertIn(event.actor_id,actors.values());test.assertNotEqual(event.actor_id,order.actor_id)
    test.assertEqual(OrderOperation.objects.filter(channel='ISOLATED_STOREFRONT').count(),48)
    test.assertEqual(OrderOperation.objects.filter(channel='ISOLATED_STOREFRONT',outcome='REJECTED').count(),4)
    for operation in OrderOperation.objects.filter(channel='ISOLATED_STOREFRONT'):
        test.assertIsNotNone(operation.guest_owner_id)
        test.assertEqual(OrderEvent.objects.filter(operation_id=operation.pk).count(),int(operation.outcome=='COMMITTED'))
    for variant in variants:
        position=StockPosition.objects.get(variant=variant)
        test.assertEqual(position.on_hand,sum(position.movements.values_list('delta',flat=True)))
        test.assertEqual(position.on_hand,sum(StockLotBalance.objects.filter(lot__variant=variant).values_list('quantity',flat=True)))
        for movement in position.movements.all():
            audit=InventoryMovementAuditEntry.objects.get(movement_id=movement.pk)
            test.assertEqual((audit.delta,audit.sequence,audit.quantity_after),(movement.delta,movement.sequence,movement.quantity_after))
            if movement.kind=='CONSUMPTION':test.assertIn(audit.actor_id,actors.values())
    print('WEB01_PERSISTENCE_AUDIT_PASS: 10 customer orders, 6 fulfilled, 2 reserved, 2 cancelled with captured historical payment; 4 exact mass verifications; original allocations, guest ownership and actual staff Audit reconciled; no new POS financial records',flush=True)
