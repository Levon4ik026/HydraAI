import unittest
import numpy as np
import pandas as pd
from market_atlas import classify,completed_context,summarize

def fixture(n=900):
    t=pd.Series(pd.date_range('2026-11-02T00:00:00Z',periods=n,freq='min'))
    c=1.1+np.arange(n)*.00001+np.sin(np.arange(n)/13)*.0001
    x=pd.DataFrame(dict(open=c-.00001,close=c,high=c+.00003,low=c-.00004))
    return x,t

class AtlasTests(unittest.TestCase):
    def test_prefix_invariance(self):
        x,t=fixture()
        a,_,e=classify(x,t)
        b,_,f=classify(x.iloc[:721],t.iloc[:721])
        pd.testing.assert_frame_equal(a.iloc[:721],b)
        pd.testing.assert_series_equal(e.iloc[:721],f)
    def test_completed_bar(self):
        x,t=fixture(301)
        a=completed_context(x,t,60)
        self.assertTrue(np.isnan(a[238]))
        self.assertTrue(np.isfinite(a[239]))
        self.assertEqual(a[239],a[298])
        self.assertTrue(np.isfinite(a[299]))
        b=completed_context(x.iloc[:250],t.iloc[:250],60)
        np.testing.assert_allclose(a[:250],b,equal_nan=True)
    def test_gap_resets(self):
        x,t=fixture()
        t.iloc[400:]+=pd.Timedelta(minutes=1)
        f,cat,e=classify(x,t)
        self.assertTrue(e.iloc[399])
        self.assertFalse(e.iloc[400:640].any())
        self.assertTrue(e.iloc[640])
        self.assertTrue(f.time_gap.iloc[400])
        self.assertTrue(f.unknown.iloc[400])
        self.assertEqual(len(cat),len(f.columns))
    def test_weekend(self):
        x,t=fixture()
        t=t+pd.Timedelta(days=5)
        f,cat,e=classify(x,t)
        self.assertFalse(e.any())
        self.assertTrue(f.closed_weekend.all())
        rows,r=summarize(f,cat,t,e)
        self.assertEqual(r['eligible_candles'],0)
    def test_flat_unknown(self):
        x,t=fixture()
        x.loc[:,:]=1.1
        f,_,e=classify(x,t)
        self.assertFalse(e.any())
        self.assertTrue(f.unknown.all())
    def test_coverage(self):
        x,t=fixture()
        f,cat,e=classify(x,t)
        rows,r=summarize(f,cat,t,e)
        self.assertEqual(r['weekday_candles'],r['eligible_candles']+r['unknown_weekday_candles'])
        self.assertEqual(r['labels'],len(rows))
        self.assertTrue(all(sum(row['split_counts'])==row['candles'] for row in rows))
