import sys, unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hydra_demo.engine import Candle
from hydra_demo.adaptive import Regime, CandidateStats, classify_regime, select_candidate

class AdaptiveTests(unittest.TestCase):
 def test_unknown_without_enough_bars(self):
  self.assertEqual(classify_regime([]).name,"UNKNOWN")
 def test_selector_waits_for_sample(self):
  s=CandidateStats("CAND-001","TREND",89,10,0,1,.92)
  cid,why=select_candidate(Regime("TREND",.8,""),[s],payout=.92)
  self.assertIsNone(cid); self.assertIn("WAIT",why)
 def test_selector_waits_for_edge(self):
  s=CandidateStats("CAND-001","TREND",55,45,0,1,.92)
  cid,_=select_candidate(Regime("TREND",.8,""),[s],payout=.92)
  self.assertIsNone(cid)
 def test_selector_rejects_drawdown(self):
  s=CandidateStats("CAND-001","TREND",99,1,0,4,.92)
  cid,_=select_candidate(Regime("TREND",.8,""),[s],payout=.92)
  self.assertIsNone(cid)
 def test_selector_requires_confidence_bound(self):
  s=CandidateStats("CAND-001","TREND",100,0,0,1,.92)
  cid,why=select_candidate(Regime("TREND",.8,""),[s],payout=.92)
  self.assertEqual(cid,"CAND-001")
 def test_regime_output_is_known(self):
  start=datetime(2026,1,1,tzinfo=timezone.utc)
  cs=[]
  p=1.1
  for i in range(60):
   q=p*(1.0001 if i%2==0 else 1.00012)
   cs.append(Candle(start+timedelta(minutes=i),p,max(p,q)+.00001,min(p,q)-.00001,q));p=q
  self.assertIn(classify_regime(cs).name,{"TREND","RANGE","HIGH_VOLATILITY","IMPULSE","UNKNOWN"})
if __name__=='__main__': unittest.main()
