import unittest
import numpy as np
import pandas as pd
from empirical_regimes import groups,posterior,replay

class EmpiricalRegimeTest(unittest.TestCase):
    def test_settled_outcomes_only(self):
        g=np.zeros(600,dtype=int); observed=np.ones(600,dtype=bool); y=np.zeros(600,dtype=int)
        a=posterior(g,observed,y,5,300,True)
        y[400:]=1
        b=posterior(g,observed,y,5,300,True)
        np.testing.assert_equal(a[:405],b[:405])
        self.assertGreater(b[405],a[405])
    def test_fit_prior_frozen(self):
        g=np.zeros(600,dtype=int);obs=np.ones(600,dtype=bool);y=np.zeros(600,dtype=int)
        a=posterior(g,obs,y,10,300)
        y[290:]=1
        np.testing.assert_equal(a,posterior(g,obs,y,10,300))
    def test_group_causality(self):
        t=pd.Series(pd.date_range('2025-01-06',periods=600,freq='min',tz='UTC'))
        c=1+np.arange(600)*.00001
        x=pd.DataFrame(dict(open=c,high=c+.0002,low=c-.0002,close=c))
        a=groups(x,t);x.loc[400:,'close']=9
        b=groups(x,t)
        for k in a:np.testing.assert_equal(a[k][:400],b[k][:400])
    def test_position_lock_and_gap(self):
        t=pd.Series(pd.date_range('2025-01-06',periods=8,freq='min',tz='UTC'))
        p=(np.array([.9,.9,.9,-1,-1,-1,-1,-1]),np.full(8,2),np.ones(8))
        v=np.ones(8,dtype=bool);v[0]=False
        m=replay(p,.8,0,8,{2:v},np.ones(8),np.ones(8)*1.01,t)
        self.assertEqual((m['censored'],m['metrics']['0']['n']),(1,1))
