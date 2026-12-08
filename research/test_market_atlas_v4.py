import unittest
import numpy as np
from market_atlas_v4 import runs,pick_plateau,thin,null_test
class AtlasAudit(unittest.TestCase):
    def test_runs(self):
        self.assertEqual(runs([9,3,2,4,10,10]),[[2,3,4],[9,10]])
    def test_plateau(self):
        rows=[dict(labels=['a','b'],direction=1,expiry=k) for k in [3,4,5,8,9]]
        g,p=pick_plateau(rows)
        self.assertEqual(len(g),1)
        self.assertEqual(p[0]['expiry'],4)
        self.assertEqual(len(p),1)
    def test_thin(self):
        self.assertEqual(thin(np.arange(20),3,2,10).tolist(),[2,5])
    def test_null(self):
        self.assertEqual(null_test(np.zeros(20),1,99),1.)
        self.assertGreaterEqual(null_test(np.ones(20),1,99),.01)
