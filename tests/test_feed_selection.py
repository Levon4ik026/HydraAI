from datetime import datetime, timezone, timedelta
from hydra_demo.engine import Candle, Signal
from hydra_demo.adaptive import classify_regime, Regime
from hydra_demo.feed_selection import select_observed

def test_selection():
    t=datetime(2026,11,30,12,tzinfo=timezone.utc)
    cs=[Candle(t+timedelta(minutes=i),1,1,1,1) for i in range(275)]
    r=classify_regime(cs)
    def sig(cid, expiry, age=0):
        return Signal(cid,'test','PUT',t.isoformat(),(cs[-1].timestamp-timedelta(minutes=age)).isoformat(),expiry,1,'test')
    gen=lambda _: [sig('CAND-012',5),sig('CAND-001',5),sig('CAND-008',30,1)]
    assert select_observed(cs,r,{'CAND-001','CAND-012'},generator=gen).candidate_id=='CAND-001'
    assert select_observed(cs,r,{'CAND-012'},generator=gen).candidate_id=='CAND-012'
    assert select_observed(cs,r,{'CAND-008'},generator=gen) is None
    assert select_observed(cs,r,set(),generator=gen) is None
    assert select_observed(cs,Regime('UNKNOWN',0,''),{'CAND-001'},generator=gen) is None
    assert select_observed(cs,r,{'CAND-001'},generator=lambda _: [sig('CAND-001',30)]) is None
    assert select_observed(cs[:-2]+cs[-1:],r,{'CAND-001'},generator=gen) is None
