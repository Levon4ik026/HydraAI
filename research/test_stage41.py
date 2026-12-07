import unittest
import numpy as np
from stage41 import evaluate, gate
class TestStage41(unittest.TestCase):
 def test_nonoverlap_and_stress(self):
  m=evaluate(np.arange(30),5,np.full(30,.00015),1,[0,10,20,30])
  self.assertEqual(m[0][0]['n'],1)
  self.assertEqual(m[0][0]['wins'],1)
  self.assertEqual(m[3][0]['losses'],1)
  self.assertFalse(gate(m,0))
 def test_gate(self):
  m=[[dict(n=100,wr=.57,expectancy=.01) for _ in range(3)] for _ in range(4)]
  self.assertTrue(gate(m,0))
  m[1][0]['wr']=.549
  self.assertFalse(gate(m,0))
