import unittest
import numpy as np
import pandas as pd
from market_state_engine_v2 import layers,restrict_layer,REGIMES,WIDTHS,VOLS,PHASES
class LayerEngineTest(unittest.TestCase):
    def fixture(self):
        n=65
        t=pd.Series(pd.date_range('2025-01-06',periods=n,freq='min',tz='UTC'))
        x=pd.DataFrame(dict(high=np.full(n,1.001),low=np.full(n,.999),close=np.ones(n)))
        names=list(REGIMES+WIDTHS+VOLS)+[k+'_'+d for k in PHASES for d in ('up','down')]+['failed_breakout_observed_down','failed_breakout_observed_up']
        z=pd.DataFrame(False,index=range(n),columns=names)
        z[['trend_neutral','range_medium','vol_normal']]=True
        z.loc[62,'failed_breakout_observed_down']=True
        z.loc[62,'pullback_shallow_up']=True
        z.loc[62,'trend_neutral']=False;z.loc[62,'trend_up_weak']=True
        cat={k:{'kind':'event' if k.startswith('failed_breakout') else 'regime'} for k in names}
        return x,t,z,cat,np.ones(n,bool)
    def test_sweep_coexists_with_flat(self):
        x,t,z,cat,e=self.fixture();q=layers(x,t,z,cat,e)
        self.assertTrue(q['flat_medium'][62])
        self.assertTrue(q['events'].loc[62,'failed_breakout_observed_down'])
        self.assertTrue(q['phases'].loc[62,'pullback_shallow_up'])
        self.assertFalse(q['flat_medium'][63])
        np.testing.assert_equal(restrict_layer(np.array([[62,1],[63,-1]]),q['flat_medium']),[[62,1]])
    def test_gap_resets_background(self):
        x,t,z,cat,e=self.fixture();t.iloc[62:]+=pd.Timedelta(minutes=5)
        q=layers(x,t,z,cat,e)
        self.assertFalse(q['eligible'][62]);self.assertFalse(q['flat_medium'][62])
    def test_prefix_invariance(self):
        x,t,z,cat,e=self.fixture();q=layers(x,t,z,cat,e)
        p=layers(x.iloc[:63],t.iloc[:63],z.iloc[:63],cat,e[:63])
        for k in ('regime','width','volatility','position','flat_medium'):
            np.testing.assert_equal(q[k][:63],p[k])
    def test_no_current_event_overwrites_prior_regime(self):
        x,t,z,cat,e=self.fixture();q=layers(x,t,z,cat,e)
        self.assertEqual(q['regime'][62],'trend_neutral')
        self.assertEqual(q['position'][62],'center')
