import unittest,tempfile,csv
from pathlib import Path
import numpy as np
from v7_loss_audit import alternatives,policy
from tick_capture import capture,parse
class LossAuditTest(unittest.TestCase):
    def test_reverse_and_delayed(self):
        o=np.ones(70);c=np.ones(70);c[1]=.99;c[2]=1.01
        valid={k:np.ones(70,dtype=bool) for k in range(1,61)}
        m,f=alternatives(0,1,1,70,valid,o,c)
        self.assertLess(m,0);self.assertTrue(all(f.values()))
    def test_one_position(self):
        o=np.ones(10);c=o+.01;v={2:np.ones(10,dtype=bool)}
        m=policy([(0,2,1,0),(1,2,1,0),(2,2,1,0)],0,10,v,o,c,1,0,0,1)
        self.assertEqual(m['metrics']['0']['n'],2)
class TickCaptureTest(unittest.TestCase):
    def test_capture_preserves_duplicates(self):
        row='HYDRA_TICK|{"time":"2026-12-09T12:00:00.123456+00:00","price":1.12345}'
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'ticks.csv'
            m=capture(['noise',row,row,'HYDRA_TICK|{}'],p,'log')
            self.assertEqual((m['written'],m['rejected']),(2,1))
            with p.open() as f:r=list(csv.DictReader(f))
            self.assertEqual(r[0]['quote_utc'],r[1]['quote_utc'])
            self.assertEqual(r[1]['sequence'],'2')
    def test_invalid_price(self):
        with self.assertRaises(ValueError):parse('HYDRA_TICK|{"time":"2026-12-09T12:00:00+00:00","price":"NaN"}')
