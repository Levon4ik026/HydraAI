import unittest
import numpy as np
import pandas as pd
from pattern_memory import geometry,settled,targets,prune,daily_test
class PatternMemoryTest(unittest.TestCase):
    def frame(self):
        c=1+np.arange(200)*.00001
        return pd.DataFrame(dict(open=c,high=c+.0002,low=c-.0002,close=c))
    def test_causal(self):
        x=self.frame();ix=np.array([60,80]);a=geometry(x,ix,60)
        x.loc[81:,'close']=9
        np.testing.assert_equal(a,geometry(x,ix,60))
    def test_settled_boundary(self):
        self.assertEqual(settled(np.array([39,40,41]),100).tolist(),[True,False,False])
    def test_spacing(self):
        self.assertEqual(prune([0,1,2,3],np.array([0,5,60,120]),3).tolist(),[0,2,3])
    def test_targets(self):
        y=targets(self.frame(),np.array([0,10]))
        self.assertEqual(y.shape,(2,60,2))
        self.assertFalse(y[0,0,0]);self.assertTrue(y[0,-1,0])
    def test_zero_gain(self):
        t=pd.date_range('2025-01-01',periods=60,freq='D')
        self.assertEqual(daily_test(np.zeros(60),t)['p'],1.)
