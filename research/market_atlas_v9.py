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
    # Freeze the two leaders; screen additions only on training replay.
    byrank={}
    for i,rs in events.items():
        for k,d,r in rs: byrank.setdefault(r,{})[i]=(k,d,r)
    def combine(ranks):
        ev={}
        for r in ranks:
            for i,v in byrank[r].items():ev.setdefault(i,[]).append(v)
        return ev
    def measure(ev,a,b):
        chosen,counts=replay(ev,a,b)
        moves=np.array([d*(c[i+k]-o[i+1]) for i,k,d,_ in chosen])
        days=len(set(dates[a:b][dates[a:b].dayofweek<5].date))
        return dict(**counts,days=days,trades_per_day=len(chosen)/max(1,days),metrics={str(p):stats(np.sign(moves-p*.0001)) for p in [0,.5,1,2]},hour_counts={str(h):sum(dates[i+1].hour==h for i,k,d,r in chosen) for h in range(24)})
    base=combine([0,1]); baseline=[measure(base,a,b) for a,b in zip(cuts[:-1],cuts[1:])]
    assert [r['metrics']['0']['n'] for r in baseline]==[206,137,95]
    leaders=[dict(rank=r,rule=rows[r],splits=[measure(combine([r]),a,b) for a,b in zip(cuts[:-1],cuts[1:])]) for r in [0,1]]
    overlap=len(set(byrank[0])&set(byrank[1]))
    base_train=baseline[0]['metrics']
    screened=[]
    for r in sorted(byrank):
        if r<2:continue
        m=measure(combine([0,1,r]),0,cuts[1])['metrics']
        if qualifies(m,base_train):
            screened.append(dict(rank=r,rule=rows[r],training=m,novel_signals=sum(i<cuts[1] and i not in base for i in byrank[r])))
    screened.sort(key=lambda r:(-r['training']['1']['expectancy']*r['training']['1']['n'],r['rank']))
    # Evaluate all training-qualified additions individually, never select using control.
    for row in screened:
        row['splits']=[measure(combine([0,1,row['rank']]),a,b) for a,b in zip(cuts[:-1],cuts[1:])]
    result=dict(leaders=leaders,leader_same_timestamp_overlap=overlap,baseline=baseline,screened=len(byrank)-2,qualified=len(screened),additions=screened,independent_validation=False,orders_enabled=False,production_changes=False,limitations=['historical reuse','existing registry only, no new rule discovery','individual additions not a combined optimized portfolio','training screen requires more trades, no reduction in nominal WR or one-pip EV, positive two-pip EV'])
    out=Path('research/results/atlas-v9');out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_text(json.dumps(result,indent=2));print(json.dumps(dict(qualified=len(screened),leaders=leaders,overlap=overlap,top_additions=screened[:5])),flush=True)
def qualifies(m,b):
    return m['0']['n']>b['0']['n'] and m['0']['wr']>=b['0']['wr'] and m['1']['expectancy']>=b['1']['expectancy'] and m['2']['expectancy']>0
if __name__=='__main__':main()
