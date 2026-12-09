import unittest
import numpy as np
from market_atlas_v15 import oracle
class TestV15(unittest.TestCase):
    def test_oracle(self):
        o=np.zeros(6);c=np.ones(6)
        self.assertEqual(oracle(o,c,{2:np.ones(6,dtype=bool)},0,6,0),2)
