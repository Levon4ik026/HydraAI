import unittest
import pandas as pd
from frequency_expansion import expiry_range,valid_expiry,count_nonoverlap,classify
class TestExpiryExpansion(unittest.TestCase):
 def test_coverage(self):
  all_k=[k for a in range(1,61,10) for k in expiry_range(a,a+9)]
  self.assertEqual(len(all_k),57)
  self.assertEqual(set(all_k)|{5,30,60},set(range(1,61)))
  self.assertEqual(len(set(all_k)),len(all_k))
 def test_valid(self):
  t=pd.Series(pd.to_datetime(['2026-11-06T12:00Z','2026-11-06T12:01Z','2026-11-06T12:03Z','2026-11-06T12:04Z']))
  self.assertEqual(valid_expiry(t,1).tolist(),[True,False,True,False])
  self.assertFalse(valid_expiry(t,2).any())
 def test_weekend(self):
  t=pd.Series(pd.date_range('2026-11-06T23:59Z',periods=3,freq='min'))
  self.assertFalse(valid_expiry(t,1).any())
 def test_gates(self):
  m=[[dict(n=100,wr=.57,expectancy=.01) for _ in range(3)] for _ in range(4)]
  self.assertEqual(classify(m,[100,100,100])[0],'passed_historical')
  m[1][2]['wr']=.549
  self.assertEqual(classify(m,[100,100,100])[0],'failed_control')
