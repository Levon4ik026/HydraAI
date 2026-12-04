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


# Frozen exploratory candidates; do not optimize on the reused holdout.
specs=[('Z30','z14',-3,'lowvol',30),('B60','body',-3,'lowvol',60),('Z60','z14',-3,'lowvol',60),('B30','body',-3,'down',30),('R60','rsi14',10,'highvol',60),('M5','momentum10',-8,'all',5)]
signals={}; report={}
days=t.dt.floor('D'); trading_days=int(days[t.dt.dayofweek<5].nunique())
for label,name,th,regime,k in specs:
 v,_,mid=features[name]; m=v<=th if th<mid else v>=th
 valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
 idx=np.flatnonzero(m&~m.shift(1,fill_value=False)&regimes[regime]&valid)
 chosen=[]; last=-1
 for i in idx:
  if i>=last: chosen.append(int(i)); last=i+k
 ix=np.array(chosen,dtype=int); signals[label]=(ix,k)
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
 monthly={}
 for month in t.iloc[ix].dt.strftime('%Y-%m').unique():
  ids=ix[t.iloc[ix].dt.strftime('%Y-%m').to_numpy()==month]
  monthly[month]=stats(delta[ids])
 report[label]=dict(overall=stats(delta[ix]),inverse=stats(-delta[ix]),signals_per_day=len(ix)/max(1,trading_days),monthly=monthly,market_context=dict(vol_median=float(vol.iloc[ix].median()),trend_median=float(trend.iloc[ix].median()),hour_counts={str(a):int(b) for a,b in t.iloc[ix].dt.hour.value_counts().items()}))
overlap={}
for a,(ix,k) in signals.items():
 for b,(jx,j) in signals.items():
  if a>=b: continue
  pos=np.searchsorted(jx,ix+k,side='left')-1
  hit=(pos>=0)&(jx[np.maximum(pos,0)]+j>ix) if len(jx) else np.zeros(len(ix),dtype=bool)
  overlap[a+'__'+b]=dict(exact=int(len(np.intersect1d(ix,jx))),a_overlapping_b=int(hit.sum()),a_count=len(ix),b_count=len(jx))
events=sorted((int(i),label,k) for label,(ix,k) in signals.items() for i in ix)
last=-1; accepted=[]; simultaneous=0
for i,label,k in events:
 if i<last: continue
 accepted.append((i,label,k)); last=i+k
audit=dict(exploratory_only=True,independent_new_data=False,trading_days=trading_days,candidates=report,overlap=overlap,portfolio=dict(raw_signals=len(events),accepted=len(accepted),accepted_per_day=len(accepted)/max(1,trading_days),tie_policy='alphabetical label; diagnostic only'))
Path('research/results/wave5_audit.json').write_text(json.dumps(audit,indent=2))
print(json.dumps(audit,indent=2))


# Exploratory context comparison, with fixed bins and chronological reporting.
context={}
for label,(ix,k) in signals.items():
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
 frame=pd.DataFrame({'outcome':delta[ix],'hour':t.iloc[ix].dt.hour.to_numpy(),'vol':vol.iloc[ix].to_numpy(),'trend':trend.iloc[ix].to_numpy(),'range_ratio':((h-l)/atr).iloc[ix].to_numpy(),'momentum':(c.diff(10)/atr).iloc[ix].to_numpy(),'index':ix})
 groups={}
 for col,bins in [('hour',[-1,5,11,17,22,23]),('vol',[-np.inf,.5,.8,1.2,2,np.inf]),('trend',[-np.inf,-8,-4,-2,0,np.inf]),('range_ratio',[-np.inf,1,2,3,5,np.inf]),('momentum',[-np.inf,-8,-4,0,4,np.inf])]:
  groups[col]={}
  for bucket,part in frame.groupby(pd.cut(frame[col],bins),observed=True):
   groups[col][str(bucket)]=[stats(part.loc[(part['index']>=a)&(part['index']+k<b),'outcome'].to_numpy()) for a,b in zip(cuts[:-1],cuts[1:])]
 context[label]=dict(groups=groups,win_medians=frame.loc[frame.outcome>0,['vol','trend','range_ratio','momentum']].median().to_dict(),loss_medians=frame.loc[frame.outcome<0,['vol','trend','range_ratio','momentum']].median().to_dict())
# Search for complementary families using training/validation only for ranking.
# Holdout is reused and cannot establish independent confirmation.
complement=[]
for row in rows:
 name=row['feature']; th=row['threshold']; k=row['expiry']; direction=row['direction']; regime=row['regime']
 v,_,mid=features[name]; m=v<=th if th<mid else v>=th
 valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
 idx=np.flatnonzero(m&~m.shift(1,fill_value=False)&regimes[regime]&valid)
 chosen=[]; last=-1
 for i in idx:
  if i>=last: chosen.append(int(i)); last=i+k
 ix=np.array(chosen,dtype=int); trainix=ix[ix+k<cuts[2]]
 busy=np.zeros(n,dtype=bool)
 for j,label,d in accepted:
  if j+d<cuts[2]: busy[j:j+d]=True
 prefix=np.r_[0,np.cumsum(busy)]
 free=(prefix[trainix+k]-prefix[trainix])==0
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()*direction
 freeix=trainix[free]
 parts=[stats(delta[freeix[(freeix>=a)&(freeix+k<b)]]) for a,b in zip(cuts[:2],cuts[1:3])]
 complement.append(dict(feature=name,threshold=th,expiry=k,direction=direction,regime=regime,free_train_validation=parts,free_fraction=float(free.mean()) if len(free) else 0,free_count=len(freeix)))
complement.sort(key=lambda q:q['free_count'],reverse=True)
out=dict(exploratory_only=True,independent_new_data=False,context=context,complementary_screen=complement,limitations=['existing production candidates not included','fixed historical bins are descriptive only','complementary screening does not establish independent performance'])
Path('research/results/wave5_context.json').write_text(json.dumps(out,indent=2))
print(json.dumps(dict(complementary_screen=complement,context_summary={k:{'win_medians':v['win_medians'],'loss_medians':v['loss_medians']} for k,v in context.items()}),indent=2))
