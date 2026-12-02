"""Small fictional native baseline, not a production throughput assertion."""
import json,math,os,platform,time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch
from django.db import close_old_connections,connection
from django.test import TransactionTestCase
from inventory import locking
from pos import application as app,financial
from pos.financial_contracts import Tender
from uuid import uuid4,UUID
from .fixtures import cashier
from .test_financial import FinancialFixture


class IsolatedPerformanceTests(FinancialFixture,TransactionTestCase):
    def test_bounded_discovery_quote_settlement_and_contended_gate_baseline(self):
        samples={'discovery':[],'quote':[],'settlement':[],'inventory_gate_wait':[],'concurrent_cashier':[]}
        other,other_principal=cashier('fictional-performance-second')
        register=financial.save_register(principal=self.principal,operation_id=uuid4(),code='FIC-PERF-SECOND',name='Fictional concurrent drawer',assigned_actor_id=str(other.pk),active=True)['register']
        second=financial.open_session(principal=other_principal,operation_id=uuid4(),register_id=UUID(register['id']),opening_ars='1000.00')['session']
        original=locking.lock_inventory
        def measured_gate():
            start=time.perf_counter();original();samples['inventory_gate_wait'].append((time.perf_counter()-start)*1000)
        def measure(name,fn):
            start=time.perf_counter();result=fn();samples[name].append((time.perf_counter()-start)*1000);return result
        with patch('inventory.locking.lock_inventory',side_effect=measured_gate):
            for _ in range(5):
                measure('discovery',lambda:app.discover(principal=self.principal,search=self.each.barcode))
                q=measure('quote',self.quote);measure('settlement',lambda:self.settle(q))
            # Two independent native PostgreSQL connections contend on the unchanged
            # advisory transaction gate; no artificial hold, sleep or lock redesign.
            import threading
            barrier=threading.Barrier(2)
            def concurrent_cashier(principal,session_id):
                close_old_connections()
                try:
                    barrier.wait(timeout=10)
                    for _ in range(2):
                        def sale():
                            q=app.quote_sale(principal=principal,lines=(self.line(),))
                            return financial.settle_sale(principal=principal,operation_id=uuid4(),session_id=UUID(session_id),quote_id=UUID(q['id']),tenders=(Tender('CASH',q['total_ars'],q['total_ars']),))
                        measure('concurrent_cashier',sale)
                finally:connection.close()
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures=[pool.submit(concurrent_cashier,principal,session_id) for principal,session_id in [(self.principal,self.session['id']),(other_principal,second['id'])]]
                for f in futures:f.result(timeout=30)
        self.reconcile_financial()
        def summary(values):
            ordered=sorted(values);return {'samples':len(values),'p50_ms':ordered[math.ceil(len(values)*.5)-1],'p95_ms':ordered[math.ceil(len(values)*.95)-1],'max_ms':ordered[-1]}
        report={'method':'perf_counter wall milliseconds; nearest-rank percentiles; five sequential sales plus four sales by two independently assigned cashiers/connections; no artificial lock hold','environment':{'python':platform.python_version(),'os':platform.system(),'machine':platform.machine(),'postgresql':connection.pg_version,'database':'test_mira'},'dataset':{'variants':2,'cashiers':2,'registers':2,'initial_each':10,'initial_mass_mg':1000000},'concurrency':2,'metrics':{k:summary(v) for k,v in samples.items()},'limitations':'Tiny local sample, includes application/ORM costs; gate timing is acquisition call wall time, not isolated server scheduler wait; not production capacity'}
        print('POS03_LOCAL_PERFORMANCE='+json.dumps(report,sort_keys=True),flush=True)
