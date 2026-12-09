import unittest
from market_atlas_v11 import qualifies
class FrontierTests(unittest.TestCase):
    def test_gate(self):
        m={'metrics':{'0':{'wr':.75},'1':{'expectancy':.1},'2':{'expectancy':.01}}}
        self.assertTrue(qualifies(m,.75))
        self.assertFalse(qualifies(m,.8))
        m['metrics']['2']['expectancy']=0
        self.assertFalse(qualifies(m,.65))
