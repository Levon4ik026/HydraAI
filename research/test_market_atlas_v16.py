import unittest
from market_atlas_v16 import choose
class V16Test(unittest.TestCase):
    def test_priority(self):
        self.assertIsNone(choose([(5,1,3),(60,-1,840)],()))
        self.assertEqual(choose([(5,1,3),(60,-1,840)],{840}),(60,-1,840))
    def test_elite_conflict(self):
        self.assertIsNone(choose([(5,1,0),(60,-1,840)],{0,840}))
