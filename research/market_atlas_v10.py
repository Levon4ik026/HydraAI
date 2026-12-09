"""Atlas V3: training-ranked cross-family intersections; historical only."""
import json, hashlib
from pathlib import Path
import pandas as pd
import numpy as np
from market_atlas import HISTORY, classify
from market_atlas_v2 import valid_entries
from stage42 import load
from stage41 import evaluate, gate

def impulse_masks(x,t,labels,eligible):
    seg=(t.diff().ne(pd.Timedelta(minutes=1)) | t.dt.dayofweek.lt(5).ne(t.dt.dayofweek.lt(5).shift())).cumsum()
    o,h,l,c=[x[k].astype(float) for k in ('open','high','low','close')]
    span=h-l
    atr=span.groupby(seg).transform(lambda s:s.shift(1).rolling(60,min_periods=60).mean()).replace(0,np.nan)
    vol=span.groupby(seg).transform(lambda s:s.shift(1).rolling(15,min_periods=15).mean())/atr
    for sign,side in [(1,'up'),(-1,'down')]:
        wick=(h-np.maximum(o,c)) if sign==1 else (np.minimum(o,c)-l)
        contexts={'all':eligible,'quiet':vol<.8,'active':vol>=1.2,'rejection':wick>=atr,'outside_23':t.dt.hour!=23,'hour_23':t.dt.hour==23}
        for name in ['asia_utc','europe_utc','america_utc']:
            contexts[name]=labels['session_'+name]
        for duration in [1,3,5,10,20]:
            move=sign*(c-(o if duration==1 else c.groupby(seg).shift(duration)))/atr
            for strength in [2,3,4,5,6]:
                impulse=move>=strength
                for delay in [0,1,3,5]:
                    event=impulse.groupby(seg).shift(delay).fillna(False).astype(bool)
                    for ctx,mask in contexts.items():
                        yield [side,str(duration),str(strength),str(delay),ctx],np.flatnonzero((event&mask&eligible).to_numpy())
        for event_name in ['impulse_exhaustion_proxy_','failed_breakout_observed_','range_edge_rejection_']:
            for ctx,mask in contexts.items():
                yield [event_name+side,ctx],np.flatnonzero((labels[event_name+side]&mask&eligible).to_numpy())

def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    x,t=load(HISTORY); labels,catalog,eligible=classify(x,t)
    n=len(t); cuts=[0,n//2,3*n//4,n]
    o=x.open.to_numpy(); c=x.close.to_numpy()
    out=Path('research/results/atlas-v10'); out.mkdir(parents=True,exist_ok=True)
    pairs=[(names,ix) for names,ix in impulse_masks(x,t,labels,eligible) if np.searchsorted(ix,cuts[1])>=100]
    tested=qualified=passed=duplicates=0
    winners=[]
    with (out/'evaluations.jsonl').open('w') as f:
        for k in range(1,61):
            move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
            valid=valid_entries(t,k)
            seen=set()
            for names,raw in pairs:
                ix=raw[valid[raw]]
                if np.searchsorted(ix,cuts[1]-k)<100: continue
                digest=hashlib.sha256(ix.tobytes()).digest()
                if digest in seen: duplicates+=1; continue
                seen.add(digest)
                for d in (-1,1):
                    tested+=1
                    train=evaluate(ix,k,move,d,cuts[:2])
                    if not gate(train,0): continue
                    qualified+=1
                    m=evaluate(ix,k,move,d,cuts)
                    ok=all(gate(m,j) for j in range(3))
                    row=dict(labels=names,expiry=k,direction=d,metrics=m,passed_historical=ok)
                    f.write(json.dumps(row)+'\n')
                    if ok: passed+=1; winners.append(row)
            print(json.dumps(dict(expiry=k,tested=tested,qualified=qualified,passed=passed)),flush=True)
    report=dict(rules=len(pairs),tested=tested,training_qualified=qualified,passed_historical=passed,duplicate_masks_skipped=duplicates,independent_validation=False,orders_enabled=False,production_changes=False,limitations=['historical reuse','fixed impulse grid; UTC hour proxy not liquidity measurement','training failures counted but not exported','no portfolio validation'])
    (out/'summary.json').write_text(json.dumps(report,indent=2))
    (out/'winners.json').write_text(json.dumps(winners,indent=2))
    print(json.dumps(report),flush=True)
if __name__=='__main__': main()
