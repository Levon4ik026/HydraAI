"""Research-only V7 conditional expiry selection, frozen direction and raw signals."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from market_atlas_shared import prepare
from market_atlas_v2 import valid_entries
from adaptive_v2 import event_features,closed_context,passes
from stage41 import stats

HORIZONS=tuple(range(1,61))
OUT=Path('research/results/v7-adaptive-expiry')

def signal_rows(events):
    result=[]
    for i,rs in sorted(events.items()):
        r=[v for v in rs if v[2]<824]
        if not r or len({v[1] for v in r})!=1: continue
        k,d,rank=min(r,key=lambda v:v[2])
        result.append((i,k,d,rank,len(r)))
    return np.asarray(result,dtype=np.int64).reshape(-1,5)

def design(x,t,signals):
    e,regime=event_features(x,t)
    f=pd.concat([e,closed_context(x,t)],axis=1).replace([np.inf,-np.inf],np.nan)
    i,k,d,rank,count=signals.T
    z=f.to_numpy(dtype=np.float32)[i]
    return np.column_stack([z,k,d,np.log1p(rank),np.log1p(count),regime[i]]).astype(np.float32)

def fit_scores(f,signals,fit,o,c,valid):
    i,k,d,rank,count=signals.T
    p=np.full((len(i),60),-1.,dtype=np.float32)
    later=np.flatnonzero(i>=fit)
    for h in HORIZONS:
        ix=np.flatnonzero((i+h<fit)&valid[h][i])
        if len(ix)<500: continue
        y=(d[ix]*(c[i[ix]+h]-o[i[ix]+1])>.0001).astype(int)
        if len(np.unique(y))<2: continue
        model=HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=15,min_samples_leaf=100,early_stopping=False,random_state=42)
        model.fit(f[ix],y)
        p[later,h-1]=model.predict_proba(f[later])[:,1]
    return p

def choose(p,original,cap,penalty,threshold,fallback):
    h=np.arange(1,cap+1)
    adjusted=p[:,:cap]-penalty*h/60
    best=np.argmax(adjusted,axis=1)
    confidence=p[np.arange(len(p)),best]
    expiry=np.where(confidence>=threshold,best+1,original if fallback else 0)
    return expiry.astype(int)

def replay(signals,expiry,a,b,valid,o,c,t):
    busy=-1; chosen=[]; censored=0; blocked=0; counts={}
    for (i,k,d,rank,count),h in zip(signals,expiry):
        if i<a:continue
        if i>=b:break
        if not h or i+h>=b:continue
        if i<busy:blocked+=1;continue
        busy=i+h
        if not valid[h][i]:censored+=1;continue
        chosen.append(d*(c[i+h]-o[i+1]))
        counts[int(h)]=counts.get(int(h),0)+1
    moves=np.asarray(chosen)
    days=int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique())
    return dict(days=days,trades_per_day=len(moves)/max(1,days),censored=censored,blocked=blocked,expiry_counts=counts,
        metrics={str(p):stats(np.sign(moves-p*.0001)) for p in (0,.5,1,2)})

def main():
    x,dates,cuts,events,rows,o,c=prepare()
    t=pd.Series(dates); signals=signal_rows(events); end=cuts[1]; fit=int(end*.7)
    valid={h:valid_entries(t,h) for h in HORIZONS}
    f=design(x,t,signals); p=fit_scores(f,signals,fit,o,c,valid)
    original=signals[:,1]
    bounds=[(fit,end),(end,cuts[2]),(cuts[2],cuts[3])]
    def measure(expiry,part):return replay(signals,expiry,*part,valid,o,c,t)
    baseline=[measure(original,part) for part in bounds]
    grid=[]
    for cap in (15,30,45,60):
        for penalty in (0,.03,.06,.12):
            for threshold in (.0,.45,.50,.55,.60,.65,.70):
                for fallback in (False,True):
                    rule=(cap,penalty,threshold,fallback)
                    exp=choose(p,original,*rule)
                    m=measure(exp,bounds[0])
                    grid.append((rule,m))
    scenarios=[]
    for target in (5,10,15,20):
        feasible=[z for z in grid if z[1]['trades_per_day']>=target]
        if not feasible:
            scenarios.append(dict(target=target,feasible=False));continue
        qualified=[z for z in feasible if passes(z[1],100)]
        rule,cal=max(qualified or feasible,key=lambda z:(z[1]['metrics']['1']['expectancy'],z[1]['metrics']['0']['wr'],-abs(z[1]['trades_per_day']-target)))
        exp=choose(p,original,*rule)
        ms=[cal]+[measure(exp,part) for part in bounds[1:]]
        scenarios.append(dict(target=target,rule=dict(cap=rule[0],penalty=rule[1],threshold=rule[2],fallback=rule[3]),
            splits=ms,passed_historical=passes(ms[0],100) and all(passes(m,50) for m in ms[1:]),
            goal_met=all(m['trades_per_day']>=target and m['metrics']['0']['wr']>=.70 and passes(m,50) for m in ms)))
    report=dict(mode='v7-adaptive-expiry',raw_signal_minutes=len(signals),horizons=len(HORIZONS),policies_tested=len(grid),
        baseline=baseline,scenarios=scenarios,independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['registry selected on reused history','original V7 signal eligibility includes retrospective continuity for original expiry','dynamic replay of precomputed signal minutes, not live broker execution','changed expiry gaps censored without substituting a hindsight action','direction fixed by V7','fit uses only outcomes resolved before fit boundary; policy chosen on separate calibration'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report),flush=True)

if __name__=='__main__':main()
