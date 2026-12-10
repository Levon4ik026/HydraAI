import unittest
import numpy as np
from strategy_library_sl5 import episode_mask,nominate,EPISODES
from strategy_library_sl4 import CONTEXT
class StrategyEpisodeTest(unittest.TestCase):
    def test_strict_order_and_expiry(self):
        a=np.array([0,1,0,0,0,0],bool);b=np.array([0,1,0,1,0,0],bool);seg=np.zeros(6,int)
        self.assertEqual(episode_mask(a,b,seg,2,1).tolist(),[False,False,False,True,True,False])
    def test_no_bridge(self):
        a=np.array([1,0,0,0],bool);b=np.array([0,0,1,0],bool)
        self.assertFalse(episode_mask(a,b,np.array([0,0,1,1]),5,5).any())
    def test_reverse_order(self):
        a=np.array([0,0,1,0],bool);b=np.array([1,0,0,0],bool)
        self.assertFalse(episode_mask(a,b,np.zeros(4,int),5,5).any())
    def test_no_nomination_under_minimum(self):
        self.assertIsNone(nominate([(1,{'metrics':{'0':{'n':99}}})]))
    def test_prefix_invariance(self):
        a=np.array([1,0,0,1,0,0],bool);b=np.array([0,1,0,0,1,0],bool);seg=np.zeros(6,int)
        full=episode_mask(a,b,seg,3,2)
        for k in range(1,7):
            np.testing.assert_equal(full[:k],episode_mask(a[:k],b[:k],seg[:k],3,2))
    def test_mapping(self):
        self.assertEqual(set(EPISODES),set(CONTEXT))
