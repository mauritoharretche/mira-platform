"""Tiny native test-only latency sample; never a production capacity assertion."""
import json
import math
import platform
import time
from django.db import connection
from django.test import TestCase
from storefront import application
from .fixtures import prepare_storefront,guest,quote,create


class StorefrontPerformanceTests(TestCase):
    def test_bounded_fictional_catalog_quote_and_confirmation_sample(self):
        _,_,_,variants,_=prepare_storefront(prefix='FIC-WEB-LAB',each=100)
        samples={key:[] for key in ('catalog_ms','quote_ms','confirm_ms')}
        for _ in range(5):
            start=time.perf_counter();result=application.browse(query='avena');samples['catalog_ms'].append((time.perf_counter()-start)*1000)
            self.assertEqual(len(result['items']),1)
            principal=guest()
            start=time.perf_counter();quoted=quote(principal,variants[0]);samples['quote_ms'].append((time.perf_counter()-start)*1000)
            start=time.perf_counter();receipt=create(principal,quoted);samples['confirm_ms'].append((time.perf_counter()-start)*1000)
            self.assertEqual(receipt['outcome'],'COMMITTED')
        report={'environment':{'database':'test_mira','postgresql':connection.pg_version,'python':platform.python_version(),'machine':platform.machine(),'os':platform.system()},
            'dataset':{'products':2,'variants':2,'guests':5,'initial_each':100},'method':'perf_counter wall milliseconds; 5 sequential independent guests; no artificial gate hold or production extrapolation',
            'metrics':{name:{'samples':len(values),'p50_ms':sorted(values)[math.ceil(len(values)*.5)-1],'p95_ms':sorted(values)[math.ceil(len(values)*.95)-1],'max_ms':max(values)} for name,values in samples.items()}}
        print('WEB01_LOCAL_PERFORMANCE='+json.dumps(report,sort_keys=True),flush=True)
