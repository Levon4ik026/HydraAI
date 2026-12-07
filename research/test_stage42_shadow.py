import unittest
import numpy as np
from stage42_shadow import selected
from stage42 import WARMUP
class TestShadow(unittest.TestCase):
 def test_warmup_and_nonoverlap(self):
  self.assertEqual(list(selected(np.array([WARMUP-1,WARMUP,WARMUP+1,WARMUP+5]),5,WARMUP+8)),[(WARMUP,True),(WARMUP+5,False)])
 def test_pending_boundary(self):
  self.assertEqual(list(selected(np.array([WARMUP]),30,WARMUP+30)),[(WARMUP,False)])
