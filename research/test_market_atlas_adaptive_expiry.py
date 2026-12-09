import unittest
import numpy as np
import pandas as pd
from v7_adaptive_expiry import signal_rows,choose,replay
class AdaptiveExpiryTest(unittest.TestCase):
    def test_priority_and_conflict(self):
        rows=signal_rows({0:[(5,1,3),(7,1,1)],1:[(5,1,0),(2,-1,1)],2:[(5,1,900)]})
        self.assertEqual(rows.tolist(),[[0,7,1,1,2]])
    def test_select_and_fallback(self):
        p=np.full((2,60),.3);p[0,6]=.9;p[1,29]=.99
        orig=np.array([5,8])
        self.assertEqual(choose(p,orig,15,0,.8,False).tolist(),[7,0])
        self.assertEqual(choose(p,orig,15,0,.8,True).tolist(),[7,8])
    def test_dynamic_position_lock(self):
        sig=np.array([[0,5,1,0,1],[1,5,1,0,1],[2,5,-1,0,1]])
        t=pd.Series(pd.date_range('2025-01-06',periods=8,freq='min',tz='UTC'))
        o=np.ones(8);c=o+.01
        m=replay(sig,np.array([2,1,1]),0,8,{1:np.ones(8,dtype=bool),2:np.ones(8,dtype=bool)},o,c,t)
        self.assertEqual((m['metrics']['0']['n'],m['blocked'],m['metrics']['0']['wins']),(2,1,1))
