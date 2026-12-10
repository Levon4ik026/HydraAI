import unittest
import numpy as np
import pandas as pd
from market_coverage_mc1 import primary,STATES,PRIORITY,UNDIRECTED,BACKGROUND,strict
class CoverageTest(unittest.TestCase):
    def test_partition(self):
        names=[k+'_'+d for k in PRIORITY for d in ('up','down')]+list(UNDIRECTED)+list(BACKGROUND)+['trend_neutral','range_narrow','range_medium','range_wide']
        z=pd.DataFrame(False,index=range(4),columns=names)
        z.loc[0,['breakout_retest_up','trend_up_strong']]=True
        z.loc[1,['trend_neutral','range_medium']]=True
        z.loc[2,'trend_up_strong']=True
        self.assertEqual(primary(z,np.array([1,1,0,1],bool)).tolist(),['breakout_retest_up','flat_medium','unclassified','other_eligible'])
    def test_unique(self):
        self.assertEqual(len(STATES),40)
        self.assertEqual(len(set(STATES)),len(STATES))
    def test_min_sample(self):
        self.assertFalse(strict({'0':{'n':99,'wr':1}},100))
