"""MB2: descriptive clock, impulse symmetry, transitions and feed diagnostics."""
import json,hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from strategy_library_sl2 import EXPECTED
from market_atlas import classify
from market_atlas_v2 import valid_entries
from market_state_engine_v2 import layers
from market_behavior_mb1 import describe
OUT=Path('research/results/market-behavior-mb2')
def impulse(c,atr,seg,duration):
    return (c-c.groupby(seg).shift(duration))/atr
def disjoint(ix,h):
    out=[];busy=-1
    for i in ix:
        if i>=busy:out.append(i);busy=i+h
    return np.asarray(out,dtype=int)
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    labels,catalog,eligible=classify(x,t);e=eligible.to_numpy()
    eng=layers(x,t,labels,catalog,eligible)
    seg=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum()
    atr=(x.high-x.low).groupby(seg).transform(lambda s:s.shift().rolling(60,min_periods=60).mean()).replace(0,np.nan)
    hours=t.dt.hour.to_numpy()
    masks={'hour:'+str(k):e&(hours==k) for k in range(24)}
    for duration in (1,3,5,15,30):
        z=impulse(x.close,atr,seg,duration).to_numpy()
        for d in (-1,1):
            for name,lo,hi in [('moderate',2,4),('strong',4,np.inf)]:
                m=e&(d*z>=lo)&(d*z<hi)
                for ctx,cm in [('all',e),('23',hours==23),('outside23',hours!=23)]:
                    masks[f'impulse:{duration}:{d}:{name}:{ctx}']=m&cm
    regime=eng['regime'];prev=np.r_[['unknown'],regime[:-1]]
    for a in sorted(set(regime)-{'unknown'}):
        for b in sorted(set(regime)-{'unknown',a}):
            masks[f'transition:{a}:{b}']=e&(prev==a)&(regime==b)&np.r_[False,seg.to_numpy()[1:]==seg.to_numpy()[:-1]]
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    OUT.mkdir(parents=True,exist_ok=True)
    selected=[]
    with (OUT/'maps.jsonl').open('w') as f:
        for h in range(1,61):
            valid=valid_entries(t,h);move=np.zeros(n);move[:-h]=c[h:]-o[1:n-h+1]
            for key,m in masks.items():
                parts=[]
                for a,b in bounds:
                    ix=np.flatnonzero(m[a:b-h]&valid[a:b-h])+a
                    j=disjoint(ix,h)
                    parts.append(dict(all=describe(move[ix]),disjoint=describe(move[j]),censored=int(np.sum(m[a:b-h]&~valid[a:b-h]))))
                row=dict(context=key,horizon=h,splits=parts)
                f.write(json.dumps(row,allow_nan=False)+'\n')
                if h==60 and key.startswith('hour:'):selected.append(row)
    feed=[]
    gap=np.r_[np.nan,(o[1:]-c[:-1])*1e4]
    contiguous=np.r_[False,seg.to_numpy()[1:]==seg.to_numpy()[:-1]]
    for a,b in bounds:
        for hour in range(24):
            m=(hours==hour)&(np.arange(n)>=a)&(np.arange(n)<b)&(t.dt.dayofweek.to_numpy()<5)
            j=m&contiguous
            feed.append(dict(split_start=a,hour=hour,n=int(m.sum()),noncontiguous=int((m&~contiguous).sum()),gap=describe(gap[j]/1e4),zero_range=int((m&(x.high.to_numpy()==x.low.to_numpy())).sum()),median_range_pips=float(np.median((x.high-x.low).to_numpy()[m])*1e4) if m.any() else None))
    report=dict(mode='market-behavior-mb2',contexts=len(masks),horizons=60,clock60=selected,feed=feed,independent_validation=False,limitations=['fixed impulse bins are engineering choices, not optimized','transition labels are lagged Atlas regimes','disjoint outcomes per context are descriptive, not a portfolio; future gaps censored','OHLC cannot establish source authenticity or executable prices','no new strategy admission'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
