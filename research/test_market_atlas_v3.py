import unittest
from market_atlas_v3 import intersections
class TestPairs(unittest.TestCase):
    def test_cross_family(self):
        c={'a':dict(kind='event',family='x'),'b':dict(kind='event',family='y'),'c':dict(kind='quality',family='z'),'d':dict(kind='event',family='x')}
        self.assertEqual(list(intersections(None,c)),[('a','b'),('b','d')])
