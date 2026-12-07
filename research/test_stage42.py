import unittest
import numpy as np
import pandas as pd
from stage42 import status,feature_context
class TestStage42(unittest.TestCase):
 def test_gate(self):
  m=[dict(n=50,wr=.57,expectancy=.01),dict(n=50,wr=.55,expectancy=.01),dict(n=50,wr=.53,expectancy=.01)]
  self.assertEqual(status(m),'passed_independent')
  m[2]['expectancy']=0
  self.assertEqual(status(m),'failed_independent')
  m[0]['n']=49
  self.assertEqual(status(m),'insufficient_sample')
 def test_causal_features(self):
  n=2100
  c=1.1+np.sin(np.arange(n)/19)*.001
  x=pd.DataFrame(dict(datetime_utc=pd.date_range('2026-11-30',periods=n,freq='min',tz='UTC'),open=c,high=c+.0001,low=c-.0001,close=c))
  a=feature_context(x)
  b=feature_context(x.iloc[:2000].copy())
  self.assertEqual(len(a['features25']),230)
  for key in a['features25']:
   np.testing.assert_allclose(a['features25'][key].to_numpy()[:2000],b['features25'][key].to_numpy(),equal_nan=True)
