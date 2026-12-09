"""Adaptive V2: causal closed-bar context, event sequences, specialist models.
Historical experiment only. No broker imports or order submission.
"""
import argparse, hashlib, itertools, json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from stage42 import load, HISTORY
from stage41 import stats
from market_atlas_v2 import valid_entries

HORIZONS=(1,2,3,5,8,10,15,20,30,40,50,60)
MODES=('mtf','sequence','specialists')
EXPECTED='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
ROOT=Path('research/results/adaptive-v2')

def closed_context(x,t):
    # Source timestamps designate M1 bar opens; decision at M1 close.
    a=x[['open','high','low','close']].copy()
    a.index=pd.DatetimeIndex(t)
    decision=a.index+pd.Timedelta(minutes=1)
    out={}
    for k in (5,15,30,60,240):
        g=a.resample(f'{k}min',closed='left',label='right')
        bars=g.agg({'open':'first','high':'max','low':'min','close':'last'})
        bars.loc[g.size()!=k,:]=np.nan
        span=(bars.high-bars.low)*1e4
        f=pd.DataFrame({'body':(bars.close-bars.open)*1e4,'span':span,
                        'position':(bars.close-bars.low)/(bars.high-bars.low).replace(0,np.nan),
                        'ret3':bars.close.diff(3)*1e4,
                        'relative_span':span/span.rolling(12,min_periods=6).median().replace(0,np.nan)})
        v=f.reindex(decision,method='ffill')
        for col in v: out[f'm{k}_{col}']=v[col].to_numpy()
    return pd.DataFrame(out,index=x.index)

def event_features(x,t):
    c=x.close; delta=c.diff(); span=x.high-x.low
    atr=span.rolling(60,min_periods=60).mean().replace(0,np.nan)
    f={}
    for k in (3,5,10,15,30,60,120):
        hi=x.high.shift().rolling(k).max(); lo=x.low.shift().rolling(k).min()
        f[f'ret{k}']=c.diff(k)/atr
        f[f'eff{k}']=c.diff(k)/delta.abs().rolling(k).sum().replace(0,np.nan)
        f[f'pos{k}']=(c-lo)/(hi-lo).replace(0,np.nan)
        f[f'breakup{k}']=(c-hi)/atr; f[f'breakdown{k}']=(lo-c)/atr
    f['body']=(c-x.open)/atr
    f['upper_wick']=(x.high-x[['open','close']].max(axis=1))/atr
    f['lower_wick']=(x[['open','close']].min(axis=1)-x.low)/atr
    f['compression']=span.rolling(5).mean()/atr
    e=pd.DataFrame(f)
    # Observable event history, not future-confirmed pivots.
    for name in ('eff15','pos30','breakup15','breakdown15','body','compression'):
        for lag in (1,3,5,10):
            e[f'{name}_lag{lag}']=e[name].shift(lag)
    e['hour_sin']=np.sin(2*np.pi*t.dt.hour/24)
    e['hour_cos']=np.cos(2*np.pi*t.dt.hour/24)
    trend=e.eff60.abs()>.35
    impulse=e.body.abs()>1.5
    breakout=(e.breakup30>0)|(e.breakdown30>0)
    pullback=trend & (e.eff5*e.eff60<0)
    regime=np.select([impulse,breakout,pullback,trend],[0,1,2,3],default=4)
    return e,regime

def predict(x,t,mode,fit):
    e,regime=event_features(x,t)
    if mode=='sequence': f=e
    elif mode=='mtf':
        f=pd.concat([e[[c for c in e if '_lag' not in c]],closed_context(x,t)],axis=1)
    else: f=pd.concat([e,closed_context(x,t)],axis=1)
    f=f.replace([np.inf,-np.inf],np.nan).to_numpy(dtype=np.float32)
    n=len(x); i=np.arange(n); o=x.open.to_numpy(); c=x.close.to_numpy()
    cont=t.diff().eq(pd.Timedelta(minutes=1)) & t.dt.dayofweek.lt(5)
    warm=cont.rolling(180).sum().eq(180).to_numpy()
    score=np.full(n,-1.,dtype=np.float32); expiry=np.zeros(n,dtype=np.int16); direction=np.zeros(n,dtype=np.int8)
    for k in HORIZONS:
        valid=valid_entries(t,k)
        for group in (range(5) if mode=='specialists' else [-1]):
            mask=warm & ((regime==group) if group>=0 else True)
            ix=np.flatnonzero(mask & valid & (i+k<fit))
            if len(ix)<500: continue
            move=c[ix+k]-o[ix+1]
            y=np.where(move>.0001,1,np.where(move<-.0001,-1,0))
            if len(np.unique(y))<2: continue
            model=HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=15,min_samples_leaf=100,early_stopping=False,random_state=42)
            model.fit(f[ix],y)
            target=np.flatnonzero(mask & (i>=fit))
            prob=model.predict_proba(f[target])
            for d in (-1,1):
                col=np.flatnonzero(model.classes_==d)
                if not len(col): continue
                p=prob[:,col[0]]; better=p>score[target]; at=target[better]
                score[at]=p[better]; expiry[at]=k; direction[at]=d
    return score,expiry,direction

def replay_policy(pred,threshold,a,b,valid,o,c,t):
    score,expiry,direction=pred
    chosen=[]; busy=-1; censored=0
    for i in np.flatnonzero(score[a:b]>=threshold)+a:
        k=int(expiry[i]); d=int(direction[i])
        if k<=0 or i<busy: continue
        if i+k>=b: break
        busy=i+k
        # A future discontinuity cannot cause a different action to be selected.
        if not valid[k][i]: censored+=1; continue
        chosen.append(d*(c[i+k]-o[i+1]))
    moves=np.array(chosen)
    days=int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique())
    return dict(days=days,trades_per_day=len(moves)/max(1,days),censored=censored,
                metrics={str(p):stats(np.sign(moves-p*.0001)) for p in (0,.5,1,2)})

def combine(preds):
    s,k,d=(a.copy() for a in preds[0])
    for ss,kk,dd in preds[1:]:
        better=ss>s; s[better]=ss[better]; k[better]=kk[better]; d[better]=dd[better]
    return s,k,d

def passes(m,n):
    q=m['metrics']
    return q['0']['n']>=n and q['0']['wr']>=.57 and q['0.5']['wr']>=.55 and q['1']['expectancy']>0 and q['2']['expectancy']>0

def evaluate(preds,t,o,c,fit,end,control):
    valid={k:valid_entries(t,k) for k in HORIZONS}
    n=len(t)
    grid=[]
    for name,p in preds.items():
        for th in np.arange(.30,.851,.01):
            m=replay_policy(p,float(th),fit,end,valid,o,c,t)
            grid.append((name,float(th),m))
    scenarios=[]
    for target in (5,10,15,20):
        feasible=[z for z in grid if z[2]['trades_per_day']>=target]
        if not feasible:
            scenarios.append(dict(target=target,feasible=False)); continue
        # Prefer actual target band, then highest calibration win rate.
        band=[z for z in feasible if z[2]['trades_per_day']<=target+2]
        pool=band or feasible
        qualified=[z for z in pool if passes(z[2],100)]
        name,th,m=max(qualified or pool,key=lambda z:(z[2]['metrics']['0']['wr'],z[2]['metrics']['1']['expectancy'],-abs(z[2]['trades_per_day']-target)))
        later=[replay_policy(preds[name],th,a,b,valid,o,c,t) for a,b in [(end,control),(control,n)]]
        scenarios.append(dict(target=target,policy=name,threshold=th,calibration=m,splits=later,
            passed_historical=passes(m,100) and all(passes(z,50) for z in later),
            goal_met=all(z['trades_per_day']>=target and z['metrics']['0']['wr']>=.70 and passes(z,50) for z in [m]+later)))
    return scenarios

def main(mode):
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY); n=len(x); end=n//2; fit=int(end*.7); control=3*n//4
    out=ROOT/mode; out.mkdir(parents=True,exist_ok=True)
    if mode in MODES:
        p=predict(x,t,mode,fit)
        np.savez_compressed(out/'predictions.npz',score=p[0],expiry=p[1],direction=p[2])
        preds={mode:p}
    else:
        raw={}
        for name in MODES:
            with np.load(next((Path('adaptive-input')/name).rglob('predictions.npz')),allow_pickle=False) as z:
                raw[name]=tuple(z[key] for key in ('score','expiry','direction'))
            assert all(len(a)==n for a in raw[name])
        preds=dict(raw)
        for count in (2,3):
            for names in itertools.combinations(MODES,count):
                preds['+'.join(names)]=combine([raw[name] for name in names])
    report=dict(mode=mode,scenarios=evaluate(preds,t,x.open.to_numpy(),x.close.to_numpy(),fit,end,control),
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['reused historical archive','M1 timestamps assumed bar opens','fixed horizon grid','censored gaps excluded from measured outcomes','specialist families are causal heuristic proxies; no production admission'])
    (out/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=(*MODES,'optimizer'));main(p.parse_args().mode)
