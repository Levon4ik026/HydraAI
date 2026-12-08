import unittest
import numpy as np
import pandas as pd
from nested_discovery import windows,thin,fit_rules,rank_rules,free_slots,extra_features,groups
class NestedTests(unittest.TestCase):
 def test_boundaries(self):
  for f in range(5):
   a,b,c,d=windows(10000,f)
   self.assertTrue(a<b<c<d)
  self.assertEqual(thin(np.arange(20),3,2,10).tolist(),[2,5])
 def test_quantiles_only_fit(self):
  x=np.arange(1000,dtype=float).reshape(-1,1); ix=np.arange(500)
  a=fit_rules(x,['x'],ix)
  x[500:]=-999999
  b=fit_rules(x,['x'],ix)
  self.assertEqual([r[:4] for r in a],[r[:4] for r in b])
 def test_ranking_future(self):
  x=np.arange(1000,dtype=float).reshape(-1,1)
  rules=fit_rules(x,['x'],np.arange(500))
  move=np.ones(1000)*.001; valid=np.ones(1000,dtype=bool); free=valid.copy()
  a=rank_rules(rules,10,move,valid,500,1,free)
  move[490:]=-10
  self.assertEqual(a,rank_rules(rules,10,move,valid,500,1,free))
 def test_gap(self):
  cut=(0,10,20,30)
  free=free_slots(['a'],{'a':(np.array([0,2,5,8,11]),3,np.ones(5))},cut)
  self.assertEqual(np.flatnonzero(~free).tolist(),[0,1,2,5,6,7])
 def test_features_causal(self):
  c=pd.Series(np.arange(2000,dtype=float)+100)
  x=pd.DataFrame(dict(open=c,close=c,high=c+1,low=c-1))
  a=extra_features(x.iloc[:1800]); b=extra_features(x)
  for k in a: np.testing.assert_allclose(a[k],b[k].iloc[:1800],equal_nan=True)
