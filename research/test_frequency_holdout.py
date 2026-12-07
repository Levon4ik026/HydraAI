import unittest
from frequency_holdout import similarity,portfolio
class TestFrequencyHoldout(unittest.TestCase):
 def test_overlap(self):
  self.assertEqual(similarity({1,2},{1,2},10),(2,1.,1.))
  self.assertEqual(similarity({1},{2},10)[0],0)
  self.assertEqual(similarity(set(),set(),10),(0,0.,None))
 def test_one_position(self):
  rows=[(0,2,'b',5,.1),(0,1,'a',3,.1),(1,0,'c',2,.1),(3,3,'d',4,-.1)]
  self.assertEqual([r[2] for r in portfolio(rows)],['a','d'])
