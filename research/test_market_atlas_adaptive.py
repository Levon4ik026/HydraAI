import unittest
import numpy as np
import pandas as pd
from adaptive_v1 import features,select
class AdaptiveTest(unittest.TestCase):
    def test_causal(self):
        x=pd.DataFrame({k:np.arange(150,dtype=float) for k in ('open','high','low','close')})
        t=pd.date_range('2025-01-01',periods=150,freq='min')
        a=features(x,t)
        x.loc[140:,'close']=999
        np.testing.assert_equal(a[:140],features(x,t)[:140])
    def test_threshold(self):
        self.assertEqual(select(np.array([.4,.8]),[(1,1,0),(2,-1,0)],.7),{1:[(2,-1,0)]})
