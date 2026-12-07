import unittest
import numpy as np
from portfolio_walkforward import replay,metrics,passes,choose
class TestPortfolioWalkforward(unittest.TestCase):
 def test_priority_and_nonoverlap(self):
  events={'a':(np.array([0,2,4,8]),4,np.array([1.,2.,3.,4.])), 'b':(np.array([0,1,3,5,7]),2,np.array([-1.,-2.,-3.,-4.,-5.]))}
  ix,m=replay(['a','b'],events,0,10)
  self.assertEqual(ix.tolist(),[0,4])
  self.assertEqual(m.tolist(),[1.,3.])
  ix,m=replay(['b','a'],events,0,10)
  self.assertEqual(ix.tolist(),[0,2,7])
 def test_end_boundary(self):
  e={'a':(np.array([0,1,2,3,4,5]),2,np.ones(6))}
  self.assertEqual(replay(['a'],e,2,6)[0].tolist(),[2])
 def test_gates(self):
  self.assertTrue(passes(metrics(np.full(100,.001)),100))
  self.assertFalse(passes(metrics(np.full(99,.001)),100))
  self.assertFalse(passes(metrics(np.full(100,.00004)),100))
 def test_future_not_seen(self):
  ids=[dict(candidate_id='a',source='stage39'),dict(candidate_id='b',source='stage39')]
  ix=np.arange(0,1000,2)
  e={'a':(ix,1,np.full(len(ix),.001)), 'b':(ix,1,np.full(len(ix),.001))}
  first,fit=choose(ids,e,800,lambda a,b:max(1,(b-a)//100))
  e['a'][2][ix>=800]=-1
  e['b'][2][ix>=800]=-1
  second,fit2=choose(ids,e,800,lambda a,b:max(1,(b-a)//100))
  self.assertEqual(first,second)
  self.assertEqual(fit['groups'],1)
  self.assertEqual(len(first),1)
