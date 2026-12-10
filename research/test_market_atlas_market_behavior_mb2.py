import unittest
import numpy as np
import pandas as pd
from market_behavior_mb2 import impulse,disjoint
class MB2Test(unittest.TestCase):
    def test_disjoint(self):
        np.testing.assert_equal(disjoint([1,2,4,5,7],3),[1,4,7])
    def test_gap(self):
        c=pd.Series([1.,2.,10.,11.]);a=pd.Series([1.]*4)
        z=impulse(c,a,pd.Series([0,0,1,1]),1)
        self.assertTrue(np.isnan(z.iloc[2]))
        self.assertEqual(z.iloc[3],1.)
