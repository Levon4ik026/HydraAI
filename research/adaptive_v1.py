"""Research only: causal multi-horizon nonlinear prediction."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from market_atlas_shared import prepare, replay, measure, save
from market_atlas_v2 import valid_entries

def features(x,dates):
    c=x.close
    f={}
    for k in (1,3,5,10,15,30,60,120):
        f['return'+str(k)]=c.diff(k)*10000
        f['range'+str(k)]=(x.high.rolling(k).max()-x.low.rolling(k).min())*10000
        f['vol'+str(k)]=c.diff().rolling(k).std()*10000
    f['hour']=dates.hour
    return pd.DataFrame(f).to_numpy()

def select(scores,actions,threshold):
    ix=np.flatnonzero(scores>=threshold)
    return {int(i):[actions[i]] for i in ix}

def main():
    x,dates,cuts,events,rows,o,c=prepare()
    f=features(x,dates); n=len(x); end=cuts[1]; fit=int(end*.7)
    contiguous=np.r_[False,np.diff(dates.asi8)==60*10**9]
    warm=pd.Series(contiguous).rolling(120).sum().fillna(0).to_numpy()==120
    scores=np.full(n,-1.); actions=[None]*n
    for k in (1,2,3,5,8,10,15,20,30,45,60):
        # No future gap information is used to score a live decision.
        valid=valid_entries(pd.Series(dates),k)
        ix=np.flatnonzero(warm & valid & (np.arange(n)+k<fit))
        move=c[ix+k]-o[ix+1]
        for d in (-1,1):
            model=HistGradientBoostingClassifier(max_iter=80,max_leaf_nodes=15,min_samples_leaf=100,random_state=42)
            model.fit(f[ix],d*move>.0001)
            pred=model.predict_proba(f)[:,1]
            better=warm & (pred>scores)
            for i in np.flatnonzero(better): actions[i]=(k,d,0)
            scores[better]=pred[better]
    # Historical execution requires observed uninterrupted expiry.
    valid={k:valid_entries(pd.Series(dates),k) for k in (1,2,3,5,8,10,15,20,30,45,60)}
    def ev(th):
        return {i:r for i,r in select(scores,actions,th).items() if valid[r[0][0]][i]}
    grid=[]
    for th in np.linspace(.35,.85,51):
        m=measure(ev(th),fit,end,o,c,dates)
        grid.append((float(th),m))
    scenarios=[]
    for target in (5,10,15,20):
        feasible=[(th,m) for th,m in grid if m['trades_per_day']>=target]
        if not feasible:
            scenarios.append(dict(target=target,feasible=False));continue
        th,m=max(feasible,key=lambda z:z[1]['metrics']['0']['wr'])
        scenarios.append(dict(target=target,threshold=th,calibration=m,splits=[measure(ev(th),a,b,o,c,dates) for a,b in zip(cuts[1:-1],cuts[2:])]))
    baseline={i:q for i,r in events.items() if (q:=[v for v in r if v[2]<824])}
    diagnostics=[]
    for a,b in zip(cuts[:-1],cuts[1:]):
        chosen,_=replay(baseline,a,b)
        ix=np.array([i for i,k,d,r in chosen],dtype=int)
        win=np.array([d*(c[i+k]-o[i+1])>0 for i,k,d,r in chosen])
        diagnostics.append(dict(n=len(ix),wins=int(win.sum()),win_feature_means=np.nanmean(f[ix[win]],axis=0).tolist(),other_feature_means=np.nanmean(f[ix[~win]],axis=0).tolist()))
    save('adaptive-v1',dict(scenarios=scenarios,diagnostics=diagnostics,limitations=['reused historical periods; no independent validation','fixed horizon grid; retrospective gap exclusions','baseline registry selected on all historical splits','research only; no admission']))
if __name__=='__main__':main()
