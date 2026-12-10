import unittest
import numpy as np
import pandas as pd
from market_behavior_mb1 import matched,describe
class BehaviorTest(unittest.TestCase):
    def test_same_hour_no_reuse(self):
        t=pd.date_range('2025-01-06',periods=120,freq='min',tz='UTC')
        p=matched([1,2,61],[3,4,62],t,1,0,120)
        np.testing.assert_equal(p,[[1,3],[2,4],[61,62]])
    def test_empty(self):
        self.assertIsNone(describe(np.array([]))['up'])
    def test_direction(self):
        self.assertEqual(describe(np.array([1.,0.,-1.,1.]))['up'],.5)
