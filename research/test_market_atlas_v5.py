import unittest
from market_atlas_v5 import replay
class ReplayTests(unittest.TestCase):
    def test_overlap(self):
        rows,_=replay({0:[(5,1,0)],1:[(1,1,0)],5:[(1,1,0)]},0,10)
        self.assertEqual([r[0] for r in rows],[0,5])
    def test_conflict(self):
        rows,c=replay({0:[(1,1,0),(1,-1,1)]},0,10)
        self.assertEqual(rows,[]);self.assertEqual(c['conflicts'],1)
    def test_priority_and_boundary(self):
        rows,c=replay({0:[(2,1,3),(1,1,1)],9:[(1,1,0)]},0,10)
        self.assertEqual(rows,[(0,1,1,1)]);self.assertEqual(c['duplicates'],1)
