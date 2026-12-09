import unittest
import numpy as np
import pandas as pd
from market_atlas_v14 import free_windows, causal_features
class TestV14(unittest.TestCase):
    def test_free(self):
        np.testing.assert_array_equal(free_windows([(2,3,1,0)],7),[1,1,0,0,0,1,1])
    def test_causal(self):
        x=pd.DataFrame(dict(close=np.arange(100.),high=np.arange(100.)+1,low=np.arange(100.)-1))
        a=causal_features(x)
        b=causal_features(x.iloc[:80])
        for k in a: np.testing.assert_allclose(a[k][:80],b[k],equal_nan=True)
