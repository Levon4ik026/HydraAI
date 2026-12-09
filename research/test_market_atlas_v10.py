import unittest
import pandas as pd
import numpy as np
from market_atlas_v10 import impulse_masks
class ImpulseTests(unittest.TestCase):
    def test_prefix_invariance(self):
        n=100
        t=pd.Series(pd.date_range('2026-01-05',periods=n,freq='min',tz='UTC'))
        c=np.ones(n);c[75]=1.01
        x=pd.DataFrame(dict(open=np.ones(n),close=c,high=np.maximum(c,1)+.0001,low=np.minimum(c,1)-.0001))
        keys=['session_'+s for s in ['asia_utc','europe_utc','america_utc']]+[p+s for p in ['impulse_exhaustion_proxy_','failed_breakout_observed_','range_edge_rejection_'] for s in ['up','down']]
        labels=pd.DataFrame({k:False for k in keys},index=x.index)
        e=pd.Series(True,index=x.index)
        a=list(impulse_masks(x,t,labels,e));b=list(impulse_masks(x.iloc[:80],t.iloc[:80],labels.iloc[:80],e.iloc[:80]))
        for (ka,ia),(kb,ib) in zip(a,b):
            self.assertEqual(ka,kb)
            np.testing.assert_array_equal(ia[ia<80],ib)
