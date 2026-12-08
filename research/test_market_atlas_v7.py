import unittest
from market_atlas_v7 import replay
class CombinedReplayTests(unittest.TestCase):
    def test_overlap_and_priority(self):
        chosen,counts=replay({0:[(5,1,1),(3,1,0)],1:[(2,1,2)],3:[(2,1,3)]},0,10)
        self.assertEqual(chosen,[(0,3,1,0),(3,2,1,3)])
        self.assertEqual(counts['blocked'],1)
        self.assertEqual(counts['duplicates'],1)
    def test_conflict(self):
        chosen,counts=replay({0:[(2,1,0),(2,-1,1)]},0,10)
        self.assertEqual(chosen,[])
        self.assertEqual(counts['conflicts'],1)
