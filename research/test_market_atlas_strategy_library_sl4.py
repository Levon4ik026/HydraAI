import unittest
import numpy as np
import pandas as pd
from strategy_library_sl4 import context_mask,contextualize,lag_for,CONTEXT
class StrategyContextTest(unittest.TestCase):
    def test_direction(self):
        z=pd.DataFrame({'trend_up_strong':[True,False],'trend_down_strong':[False,True]})
        self.assertEqual(context_mask(z,('trend_{side}_strong',),1).tolist(),[True,False])
        self.assertEqual(context_mask(z,('trend_{side}_strong',),-1).tolist(),[False,True])
    def test_context_before_signal_and_gap(self):
        z=pd.DataFrame({'trend_up_strong':[True]+[False]*10,'trend_down_strong':[False]*11,'trend_up_weak':[False]*11,'trend_down_weak':[False]*11})
        s=np.array([[5,1],[10,1]])
        e=np.ones(11,dtype=bool);seg=np.zeros(11,dtype=int)
        self.assertEqual(contextualize(s,'FX10',z,e,seg).tolist(),[[5,1]])
        seg[5:]=1
        self.assertEqual(len(contextualize(s,'FX10',z,e,seg)),0)
    def test_clock_rules(self):
        s=np.array([[2,-1]])
        self.assertEqual(contextualize(s,'FX01_tokyo_pre',None,None,None).tolist(),s.tolist())
    def test_library_count(self):
        self.assertEqual(len(CONTEXT),29)
        self.assertEqual(lag_for('FX16'),15)
