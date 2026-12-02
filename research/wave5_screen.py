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
features={}
for p in [5,10,14,20,30,60,120]:
 u=r.clip(lower=0).rolling(p).mean(); d=(-r.clip(upper=0)).rolling(p).mean()
 features['rsi'+str(p)]=(100*u/(u+d),[10,20,30,70,80,90],50)
 features['z'+str(p)]=((c-c.rolling(p).mean())/c.rolling(p).std(),[-3,-2,-1.5,1.5,2,3],0)
 features['momentum'+str(p)]=(c.diff(p)/atr,[-8,-5,-3,3,5,8],0)
features['body']=((c-o)/atr,[-3,-2,-1,1,2,3],0)
n=len(x); cuts=[0,n//2,3*n//4,n]
regimes={'all':np.ones(n,dtype=bool),'down':trend<-2,'up':trend>2,'flat':trend.abs()<=2,'lowvol':vol<0.8,'highvol':vol>1.2}
def stats(a):
 w=int((a>0).sum()); loss=int((a<0).sum()); ties=int((a==0).sum()); pnl=np.where(a>0,.92,np.where(a<0,-1.,0.))
 eq=np.r_[0,np.cumsum(pnl)]; streak=best=0
 for v in a:
  if v<0: streak+=1; best=max(best,streak)
  elif v>0: streak=0
 return dict(n=len(a),wins=w,losses=loss,ties=ties,wr=w/max(1,len(a)),expectancy=float(pnl.mean()) if len(a) else 0,drawdown=float((np.maximum.accumulate(eq)-eq).max()),loss_streak=best)
rows=[]
for k in [5,30,60]:
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
 valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
 for name,(v,thresholds,mid) in features.items():
  for th in thresholds:
   m=(v<=th if th<mid else v>=th)
   m=m&~m.shift(1,fill_value=False)
   for regime,gate in regimes.items():
    idx=np.flatnonzero(m&gate&valid)
    parts=[]
    for a,b in zip(cuts[:-1],cuts[1:]):
     chosen=[]; last=-1
     for i in idx[(idx>=a)&(idx+k<b)]:
      if i>=last: chosen.append(i); last=i+k
     parts.append(delta[chosen])
    for direction in [1,-1]:
     train,val=[stats(p*direction) for p in parts[:2]]
     if train['n']>=100 and val['n']>=50 and train['wr']>=.57 and val['wr']>=.57:
      rows.append(dict(feature=name,threshold=th,regime=regime,expiry=k,direction=direction,train=train,validation=val,holdout=parts[2]*direction))
rows.sort(key=lambda r:min(r['train']['wr'],r['validation']['wr']),reverse=True)
selected=[]; seen=set()
for row in rows:
 family=row['feature'].rstrip('0123456789')
 key=(family,row['direction'],row['expiry'])
 if key in seen: continue
 seen.add(key); row['holdout']=stats(row['holdout']); row['passed']=row['holdout']['n']>=50 and row['holdout']['wr']>=.57
 selected.append(row)
 if len(selected)==38: break
Path('research/results').mkdir(exist_ok=True)
Path('research/results/wave5.json').write_text(json.dumps(dict(candles=n,first=str(t.iloc[0]),last=str(t.iloc[-1]),qualified_before_holdout=len(rows),exploratory_only=True,candidates=selected),indent=2))
print(Path('research/results/wave5.json').read_text())
