import unittest
import numpy as np
import pandas as pd
from market_coverage_mc2 import range_rules,restrict,nominate,NEW,EXISTING
class FlatCoverageTest(unittest.TestCase):
    def frame(self):
        c=1+.001*np.sin(np.arange(220)/8)
        return pd.DataFrame(dict(open=c-.00001,high=c+.0001,low=c-.0001,close=c))
    def test_exact_state(self):
        s=np.array([[0,1],[1,-1],[2,1]])
        z=np.array(['flat_medium','breakout_observed_down','flat_medium'])
        np.testing.assert_equal(restrict(s,z),s[[0,2]])
    def test_causality(self):
        a=self.frame();f=range_rules(a)
        a.loc[170:,'close']=2
        g=range_rules(a)
        for k in f:np.testing.assert_equal(f[k][:170],g[k][:170])
    def test_rules_and_directions(self):
        f=range_rules(self.frame())
        self.assertEqual(set(f),set(NEW))
        self.assertTrue(all(set(v)<= {-1,0,1} for v in f.values()))
        self.assertEqual(len(NEW)+len(EXISTING),12)
    def test_no_nomination_for_small_sample(self):
        self.assertIsNone(nominate([(1,{'metrics':{'0':{'n':99}}})]))
