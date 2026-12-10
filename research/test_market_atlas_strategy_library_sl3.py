import unittest
import numpy as np
import pandas as pd
from strategy_library_sl3 import pivot_events,technical,filter_rule,armed_signal
class StrategyLibrarySL3Test(unittest.TestCase):
    def frame(self):
        c=1+.001*np.sin(np.arange(400)/5)
        return pd.DataFrame(dict(open=c,high=c+.0002,low=c-.0002,close=c))
    def test_pivot_confirmation(self):
        a=pd.DataFrame(dict(high=[1,2,4,2,1],low=[0,0,0,0,0]))
        self.assertEqual(list(pivot_events(a,2)),[(4,(2,1,4.0))])
        self.assertEqual(list(pivot_events(a.iloc[:4],2)),[])
    def test_causal(self):
        a=self.frame();bias=pd.Series(1,index=a.index);p=technical(a,bias)
        a.loc[300:,'close']=2
        q=technical(a,bias)
        for k in p:np.testing.assert_equal(p[k][:300],q[k][:300])
    def test_filter(self):
        self.assertEqual(filter_rule(np.array([1.,1.002,1.003,1.001,1.004])).tolist(),[0,1,0,-1,1])
    def test_armed(self):
        self.assertEqual(armed_signal([1,1,1,-1],[-110,-10,5,0],[0,0,1,-1],-100,100).tolist(),[0,0,1,0])
