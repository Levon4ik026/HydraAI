"""Research-only: empirical cycle, anomaly and online regime predictability."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas_v2 import valid_entries
from stage41 import stats
from adaptive_v2 import passes

EXPECTED='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
OUT=Path('research/results/empirical-regimes')
HORIZONS=range(1,61)
WINDOW=28800

def groups(x,t):
    c=x.close; delta=c.diff()
    span=x.high-x.low
    atr=span.rolling(60,min_periods=60).mean().replace(0,np.nan)
    slow=span.rolling(240,min_periods=240).mean().replace(0,np.nan)
    def bins(v,edges):
        return np.digitize(v.fillna(0).to_numpy(),edges)
    z5=bins(c.diff(5)/atr,[-2,-.75,.75,2])
    z30=bins(c.diff(30)/atr,[-4,-1,1,4])
    shock=bins(span/atr,[.5,1.5,3])
    trend=bins(c.diff(60)/delta.abs().rolling(60).sum().replace(0,np.nan),[-.35,-.1,.1,.35])
    vol=bins(atr/slow,[.75,1.25])
    return dict(cycles=(t.dt.dayofweek.to_numpy()*48+t.dt.hour.to_numpy()*2+t.dt.minute.to_numpy()//30),
        anomalies=(z5*5+z30)*4+shock,regimes=trend*3+vol)

def posterior(group,observed,y,h,fit,adaptive=False,window=WINDOW):
    """Fit prior only on resolved outcomes; online updates only from settled labels."""
    n=len(group); out=np.full(n,-1.,dtype=np.float32)
    for g in np.unique(group):
        at=np.flatnonzero(group==g)
        obs=at[observed[at]]
        past=obs[obs+h<fit]
        if len(past)<200:continue
        prior=(float(y[past].sum())+10)/(len(past)+20)
        target=at[at>=fit]
        if not adaptive:
            out[target]=prior;continue
        # An outcome from signal j is observable at the close of j+h.
        lo=np.searchsorted(obs,target-window,side='left')
        hi=np.searchsorted(obs,target-h,side='right')
        lo=np.minimum(lo,hi)
        total=np.r_[0,np.cumsum(y[obs],dtype=np.int64)]
        out[target]=(total[hi]-total[lo]+200*prior)/(hi-lo+200)
    return out

def replay(pred,th,a,b,valid,o,c,t):
    score,expiry,direction=pred
    busy=-1; chosen=[]; censored=0
    for i in np.flatnonzero(score[a:b]>=th)+a:
        h=int(expiry[i])
        if h<=0 or i<busy or i+h>=b:continue
        busy=i+h
        if not valid[h][i]:censored+=1;continue
        chosen.append(int(direction[i])*(c[i+h]-o[i+1]))
    m=np.asarray(chosen)
    dates=t.iloc[a:b];days=int(dates[dates.dt.dayofweek<5].dt.normalize().nunique())
    return dict(days=days,trades_per_day=len(m)/max(1,days),censored=censored,metrics={str(p):stats(np.sign(m-p*.0001)) for p in (0,.5,1,2)})

def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(x);fit=int(n*.35);end=n//2;control=3*n//4
    o=x.open.to_numpy();c=x.close.to_numpy()
    contiguous=t.diff().eq(pd.Timedelta(minutes=1))&t.dt.dayofweek.lt(5)
    warm=contiguous.rolling(240).sum().eq(240).to_numpy()
    gs=groups(x,t)
    configs=[('cycles',False),('anomalies',False),('regimes',False),('regimes',True)]
    preds={}
    for name,online in configs:
        for penalty in (0.,.04):
            preds[(name,online,penalty)]=(np.full(n,-1.,dtype=np.float32),np.zeros(n,dtype=np.int16),np.zeros(n,dtype=np.int8))
    valid={h:valid_entries(t,h) for h in HORIZONS}
    for h in HORIZONS:
        move=np.zeros(n);move[:-h]=c[h:]-o[1:n-h+1]
        observed=warm&valid[h]
        for d in (-1,1):
            y=(d*move>.0001).astype(np.int8)
            for name,online in configs:
                p=posterior(gs[name],observed,y,h,fit,online)
                for penalty in (0.,.04):
                    score,expiry,direction=preds[(name,online,penalty)]
                    # Store probability minus duration penalty consistently.
                    q=p-penalty*h/60
                    better=warm&(p>=0)&(q>score)
                    score[better]=q[better];expiry[better]=h;direction[better]=d
    bounds=[(fit,end),(end,control),(control,n)]
    def measure(key,th,part):return replay(preds[key],th,*part,valid,o,c,t)
    grid=[]
    for key in preds:
        for th in np.arange(.40,.801,.01):
            grid.append((key,float(th),measure(key,float(th),bounds[0])))
    scenarios=[]
    for family in ('cycles','anomalies','regimes','all'):
        for target in (5,10,15,20):
            feasible=[z for z in grid if (family=='all' or z[0][0]==family) and z[2]['trades_per_day']>=target]
            if not feasible:
                scenarios.append(dict(family=family,target=target,feasible=False));continue
            band=[z for z in feasible if z[2]['trades_per_day']<=target+2]
            pool=band or feasible
            qualified=[z for z in pool if passes(z[2],100)]
            key,th,m=max(qualified or pool,key=lambda z:(z[2]['metrics']['1']['expectancy'],z[2]['metrics']['0']['wr'],-abs(z[2]['trades_per_day']-target)))
            ms=[m]+[measure(key,th,p) for p in bounds[1:]]
            scenarios.append(dict(family=family,target=target,policy=dict(group=key[0],online=key[1],duration_penalty=key[2],threshold=th),
                splits=ms,passed_historical=passes(ms[0],100) and all(passes(v,50) for v in ms[1:]),
                goal_met=all(v['trades_per_day']>=target and v['metrics']['0']['wr']>=.70 and passes(v,50) for v in ms)))
    report=dict(mode='empirical-regimes',horizons=60,policies_tested=len(grid),scenarios=scenarios,
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['reused historical archive','overlapping training labels are not independent observations','online regime updates use settled past outcomes including earlier observations in evaluation periods','future gaps censored; no hindsight replacement action','fixed group definitions and window','no new quotes or tick reconstruction'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)

if __name__=='__main__':main()
