import unittest
import numpy as np
from market_coverage_mc3 import geometry,approach,shallow_sweep,confirmation,clean,build
class RangeQualityTest(unittest.TestCase):
    def stable(self):
        c=np.tile(np.r_[np.full(7,.1),np.full(8,.9)],4)
        return np.ones(60),np.zeros(60),c
    def test_balanced_repeated_visits(self):
        h,l,c=self.stable();g=geometry(h,l,c)
        self.assertTrue(g['stable']);self.assertTrue(g['balanced'])
        self.assertEqual(g['alternating_visits'],8)
    def test_unstable_range_rejected(self):
        h,l,c=self.stable();h[30:]=2
        self.assertFalse(geometry(h,l,c)['stable'])
    def test_one_way_move_not_range(self):
        h,l,c=self.stable()
        self.assertFalse(geometry(h,l,np.linspace(.1,.9,60))['stable'])
    def test_approach_direction_and_depth(self):
        self.assertTrue(approach(np.linspace(.5,.2,6),1,1))
        self.assertFalse(approach(np.linspace(.2,.5,6),1,1))
        g={'hi':1,'lo':0,'width':1}
        self.assertTrue(shallow_sweep(1,-.1,1,g))
        self.assertFalse(shallow_sweep(1,-.2,1,g))
    def test_confirmation_timestamp_and_gap(self):
        g={'lo':0,'hi':1,'width':1};c=np.array([.1,.15,.23,.3])
        h=c+.01;l=c-.01;s=np.zeros(4,int)
        self.assertEqual(confirmation(0,1,g,c,h,l,s),2)
        s[2:]=1;self.assertIsNone(confirmation(0,1,g,c,h,l,s))
    def test_confirmation_cancelled_on_new_breach(self):
        g={'lo':0,'hi':1,'width':1};c=np.array([.1,.15,.23,.3])
        l=c-.01;l[1]=-.01
        self.assertIsNone(confirmation(0,1,g,c,c+.01,l,np.zeros(4,int)))
    def test_dedup_conflicts(self):
        np.testing.assert_equal(clean([(1,1),(1,1),(2,1),(2,-1)]),[[1,1]])
