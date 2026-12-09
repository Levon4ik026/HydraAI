"""Historical portfolio replay; never submits orders."""
import json, hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from market_atlas import HISTORY, classify
from market_atlas_v2 import valid_entries
from stage42 import load
from stage41 import stats, gate

def replay(events, a, b):
    chosen=[]; busy=-1; conflicts=duplicates=blocked=0
    for i in sorted(events):
        if not a<=i<b: continue
        rows=[r for r in events[i] if i+r[0]<b]
        if not rows: continue
        if i<busy: blocked+=1; continue
        if len({r[1] for r in rows})>1: conflicts+=1; continue
        duplicates+=len(rows)-1
        k,d,rank= min(rows,key=lambda r:r[2])
        chosen.append((i,k,d,rank)); busy=i+k
    return chosen,dict(conflicts=conflicts,duplicates=duplicates,blocked=blocked)

def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    rows3=json.loads(next(Path('atlas-input').rglob('winners.json')).read_text())
    rows6=json.loads(next(Path('atlas-v6').rglob('winners.json')).read_text())
    assert len(rows3)==360 and len(rows6)==464
    rows=rows3+rows6
    assert len(rows)==824 and all(all(gate(r['metrics'],j) for j in range(3)) for r in rows)
    rows.sort(key=lambda r:(-r['metrics'][2][0]['expectancy'], -r['metrics'][0][0]['n'],r['expiry'],r['direction'],r['labels']))
    x,t=load(HISTORY); labels,_,eligible=classify(x,t); n=len(x)
    cuts=[0,n//2,3*n//4,n]; o=x.open.to_numpy(); c=x.close.to_numpy()
    valid={k:valid_entries(t,k) for k in {r['expiry'] for r in rows}}
    events={}; seen=set(); exact=0
    for rank,r in enumerate(rows):
        k,d=r['expiry'],r['direction']
        mask=eligible.to_numpy() & valid[k]
        for label in r['labels']: mask=mask & labels[label].to_numpy()
        ix=np.flatnonzero(mask)
        key=(k,d,hashlib.sha256(ix.tobytes()).digest())
        if key in seen: exact+=1; continue
        seen.add(key)
        for i in ix: events.setdefault(int(i),[]).append((k,d,rank))
    dates=pd.to_datetime(t,utc=True,unit='s') if np.issubdtype(np.asarray(t).dtype,np.number) else pd.to_datetime(t,utc=True)
    dates=pd.DatetimeIndex(dates)
    # Rank thresholds calibrated solely on training frequency.
    ordered=sorted(events)
    def subset(limit):
        return {i:r for i in ordered if (r:=[v for v in events[i] if v[2]<limit])}
    def measure(ev,a,b):
        chosen,counts=replay(ev,a,b)
        moves=np.array([d*(c[i+k]-o[i+1]) for i,k,d,_ in chosen])
        days=len(set(dates[a:b][dates[a:b].dayofweek<5].date))
        return dict(**counts,days=days,trades_per_day=len(chosen)/max(1,days),metrics={str(p):stats(np.sign(moves-p*.0001)) for p in [0,.5,1,2]})
    days=len(set(dates[:cuts[1]][dates[:cuts[1]].dayofweek<5].date))
    # Frequency is not necessarily monotonic in rank cutoff; scan a fixed grid.
    limits=sorted(set([1,2,3,4,5,10,20,40,80,120,160,240,320,400,500,600,700,len(rows)]))
    calibration=[]
    for limit in limits:
        ev=subset(limit)
        chosen,_=replay(ev,0,cuts[1])
        calibration.append((limit,len(chosen)/max(1,days)))
    report=[]
    for target in [None,8,6,5,4,3,2,1]:
        limit=len(rows) if target is None else min(calibration,key=lambda r:(abs(r[1]-target),r[0]))[0]
        ev=subset(limit)
        report.append(dict(target=target,rank_limit=limit,splits=[measure(ev,a,b) for a,b in zip(cuts[:-1],cuts[1:])]))
    result=dict(candidates=len(rows),calibration=calibration,scenarios=report,independent_validation=False,orders_enabled=False,production_changes=False,limitations=['historical selection reuse','training frequency calibration on fixed rank grid; targets approximate','ranking by training one-pip expectancy','not stage43 admission'])
    out=Path('research/results/atlas-v8');out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
if __name__=='__main__':main()
