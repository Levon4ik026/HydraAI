import pandas as pd
import numpy as np
import json
from pathlib import Path
x=pd.read_csv('research/data/eurusd_research_clean.csv')
t=pd.to_datetime(x.iloc[:,0],utc=True)
assert t.is_monotonic_increasing and t.is_unique
c=x['close']; o=x['open']; h=x['high']; l=x['low']
r=c.diff(); atr=(h-l).rolling(60).mean().replace(0,np.nan)
trend=(c-c.rolling(120).mean())/atr
vol=atr/atr.rolling(1440).median()
n=len(x); cuts=[0,n//2,3*n//4,n]
def stats(a):
 w=int((a>0).sum()); loss=int((a<0).sum()); ties=int((a==0).sum()); pnl=np.where(a>0,.92,np.where(a<0,-1.,0.))
 eq=np.r_[0,np.cumsum(pnl)]; streak=best=0
 for v in a:
  if v<0: streak+=1; best=max(best,streak)
  elif v>0: streak=0
 return dict(n=len(a),wins=w,losses=loss,ties=ties,wr=w/max(1,len(a)),expectancy=float(pnl.mean()) if len(a) else 0,drawdown=float((np.maximum.accumulate(eq)-eq).max()),loss_streak=best)
rows=[]
days=t.dt.floor('D'); trading_days=int(days[t.dt.dayofweek<5].nunique())
state10=pd.Series(np.select([trend<-2,trend>2],['down','up'],default='flat'))+'_'+pd.Series(np.select([vol<.8,vol>1.2],['low','high'],default='normal'))
valid11={k:((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5) for k in [5,30,60]}
features13={'trend':trend,'vol':vol,'body':(c-o)/atr,'upper_wick':(h-pd.concat([o,c],axis=1).max(axis=1))/atr,'lower_wick':(pd.concat([o,c],axis=1).min(axis=1)-l)/atr}
for p in [5,15,30,60,120]:
 features13['move%d'%p]=c.diff(p)/atr
 features13['efficiency%d'%p]=c.diff(p)/r.abs().rolling(p).sum().replace(0,np.nan)
 features13['range%d'%p]=(h.rolling(p).max()-l.rolling(p).min())/atr
 features13['accel%d'%p]=(c.diff(p)-c.diff(p).shift(p))/atr
 features13['location%d'%p]=(c-l.rolling(p).min())/(h.rolling(p).max()-l.rolling(p).min()).replace(0,np.nan)
features14=dict(features13)
for p in [5,10,20,40,80,160]:
 mean=c.rolling(p).mean()
 features14['slope%d'%p]=mean.diff(p)/atr
 features14['distance%d'%p]=(c-mean)/atr
 features14['up_fraction%d'%p]=(r>0).rolling(p).mean()
 features14['range_ratio%d'%p]=(h-l).rolling(p).mean()/atr
 features14['body_balance%d'%p]=(c-o).rolling(p).sum()/(c-o).abs().rolling(p).sum().replace(0,np.nan)
 features14['return_skew%d'%p]=r.rolling(p).skew()
features15=dict(features14)
hour15=t.dt.hour
features15['asia_utc']=hour15.between(0,7).astype(float)
features15['europe_utc']=hour15.between(8,15).astype(float)
features15['america_utc']=hour15.between(16,23).astype(float)
features15['state_age']=state10.groupby(state10.ne(state10.shift()).cumsum()).cumcount()+1
for p in [5,15,30,60]:
 features15['vol_change%d'%p]=vol-vol.shift(p)
 features15['trend_change%d'%p]=trend-trend.shift(p)
 features15['pressure%d'%p]=((2*c-h-l)/(h-l).replace(0,np.nan)).rolling(p).mean()
 features15['state_changes%d'%p]=state10.ne(state10.shift()).rolling(p).sum()
features19={}
for p in [5,10,20,40,80,120]:
 up=r.clip(lower=0).rolling(p).sum(); dn=(-r.clip(upper=0)).rolling(p).sum()
 features19['asymmetry%d'%p]=(up-dn)/(up+dn).replace(0,np.nan)
 features19['up_speed%d'%p]=up/(r.gt(0).rolling(p).sum().replace(0,np.nan)*atr)
 features19['down_speed%d'%p]=dn/(r.lt(0).rolling(p).sum().replace(0,np.nan)*atr)
 features19['recovery%d'%p]=(c-c.rolling(p).min())/atr
 features19['retracement%d'%p]=(c.rolling(p).max()-c)/atr
 features19['curvature%d'%p]=(c-c.shift(p)-(c.shift(p)-c.shift(2*p)))/atr
 features19['path_roughness%d'%p]=r.abs().rolling(p).sum()/(h.rolling(p).max()-l.rolling(p).min()).replace(0,np.nan)
 features19['horizon_ratio%d'%p]=c.diff(p)/(c.diff(3*p).abs()+atr)
features20={}
for p in [5,10,20,40,80,120]:
 features20['vol_accel%d'%p]=(vol-vol.shift(p))-(vol.shift(p)-vol.shift(2*p))
 features20['return_autocorr%d'%p]=r.rolling(p).corr(r.shift(1))
 features20['positive_tail%d'%p]=r.clip(lower=0).rolling(p).max()/atr
 features20['negative_tail%d'%p]=(-r.clip(upper=0)).rolling(p).max()/atr
 features20['direction_persistence%d'%p]=(np.sign(r)==np.sign(r.shift(1))).rolling(p).mean()
 features20['close_location%d'%p]=((c-l)/(h-l).replace(0,np.nan)).rolling(p).mean()
 features20['trend_stability%d'%p]=trend.rolling(p).std()
 features20['vol_stability%d'%p]=vol.rolling(p).std()
features21={}
for p in [5,10,20,40,80,120]:
 features21['down_excursion%d'%p]=(c.rolling(p).max()-c)/atr
 features21['up_excursion%d'%p]=(c-c.rolling(p).min())/atr
 features21['lower_wick_mean%d'%p]=(np.minimum(o,c)-l).rolling(p).mean()/atr
 features21['upper_wick_mean%d'%p]=(h-np.maximum(o,c)).rolling(p).mean()/atr
 features21['down_run_fraction%d'%p]=(r.lt(0)&r.shift(1).lt(0)).rolling(p).mean()
 features21['up_run_fraction%d'%p]=(r.gt(0)&r.shift(1).gt(0)).rolling(p).mean()
 features21['relative_range%d'%p]=(h-l).rolling(p).mean()/atr
 features21['recovery_speed%d'%p]=(c-c.rolling(p).min())/(r.abs().rolling(p).sum().replace(0,np.nan))
features25=dict(features15)
for collection in [features19,features20,features21]: features25.update(collection)
# Rebuild only feature context, never execute stages 1–37.
import sqlite3
import hashlib
from itertools import combinations
out=Path('research/results')
out.mkdir(parents=True,exist_ok=True)
dbpath=next(Path('registry').rglob('stage39.sqlite'))
with sqlite3.connect(dbpath) as db:
 rows=db.execute('select version,definition,metrics from evaluations').fetchall()
assert rows
versions={v for v,_,_ in rows}
assert len(versions)==1
version=next(iter(versions))
assert version.split(':')[0]==hashlib.sha256(Path('research/data/eurusd_research_clean.csv').read_bytes()).hexdigest()
cache={d:json.loads(m) for _,d,m in rows}
seen=set()
calls=0
for k in [5,30,60]:
 move=(c.shift(-k)-o.shift(-1)).to_numpy()
 for state in sorted(set(state10)):
  base=(state10==state).to_numpy()&valid11[k].to_numpy()
  train=base&(np.arange(n)+k<cuts[1])
  for direction in [-1,1]:
   target=direction*move>=.00015
   ranked=[]
   for name,series in features25.items():
    v=series.to_numpy(); sample=v[train&np.isfinite(v)]
    if len(sample)<200: continue
    for q in [.1,.2,.8,.9]:
     threshold=float(np.quantile(sample,q)); side=-1 if q<.5 else 1
     mask=np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
     m=train&mask
     if m.sum()<200: continue
     ranked.append((float(target[m].mean()),name,side,threshold,mask))
   ranked.sort(key=lambda z:z[0],reverse=True)
   top=ranked[:12]
   for pair in [(z,) for z in top]+list(combinations(top,2)):
    if len({z[1] for z in pair})!=len(pair): continue
    definition=json.dumps([k,str(state),direction,sorted([list(z[1:4]) for z in pair])],sort_keys=True)
    calls+=1
    assert definition in cache, definition
    seen.add(definition)
assert seen==set(cache)
report=json.loads(next(Path('registry').rglob('stage39.json')).read_text())
assert calls==report['tested']
np.savez_compressed(out/'stage40-context.npz',features=np.column_stack([v.to_numpy(dtype=float) for v in features25.values()]),names=np.array(list(features25)),state=state10.to_numpy(dtype=str),cuts=np.array(cuts),timestamps=t.astype('int64').to_numpy(),open=o.to_numpy(),close=c.to_numpy(),**{'valid'+str(k):v.to_numpy() for k,v in valid11.items()})
result=dict(run=40,registry_calls=calls,unique=len(seen),duplicate_calls=calls-len(seen),candidate_evaluations_recomputed=0,feature_count=len(features25),source_version=version,historical_control_reused=True)
(out/'stage40-context.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
