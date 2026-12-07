import unittest
from frequency_discovery import count_nonoverlap,classify
class TestFrequency(unittest.TestCase):
 def test_nonoverlap(self):
  self.assertEqual(count_nonoverlap([0,1,4,5,9,10],5),3)
 def test_unchanged_gates_and_frequency(self):
  m=[[dict(n=100,wr=.57,expectancy=.01) for _ in range(3)] for _ in range(4)]
  self.assertEqual(classify(m,[100,100,100])[0],'passed_historical')
  self.assertEqual(classify(m,[101,100,100])[0],'rejected')
  m[1][2]['wr']=.549
  self.assertEqual(classify(m,[100,100,100])[0],'failed_control')
