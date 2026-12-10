import unittest
import numpy as np
import pandas as pd
from strategy_library_sl2 import bars,technical,supertrend,replay
class StrategyLibraryTest(unittest.TestCase):
    def frame(self):
        t=pd.Series(pd.date_range('2025-01-06',periods=1500,freq='min',tz='UTC'))
        c=1+.001*np.sin(np.arange(len(t))/10)
        return pd.DataFrame(dict(open=c,high=c+.0002,low=c-.0002,close=c)),t
    def test_completed_bars(self):
        x,t=self.frame();a=bars(x.iloc[:8],t.iloc[:8])
        self.assertEqual(a.ix.tolist(),[4])
    def test_causal_signals(self):
        x,t=self.frame();a=bars(x,t);f=technical(a)
        x.loc[1000:,'close']=2
        g=technical(bars(x,t))
        for key in f:
            for v,w in zip(f[key],g[key]):
                np.testing.assert_equal(v.iloc[:200].to_numpy(),w.iloc[:200].to_numpy())
    def test_position_lock(self):
        x,t=self.frame();s=np.array([[0,1],[1,1],[5,1]])
        m=replay(s,5,0,len(t),np.ones(len(t),dtype=bool),x.open.to_numpy(),x.close.to_numpy(),t)
        self.assertEqual(m['metrics']['0']['n'],2)
