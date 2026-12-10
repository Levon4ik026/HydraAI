import unittest
import numpy as np
from market_behavior_mb3 import replay
class MB3Test(unittest.TestCase):
    def test_censor_keeps_lock(self):
        v=np.ones(10,dtype=bool);v[0]=False
        r=replay([0,1,3],3,0,10,v,np.zeros(10),np.ones(10))
        self.assertEqual(r['n'],1)
        self.assertEqual(r['censored'],1)
