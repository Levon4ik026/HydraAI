"""Read-only selection of the latest completed historical entry; never an order."""
from datetime import timedelta
from .adaptive import classify_regime
from .engine import candidate_signals
from datetime import datetime

EXPIRIES = {'CAND-001':5,'CAND-008':30,'CAND-010':60,'CAND-012':5,'CAND-014':30}

def select_observed(candles, regime, eligible, *, generator=candidate_signals):
    if not candles or regime.name == 'UNKNOWN':
        return None
    latest = candles[-1].timestamp
    previous = [c for c in candles if c.timestamp < latest][-60:]
    if len(previous) != 60 or any(b.timestamp-a.timestamp != timedelta(minutes=1) for a,b in zip(previous,previous[1:]+[candles[-1]])):
        return None
    if classify_regime(previous).name != regime.name:
        return None
    matches = [s for s in generator(candles) if s.candidate_id in eligible and EXPIRIES.get(s.candidate_id)==s.expiry_minutes and s.direction in ('CALL','PUT') and datetime.fromisoformat(s.entry_time)==latest]
    return min(matches,key=lambda s:s.candidate_id,default=None)
