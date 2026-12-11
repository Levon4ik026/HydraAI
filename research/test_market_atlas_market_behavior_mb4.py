import unittest
import numpy as np
from market_behavior_mb4 import replay
class MB4Test(unittest.TestCase):
    def test_down_and_censor(self):
        v=np.ones(10,dtype=bool);v[0]=False
        r=replay([0,1,3],-1,3,0,10,v,np.ones(10),np.zeros(10))
        self.assertEqual(r['n'],1)
        self.assertEqual(r['censored'],1)
        self.assertEqual(r['stress']['2']['wr'],1)
