import unittest
import numpy as np
import pandas as pd
from ohlc_morphology import morphology,signal_features,path_ambiguity

class MorphologyTest(unittest.TestCase):
    def frame(self):
        c=1+np.arange(100)*.00001
        return pd.DataFrame(dict(open=c-.00002,high=c+.0002,low=c-.0002,close=c))
    def test_causal(self):
        x=self.frame();a=morphology(x)
        x.loc[80:,'close']=9
        b=morphology(x)
        for name in a:np.testing.assert_equal(a[name][:80],b[name][:80])
    def test_direction_alignment(self):
        x=self.frame()
        s=np.array([[70,5,1,0,1],[70,5,-1,0,1]])
        f=signal_features(x,s)
        self.assertAlmostEqual(f['body'][0],-f['body'][1])
        self.assertEqual(f['range_ratio'][0],f['range_ratio'][1])
    def test_ambiguous_path(self):
        x=self.frame();s=np.array([[0,5,1,0,1]])
        self.assertEqual(path_ambiguity(x,s,0,100)['1']['both'],1)
