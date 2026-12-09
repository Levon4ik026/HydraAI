import unittest
import numpy as np
import pandas as pd
from adaptive_v2 import closed_context,event_features,combine,replay_policy
class AdaptiveV2Test(unittest.TestCase):
    def frame(self):
        t=pd.Series(pd.date_range('2025-01-06',periods=600,freq='min',tz='UTC'))
        c=1+np.arange(len(t))*1e-5
        return pd.DataFrame(dict(open=c,high=c+.0001,low=c-.0001,close=c)),t
    def test_completed_bar(self):
        x,t=self.frame(); a=closed_context(x,t)
        self.assertTrue(np.isnan(a.loc[3,'m5_span']))
        self.assertTrue(np.isfinite(a.loc[4,'m5_span']))
        x.loc[5:,'high']=9
        np.testing.assert_equal(a.iloc[:5].to_numpy(),closed_context(x,t).iloc[:5].to_numpy())
    def test_sequence_causal(self):
        x,t=self.frame(); a,r=event_features(x,t)
        x.loc[300:,'close']=9
        b,s=event_features(x,t)
        np.testing.assert_equal(a.iloc[:300].to_numpy(),b.iloc[:300].to_numpy())
        np.testing.assert_equal(r[:300],s[:300])
    def test_combine(self):
        a=(np.array([.5,.4]),np.array([1,1]),np.array([1,1]))
        b=(np.array([.4,.6]),np.array([2,2]),np.array([-1,-1]))
        self.assertEqual(combine([a,b])[1].tolist(),[1,2])
    def test_gap_censored_and_blocks(self):
        t=pd.Series(pd.date_range('2025-01-06',periods=6,freq='min',tz='UTC'))
        p=(np.array([.9,.9,.9,-1,-1,-1]),np.array([2,2,2,0,0,0]),np.ones(6))
        m=replay_policy(p,.8,0,6,{2:np.array([False,True,True,True,False,False])},np.ones(6),np.ones(6)*1.01,t)
        self.assertEqual((m['censored'],m['metrics']['0']['n']),(1,1))
