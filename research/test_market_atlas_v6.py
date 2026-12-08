import unittest
from market_atlas_v6 import triples
class TripleTests(unittest.TestCase):
    def test_target_and_families(self):
        c={k:dict(family=f,kind='state') for k,f in [('a','x'),('b','y'),('c','z'),('d','x')]}
        self.assertEqual(list(triples(c,{'a'})),[('a','b','c')])
    def test_quality_excluded(self):
        c={k:dict(family=k,kind='quality' if k=='c' else 'state') for k in 'abc'}
        self.assertEqual(list(triples(c,{'a'})),[])
