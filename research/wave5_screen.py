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


# Frozen complementary candidates: reused holdout, exploratory only.
extra_specs=[('M30','momentum10',-5,'lowvol',30),('ZH5','z120',-3,'highvol',5),('ZL30','z30',-3,'lowvol',30)]
all_signals=dict(signals)
extra_report={}
for label,name,th,regime,k in extra_specs:
 v,_,mid=features[name]; m=v<=th if th<mid else v>=th
 valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
 ix=np.flatnonzero(m&~m.shift(1,fill_value=False)&regimes[regime]&valid)
 all_signals[label]=(ix,k)
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
 busy=np.zeros(n,dtype=bool)
 for i,_,d in accepted: busy[i:i+d]=True
 prefix=np.r_[0,np.cumsum(busy)]
 chosen=[]; last=-1
 for i in ix:
  if i>=last and prefix[i+k]==prefix[i]:
   chosen.append(i); last=i+k
 ids=np.array(chosen,dtype=int)
 extra_report[label]=[stats(delta[ids[(ids>=a)&(ids+k<b)]]) for a,b in zip(cuts[:-1],cuts[1:])]
# Compare portfolio using identical priority and raw entry signals for all nine.
def portfolio_run(spec_list):
 events=[]
 for label,name,th,regime,k in spec_list:
  v,_,mid=features[name]; m=v<=th if th<mid else v>=th
  valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
  delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
  events.extend((int(i),label,k,float(delta[i])) for i in np.flatnonzero(m&~m.shift(1,fill_value=False)&regimes[regime]&valid))
 result=[]
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1; outcomes=[]; counts={}
  for i,label,k,d in sorted(events):
   if i<a or i+k>=b or i<last: continue
   last=i+k; outcomes.append(d); counts[label]=counts.get(label,0)+1
  result.append(dict(stats=stats(np.array(outcomes)),per_day=len(outcomes)/max(1,days.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].nunique()),counts=counts))
 return result
# Fixed candle-size thresholds, descriptive comparisons only.
size_report={}
for label,(ix,k) in signals.items():
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
 size_report[label]={str(q):[stats(delta[ix[(ix>=a)&(ix+k<b)&(((h-l)/atr).iloc[ix].to_numpy()>=q)]]) for a,b in zip(cuts[:-1],cuts[1:])] for q in [2,3,4,5]}
next_report=dict(exploratory_only=True,independent_new_data=False,extra_free_periods=extra_report,portfolio_six=portfolio_run(specs),portfolio_nine=portfolio_run(specs+extra_specs),size_filters=size_report,limitations=['reused holdout','alphabetical priority','existing production candidates excluded','size filters applied to previously selected entries, not a fresh execution simulation'])
Path('research/results/wave5_followup.json').write_text(json.dumps(next_report,indent=2))
print(json.dumps(next_report,indent=2))


# Sixth exploratory run: remove failed M30; compare fresh entry simulations.
eight=specs+[s for s in extra_specs if s[0]!='M30']
def simulate_filtered(spec_list, filters):
 events=[]
 for label,name,th,regime,k in spec_list:
  v,_,mid=features[name]; m=v<=th if th<mid else v>=th
  valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
  gate=m&~m.shift(1,fill_value=False)&regimes[regime]&valid
  if label in filters: gate=gate&((h-l)/atr>=filters[label])
  delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
  events.extend((int(i),label,k,float(delta[i])) for i in np.flatnonzero(gate))
 events.sort()
 result=[]
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1; outcomes=[]; counts={}
  for i,label,k,d in events:
   if i<a or i+k>=b or i<last: continue
   last=i+k; outcomes.append(d); counts[label]=counts.get(label,0)+1
  result.append(dict(stats=stats(np.array(outcomes)),per_day=len(outcomes)/max(1,days.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].nunique()),counts=counts))
 return result
sixth=dict(exploratory_only=True,independent_new_data=False,excluded=['M30'],baseline_eight=simulate_filtered(eight,{}),b60_filter4=simulate_filtered(eight,{'B60':4}),individual_filters={s[0]:{str(q):simulate_filtered([s],{s[0]:q}) for q in [2,3,4,5]} for s in eight},limitations=['reused holdout','alphabetical priority','production candidates excluded','no broker execution'])
Path('research/results/wave5_run6.json').write_text(json.dumps(sixth,indent=2))
print(json.dumps(sixth,indent=2))


# Run 7: directional continuation and complementary PUT screening.
# Rank exclusively on training and validation; old holdout remains exploratory.
base_busy=np.zeros(n,dtype=bool)
base_events=[]
for label,name,th,regime,k in eight:
 v,_,mid=features[name]; m=v<=th if th<mid else v>=th
 valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
 base_events.extend((int(i),label,k) for i in np.flatnonzero(m&~m.shift(1,fill_value=False)&regimes[regime]&valid))
last=-1
for i,label,k in sorted(base_events):
 if i>=last:
  base_busy[i:i+k]=True; last=i+k
prefix=np.r_[0,np.cumsum(base_busy)]
new_features={}
for p in [5,10,20,60,120]:
 new_features['breakout'+str(p)]=((c>h.shift(1).rolling(p).max()),(c<l.shift(1).rolling(p).min()))
 new_features['impulse'+str(p)]=((c.diff(p)/atr>=3),(c.diff(p)/atr<=-3))
for p in [5,15,30]:
 fast=c.rolling(p).mean(); slow=c.rolling(120).mean()
 new_features['cross'+str(p)]=((fast>slow)&(fast.shift(1)<=slow.shift(1)),(fast<slow)&(fast.shift(1)>=slow.shift(1)))
ranked=[]
for name,(up,dn) in new_features.items():
 for side,mask in [(1,up),(-1,dn)]:
  for direction in [side,-side]:
   for regime,gate in regimes.items():
    for k in [5,30,60]:
     valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
     idx=np.flatnonzero(mask&~mask.shift(1,fill_value=False)&gate&valid)
     delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()*direction
     parts=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in idx[(idx>=a)&(idx+k<b)]:
       if i>=last and prefix[i+k]==prefix[i]:
        chosen.append(i); last=i+k
      parts.append(np.array(chosen,dtype=int))
     tr,va=[stats(delta[ix]) for ix in parts[:2]]
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      ranked.append(dict(feature=name,trigger_side=side,direction=direction,regime=regime,expiry=k,train=tr,validation=va,holdout=stats(delta[parts[2]]),free_count=tr['n']+va['n']))
ranked.sort(key=lambda q:(min(q['train']['wr'],q['validation']['wr']),q['free_count']),reverse=True)
run7=dict(exploratory_only=True,independent_new_data=False,qualified=len(ranked),put_count=sum(q['direction']==-1 for q in ranked),candidates=ranked[:30],limitations=['reused holdout','free intervals defined by fixed baseline eight; conservative exclusion of future baseline overlaps, not live executable gating','production five excluded','no broker execution'])
Path('research/results/wave5_run7.json').write_text(json.dumps(run7,indent=2))
print(json.dumps(run7,indent=2))


# Run 8: chronological portfolio, no future baseline occupancy gate.
added=[q for q in ranked[:30] if q['holdout']['n']>=50 and q['holdout']['wr']>=.57]
events8={}
for label,name,th,regime,k in eight:
 v,_,mid=features[name]; m=v<=th if th<mid else v>=th
 events8[label]=(m&~m.shift(1,fill_value=False)&regimes[regime],k,1)
for j,q in enumerate(added):
 m=new_features[q['feature']][0 if q['trigger_side']==1 else 1]
 events8['N%02d'%j]=(m&~m.shift(1,fill_value=False)&regimes[q['regime']],q['expiry'],q['direction'])
raw={}
for label,(m,k,d) in events8.items():
 valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
 ix=np.flatnonzero(m&valid)
 delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()*d
 raw[label]=[(int(i),label,k,float(delta[i])) for i in ix]
def sim8(labels,reverse=False):
 priority={label:j for j,label in enumerate(sorted(labels,reverse=reverse))}
 ev=sorted([e for label in labels for e in raw[label]],key=lambda e:(e[0],priority[e[1]]))
 result=[]
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1; outcomes=[]; counts={}
  for i,label,k,d in ev:
   if i<a or i+k>=b or i<last: continue
   last=i+k; outcomes.append(d); counts[label]=counts.get(label,0)+1
  result.append(dict(stats=stats(np.array(outcomes)),per_day=len(outcomes)/max(1,days.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].nunique()),counts=counts))
 return result
labels=list(raw); base_labels=[s[0] for s in eight]
sets={label:set(e[0] for e in raw[label] if e[0]<cuts[2]) for label in labels}
pairs=[]
for j,a in enumerate(labels):
 for b in labels[j+1:]:
  overlap=len(sets[a]&sets[b]); ratio=overlap/max(1,min(len(sets[a]),len(sets[b])))
  if ratio>=.5: pairs.append(dict(a=a,b=b,overlap=overlap,ratio=ratio))
# Remove near-duplicate entries using development data only, retain baseline priority.
kept=[]
for label in labels:
 if not any(len(sets[label]&sets[b])/max(1,min(len(sets[label]),len(sets[b])))>=.9 for b in kept): kept.append(label)
run8=dict(exploratory_only=True,run=8,added=added,baseline=sim8(base_labels),all=sim8(labels),reverse_priority=sim8(labels,True),deduplicated=sim8(kept),kept=kept,overlaps=pairs,limitations=['reused holdout for prior selection','future gap eligibility assumed','production five excluded','no broker execution','duplicate threshold 90 percent chosen for exploration'])
Path('research/results/wave5_run8.json').write_text(json.dumps(run8,indent=2))
print(json.dumps(run8,indent=2))


# Run 9: marginal portfolio quality, development-only selection.
def metrics9(parts):
 n9=sum(p['stats']['n'] for p in parts)
 return dict(n=n9,wr=sum(p['stats']['wins'] for p in parts)/max(1,n9),expectancy=sum(p['stats']['expectancy']*p['stats']['n'] for p in parts)/max(1,n9),drawdown=max(p['stats']['drawdown'] for p in parts),loss_streak=max(p['stats']['loss_streak'] for p in parts))
def compare9(before,after):
 reasons=[]
 for i in [0,1]:
  a,b=before[i]['stats'],after[i]['stats']
  for key in ['wr','expectancy']:
   if b[key]+1e-12<a[key]: reasons.append('split%d_%s_decreased'%(i,key))
  for key in ['drawdown','loss_streak']:
   if b[key]>a[key]+1e-9: reasons.append('split%d_%s_increased'%(i,key))
 return reasons
base9=sim8(base_labels)
audit9=[]
for label in labels:
 isbase=label in base_labels
 trial=[l for l in base_labels if l!=label] if isbase else base_labels+[label]
 result=sim8(trial)
 reasons=compare9(result,base9) if isbase else compare9(base9,result)
 audit9.append(dict(label=label,baseline_member=isbase,individual=sim8([label]),trial=result,reasons=reasons))
# Greedy additions, require no deterioration on either development split.
active9=list(base_labels)
archive9=[]
for label in [l for l in labels if l not in base_labels]:
 before=sim8(active9); after=sim8(active9+[label])
 reasons=compare9(before,after)
 if sum(p['stats']['n'] for p in after[:2])<=sum(p['stats']['n'] for p in before[:2]): reasons.append('no_frequency_gain')
 if reasons: archive9.append(dict(label=label,reasons=reasons,individual=sim8([label]),trial=after))
 else: active9.append(label)
# Remove baseline members only when removal improves or preserves quality on both development splits.
for label in list(base_labels):
 before=sim8(active9); trial=[l for l in active9 if l!=label]; after=sim8(trial)
 if not compare9(before,after) and (sum(p['stats']['n'] for p in after[:2])>=sum(p['stats']['n'] for p in before[:2]) or metrics9(after[:2])['wr']>metrics9(before[:2])['wr']):
  archive9.append(dict(label=label,reasons=['removal_preserves_or_improves_development_quality'],individual=sim8([label]),trial=after)); active9=trial
definitions9={s[0]:dict(feature=s[1],threshold=s[2],regime=s[3],expiry=s[4],direction=1) for s in eight}
definitions9.update({'N%02d'%j:q for j,q in enumerate(added)})
for item in archive9: item['definition']=definitions9[item['label']]
report9=dict(run=9,exploratory_only=True,baseline=base9,audit=audit9,active=active9,final=sim8(active9),archive=archive9,definitions=definitions9,limitations=['strict no deterioration on both development splits including drawdown and streak','alphabetical priority and greedy order','reused historical holdout','production five excluded','no broker execution'])
Path('research/results/wave5_run9.json').write_text(json.dumps(report9,indent=2))
Path('research/results/wave5_archive9.json').write_text(json.dumps(archive9,indent=2))
print(json.dumps(report9,indent=2))


# Run 10: coverage-directed discovery, causal state gates, development-only ranking.
state10=pd.Series(np.select([trend<-2,trend>2],['down','up'],default='flat'))+'_'+pd.Series(np.select([vol<.8,vol>1.2],['low','high'],default='normal'))
busy10=np.zeros(n,dtype=bool); last10=-1
for i,label,k,d in sorted(e for label in active9 for e in raw[label]):
 if i>=last10:
  busy10[i:i+k]=True; last10=i+k
coverage10={}
for state in sorted(state10.unique()):
 mask=(state10==state).to_numpy() & (np.arange(n)<cuts[2]) & (t.dt.dayofweek<5).to_numpy() & trend.notna().to_numpy() & vol.notna().to_numpy()
 coverage10[state]=dict(minutes=int(mask.sum()),occupied=float(busy10[mask].mean()) if mask.any() else 1)
eligible10=[s for s,q in coverage10.items() if q['minutes']>=1000 and q['occupied']<=.15]
patterns10={}
for p in [10,20,60,120]:
 hi=h.shift(1).rolling(p).max(); lo=l.shift(1).rolling(p).min()
 width=(hi-lo)/atr
 patterns10['false_up_'+str(p)]=(h>hi)&(c<hi)&(c<o)
 patterns10['false_down_'+str(p)]=(l<lo)&(c>lo)&(c>o)
 patterns10['squeeze_up_'+str(p)]=(width<4)&(c>hi)
 patterns10['squeeze_down_'+str(p)]=(width<4)&(c<lo)
 patterns10['pullback_up_'+str(p)]=(trend>2)&(c>c.rolling(p).mean())&(c.shift(1)<=c.rolling(p).mean().shift(1))
 patterns10['pullback_down_'+str(p)]=(trend<-2)&(c<c.rolling(p).mean())&(c.shift(1)>=c.rolling(p).mean().shift(1))
 patterns10['upper_reject_'+str(p)]=((h-c)/atr>1)&(h>=hi)
 patterns10['lower_reject_'+str(p)]=((c-l)/atr>1)&(l<=lo)
rank10=[]
for name,m in patterns10.items():
 edge=m&~m.shift(1,fill_value=False)
 for state in eligible10:
  for k in [5,30,60]:
   valid=((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)
   ix=np.flatnonzero(edge&(state10==state)&valid)
   delta=np.sign(c.shift(-k)-o.shift(-1)).to_numpy()
   parts=[]
   for a,b in zip(cuts[:-1],cuts[1:]):
    chosen=[]; last=-1
    for i in ix[(ix>=a)&(ix+k<b)]:
     if i>=last: chosen.append(i); last=i+k
    parts.append(delta[np.array(chosen,dtype=int)])
   for direction in [1,-1]:
    tr,va=[stats(p*direction) for p in parts[:2]]
    if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
     rank10.append(dict(pattern=name,state=state,expiry=k,direction=direction,train=tr,validation=va,holdout=stats(parts[2]*direction),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank10.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report10=dict(run=10,coverage=coverage10,eligible_states=eligible10,qualified=len(rank10),candidates=rank10,limitations=['coverage cutoff 15 percent exploratory','state selection and ranking development only','historical holdout reused','production five excluded','no broker execution'])
Path('research/results/wave5_run10.json').write_text(json.dumps(report10,indent=2))
print(json.dumps(report10,indent=2))


# Run 11: complementary rising/flat regimes, multi-horizon candle structures.
patterns11={}
for p in [5,10,20,30,60,120]:
 mean=c.rolling(p).mean(); sd=c.rolling(p).std().replace(0,np.nan)
 z=(c-mean)/sd
 u=r.clip(lower=0).rolling(p).mean(); d=(-r.clip(upper=0)).rolling(p).mean()
 rs=100*u/(u+d)
 for q in [1.5,2,2.5,3]:
  patterns11['upper_z_reentry_%d_%s'%(p,q)]=(z.shift(1)>=q)&(z<q)
 for q in [70,80,90]:
  patterns11['rsi_upper_exit_%d_%d'%(p,q)]=(rs.shift(1)>=q)&(rs<q)
 hi=h.shift(1).rolling(p).max(); lo=l.shift(1).rolling(p).min()
 for q in [0.5,1,2]:
  patterns11['upper_exhaust_%d_%s'%(p,q)]=(h>=hi)&((h-c)/atr>=q)&(c<o)
  patterns11['bull_resume_%d_%s'%(p,q)]=(c>mean)&(l<=mean)&((c-o)/atr>=q)
  patterns11['bear_engulf_%d_%s'%(p,q)]=(c<o)&(c.shift(1)>o.shift(1))&(o>=c.shift(1))&(c<=o.shift(1))&((o-c)/atr>=q)&(c>mean)
 patterns11['momentum_div_%d'%p]=(h>hi)&(r.rolling(5).mean()<r.rolling(p).mean())&(c<o)
for p in [15,30,60]:
 slow=c.rolling(p*4).mean(); fast=c.rolling(p).mean()
 patterns11['multi_horizon_bull_%d'%p]=(fast>slow)&(slow>slow.shift(p))&(c>fast)&(c.shift(1)<=fast.shift(1))
 patterns11['multi_horizon_bear_%d'%p]=(fast>slow)&(c<fast)&(c.shift(1)>=fast.shift(1))
# Precompute validity and outcomes, select on development only.
valid11={k:((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5) for k in [5,30,60]}
delta11={k:np.sign(c.shift(-k)-o.shift(-1)).to_numpy() for k in valid11}
rank11=[]; tested11=0
for name,m in patterns11.items():
 edge=m&~m.shift(1,fill_value=False)
 for state in eligible10:
  for k in [5,30,60]:
   ix=np.flatnonzero(edge&(state10==state)&valid11[k])
   parts=[]
   for a,b in zip(cuts[:-1],cuts[1:]):
    chosen=[]; last=-1
    for i in ix[(ix>=a)&(ix+k<b)]:
     if i>=last: chosen.append(i); last=i+k
    parts.append(delta11[k][np.array(chosen,dtype=int)])
   for direction in [1,-1]:
    tested11+=1
    tr,va=[stats(p*direction) for p in parts[:2]]
    if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
     rank11.append(dict(pattern=name,state=state,expiry=k,direction=direction,train=tr,validation=va,holdout=stats(parts[2]*direction),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank11.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report11=dict(run=11,tested=tested11,qualified=len(rank11),candidates=rank11,limitations=['reused holdout','rolling M1 horizons not actual resampled timeframes','multiple testing exploratory','production five excluded','no broker execution'])
Path('research/results/wave5_run11.json').write_text(json.dumps(report11,indent=2))
print(json.dumps(report11,indent=2))


# Run 12: closed higher timeframe candles and multi-candle structures.
archive12=archive9+[dict(definition=q,reasons=['holdout_wr_below_57_percent']) for q in rank11 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive12.json').write_text(json.dumps(archive12,indent=2))
patterns12={}
# Input timestamps denote M1 bar opens, signals evaluated at bar close.
bar_end=pd.DatetimeIndex(t+pd.Timedelta(minutes=1))
for p in [5,15,30]:
 frame=pd.DataFrame(dict(open=o.to_numpy(),high=h.to_numpy(),low=l.to_numpy(),close=c.to_numpy()),index=bar_end)
 agg=frame.resample('%dmin'%p,closed='right',label='right').agg({'open':'first','high':'max','low':'min','close':'last'})
 count=frame.close.resample('%dmin'%p,closed='right',label='right').count()
 agg=agg.where(count.eq(p),axis=0)
 cc=agg.close; oo=agg.open; hh=agg.high; ll=agg.low
 rr=(hh-ll).rolling(20,min_periods=20).mean().replace(0,np.nan)
 for q in [1,1.5,2]:
  for side in [1,-1]:
   impulse=(cc-oo)*side>=q*rr
   rejection=((hh-cc) if side==1 else (cc-ll))>=q*rr
   for kind,mask in [('impulse',impulse),('reject',rejection)]:
    aligned=mask.reindex(bar_end,fill_value=False).to_numpy()
    patterns12['htf_%d_%s_%s_%s'%(p,kind,q,side)]=pd.Series(aligned,index=x.index)
 for q in [3,5]:
  for side in [1,-1]:
   mask=((cc-oo)*side>0).rolling(q).sum().eq(q)
   patterns12['htf_%d_streak_%d_%s'%(p,q,side)]=pd.Series(mask.reindex(bar_end,fill_value=False).to_numpy(),index=x.index)
for p in [3,5,10,20]:
 for side in [1,-1]:
  move=c.diff(p)*side/atr
  for q in [2,3,5]:
   patterns12['accel_%d_%d_%s'%(p,q,side)]=(move>=q)&(move>move.shift(p)) 
   patterns12['decel_%d_%d_%s'%(p,q,side)]=(move.shift(1)>=q)&(move<move.shift(1))&((c-o)*side<0)
  patterns12['sequence_%d_%s'%(p,side)]=((c-o)*side>0).rolling(p).sum().eq(p)
rank12=[]; tested12=0
for name,m in patterns12.items():
 edge=m&~m.shift(1,fill_value=False)
 for state in eligible10:
  for k in [5,30,60]:
   ix=np.flatnonzero(edge&(state10==state)&valid11[k])
   parts=[]
   for a,b in zip(cuts[:-1],cuts[1:]):
    chosen=[]; last=-1
    for i in ix[(ix>=a)&(ix+k<b)]:
     if i>=last: chosen.append(i); last=i+k
    parts.append(delta11[k][np.array(chosen,dtype=int)])
   for direction in [1,-1]:
    tested12+=1
    tr,va=[stats(p*direction) for p in parts[:2]]
    if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
     rank12.append(dict(pattern=name,state=state,expiry=k,direction=direction,train=tr,validation=va,holdout=stats(parts[2]*direction),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank12.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report12=dict(run=12,tested=tested12,qualified=len(rank12),candidates=rank12,archive_count=len(archive12),limitations=['M1 timestamps assumed bar opens; verify source convention before deployment','closed complete higher timeframe bars only','reused holdout','multiple testing exploratory','production five excluded','no broker execution'])
Path('research/results/wave5_run12.json').write_text(json.dumps(report12,indent=2))
print(json.dumps(report12,indent=2))


# Run 13: outcome-guided discovery using training-only feature quantiles.
archive13=archive12+[dict(definition=q,reasons=['holdout_wr_below_57_percent']) for q in rank12 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive13.json').write_text(json.dumps(archive13,indent=2))
features13={'trend':trend,'vol':vol,'body':(c-o)/atr,'upper_wick':(h-pd.concat([o,c],axis=1).max(axis=1))/atr,'lower_wick':(pd.concat([o,c],axis=1).min(axis=1)-l)/atr}
for p in [5,15,30,60,120]:
 features13['move%d'%p]=c.diff(p)/atr
 features13['efficiency%d'%p]=c.diff(p)/r.abs().rolling(p).sum().replace(0,np.nan)
 features13['range%d'%p]=(h.rolling(p).max()-l.rolling(p).min())/atr
 features13['accel%d'%p]=(c.diff(p)-c.diff(p).shift(p))/atr
 features13['location%d'%p]=(c-l.rolling(p).min())/(h.rolling(p).max()-l.rolling(p).min()).replace(0,np.nan)
rank13=[]; tested13=0
for state in eligible10:
 state_mask=(state10==state).to_numpy()
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&state_mask
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   # Future outcomes only identify training examples, never gate entries.
   strong=train_mask&(future*direction>=2)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features13.items():
    arr=v.to_numpy(); good=arr[strong&np.isfinite(arr)]; ref=arr[train_mask&np.isfinite(arr)]
    if len(good)<100 or len(ref)<100: continue
    for quant in [.1,.2,.3,.7,.8,.9]:
     threshold=float(np.quantile(ref,quant))
     side=-1 if quant<.5 else 1
     mask=(arr<=threshold) if side==-1 else (arr>=threshold)
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0: proposals.append((enrichment,name,threshold,side,mask))
   proposals.sort(key=lambda q:q[0],reverse=True)
   top=proposals[:12]
   rules=[([q],q[4]) for q in top]
   for j,q in enumerate(top):
    for z in top[j+1:]:
     if q[1]!=z[1]: rules.append(([q,z],q[4]&z[4]))
   for rule,mask in rules:
    tested13+=1
    edge=mask&~np.r_[False,mask[:-1]]
    ix=np.flatnonzero(edge&valid)
    parts=[]
    for a,b in zip(cuts[:-1],cuts[1:]):
     chosen=[]; last=-1
     for i in ix[(ix>=a)&(ix+k<b)]:
      if i>=last: chosen.append(i); last=i+k
     parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
    tr,va=map(stats,parts[:2])
    if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
     rank13.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=q[1],threshold=q[2],side=q[3],enrichment=q[0]) for q in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank13.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report13=dict(run=13,tested=tested13,qualified=len(rank13),candidates=rank13,archive_count=len(archive13),limitations=['strong move threshold 2 ATR and top 12 features exploratory','training-only feature quantiles and outcome enrichment','reused holdout','production five excluded','no broker execution'])
Path('research/results/wave5_run13.json').write_text(json.dumps(report13,indent=2))
print(json.dumps(report13,indent=2))


# Run 14: outcome-guided discovery with additional causal features and quantiles.
archive14=archive13+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank13 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive14.json').write_text(json.dumps(archive14,indent=2))
features14=dict(features13)
for p in [5,10,20,40,80,160]:
 mean=c.rolling(p).mean()
 features14['slope%d'%p]=mean.diff(p)/atr
 features14['distance%d'%p]=(c-mean)/atr
 features14['up_fraction%d'%p]=(r>0).rolling(p).mean()
 features14['range_ratio%d'%p]=(h-l).rolling(p).mean()/atr
 features14['body_balance%d'%p]=(c-o).rolling(p).sum()/(c-o).abs().rolling(p).sum().replace(0,np.nan)
 features14['return_skew%d'%p]=r.rolling(p).skew()
rank14=[]; tested14=0
for state in eligible10:
 state_mask=(state10==state).to_numpy()
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&state_mask
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=1.5)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features14.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    for quant in [.05,.15,.25,.35,.65,.75,.85,.95]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0: proposals.append((enrichment,name,threshold,side))
   proposals.sort(reverse=True)
   top=[]; seen14=set()
   for q in proposals:
    if q[1] in seen14: continue
    seen14.add(q[1]); top.append(q)
    if len(top)==18: break
   masks=[features14[q[1]].to_numpy()<=q[2] if q[3]==-1 else features14[q[1]].to_numpy()>=q[2] for q in top]
   rules=[(j,) for j in range(len(top))]+[(j,z) for j in range(len(top)) for z in range(j+1,len(top))]
   for rule in rules:
    tested14+=1
    mask=masks[rule[0]].copy()
    for j in rule[1:]: mask &= masks[j]
    edge=mask&~np.r_[False,mask[:-1]]
    ix=np.flatnonzero(edge&valid)
    parts=[]
    for a,b in zip(cuts[:-1],cuts[1:]):
     chosen=[]; last=-1
     for i in ix[(ix>=a)&(ix+k<b)]:
      if i>=last: chosen.append(i); last=i+k
     parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
    tr,va=map(stats,parts[:2])
    if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
     rank14.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3],enrichment=top[j][0]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank14.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report14=dict(run=14,tested=tested14,feature_count=len(features14),qualified=len(rank14),candidates=rank14,archive_count=len(archive14),limitations=['1.5 ATR outcome label and 18 distinct features exploratory','training-only quantiles','reused holdout','occupancy measured against seven only, not nine','production five excluded','no broker execution'])
Path('research/results/wave5_run14.json').write_text(json.dumps(report14,indent=2))
print(json.dumps(report14,indent=2))


# Run 15: session and regime-transition discovery.
archive15=archive14+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank14 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive15.json').write_text(json.dumps(archive15,indent=2))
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
rank15=[]; tested15=0
for state in eligible10:
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&(state10==state).to_numpy()
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=2)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features15.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    best=None
    for quant in [.1,.25,.75,.9]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     if mask[train_mask].mean()>.95: continue
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
    if best is not None: proposals.append(best)
   proposals.sort(reverse=True)
   top=proposals[:10]
   masks=[features15[q[1]].to_numpy()<=q[2] if q[3]==-1 else features15[q[1]].to_numpy()>=q[2] for q in top]
   from itertools import combinations
   for size in [2,3]:
    for rule in combinations(range(len(top)),size):
     tested15+=1
     mask=masks[rule[0]].copy()
     for j in rule[1:]: mask &= masks[j]
     edge=mask&~np.r_[False,mask[:-1]]
     ix=np.flatnonzero(edge&valid)
     parts=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in ix[(ix>=a)&(ix+k<b)]:
       if i>=last: chosen.append(i); last=i+k
      parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
     tr,va=map(stats,parts[:2])
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      rank15.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank15.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report15=dict(run=15,tested=tested15,feature_count=len(features15),qualified=len(rank15),candidates=rank15,archive_count=len(archive15),limitations=['fixed UTC blocks approximate sessions without DST','top ten and 2 ATR exploratory','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run15.json').write_text(json.dumps(report15,indent=2))
print(json.dumps(report15,indent=2))


# Run 16: session-conditioned discovery, training-only ranking.
archive16=archive15+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank15 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive16.json').write_text(json.dumps(archive16,indent=2))
rank16=[]; tested16=0
for state in eligible10:
 for start,end in [(0,8),(8,16),(16,24)]:
  for k in [5,30,60]:
   valid=valid11[k].to_numpy()&(state10==state).to_numpy()&((hour15>=start)&(hour15<end)).to_numpy()
   train_mask=valid&(np.arange(n)+k<cuts[1])
   future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
   for direction in [1,-1]:
    strong=train_mask&(future*direction>=2)
    if strong.sum()<100: continue
    proposals=[]
    for name,v in features15.items():
     if name.endswith('_utc'): continue
     arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
     if len(ref)<100: continue
     best=None
     for quant in [.15,.3,.7,.85]:
      threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
      mask=arr<=threshold if side==-1 else arr>=threshold
      enrichment=float(mask[strong].mean()-mask[train_mask].mean())
      if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
     if best is not None: proposals.append(best)
    proposals.sort(reverse=True)
    top=proposals[:10]
    masks=[features15[q[1]].to_numpy()<=q[2] if q[3]==-1 else features15[q[1]].to_numpy()>=q[2] for q in top]
    for size in [1,2]:
     for rule in combinations(range(len(top)),size):
      tested16+=1
      mask=masks[rule[0]].copy()
      for j in rule[1:]: mask &= masks[j]
      edge=mask&~np.r_[False,mask[:-1]]
      ix=np.flatnonzero(edge&valid)
      parts=[]
      for a,b in zip(cuts[:-1],cuts[1:]):
       chosen=[]; last=-1
       for i in ix[(ix>=a)&(ix+k<b)]:
        if i>=last: chosen.append(i); last=i+k
       parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
      tr,va=map(stats,parts[:2])
      if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
       rank16.append(dict(state=state,utc_hours=[start,end],expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank16.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report16=dict(run=16,tested=tested16,qualified=len(rank16),candidates=rank16,archive_count=len(archive16),limitations=['fixed UTC blocks','training-only feature ranking','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run16.json').write_text(json.dumps(report16,indent=2))
print(json.dumps(report16,indent=2))


# Run 17: short-horizon microstructure proxies.
archive17=archive16+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank16 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive17.json').write_text(json.dumps(archive17,indent=2))
features17={}
for p in [2,3,5,8,13,21]:
 features17['move%d'%p]=c.diff(p)/atr
 features17['accel%d'%p]=(c.diff(p)-c.diff(p).shift(p))/atr
 features17['pressure%d'%p]=((2*c-h-l)/(h-l).replace(0,np.nan)).rolling(p).mean()
 features17['range%d'%p]=(h-l).rolling(p).mean()/atr
 features17['efficiency%d'%p]=c.diff(p)/r.abs().rolling(p).sum().replace(0,np.nan)
 features17['upper_reject%d'%p]=(h.rolling(p).max()-c)/atr
 features17['lower_reject%d'%p]=(c-l.rolling(p).min())/atr
 features17['body_balance%d'%p]=(c-o).rolling(p).sum()/(c-o).abs().rolling(p).sum().replace(0,np.nan)
features17.update({name:features15[name] for name in ['trend','vol','state_age','vol_change5','trend_change5','state_changes5']})
rank17=[]; tested17=0
k=5
for state in eligible10:
 for start,end in [(0,24),(0,8),(8,16),(16,24)]:
  valid=valid11[k].to_numpy()&(state10==state).to_numpy()&((hour15>=start)&(hour15<end)).to_numpy()
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=1)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features17.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    best=None
    for quant in [.05,.15,.25,.75,.85,.95]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     if mask[train_mask].mean()>.95: continue
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
    if best is not None: proposals.append(best)
   proposals.sort(reverse=True)
   top=proposals[:14]
   masks=[features17[q[1]].to_numpy()<=q[2] if q[3]==-1 else features17[q[1]].to_numpy()>=q[2] for q in top]
   for size in [1,2]:
    for rule in combinations(range(len(top)),size):
     tested17+=1
     mask=masks[rule[0]].copy()
     for j in rule[1:]: mask &= masks[j]
     edge=mask&~np.r_[False,mask[:-1]]
     ix=np.flatnonzero(edge&valid)
     parts=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in ix[(ix>=a)&(ix+k<b)]:
       if i>=last: chosen.append(i); last=i+k
      parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
     tr,va=map(stats,parts[:2])
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      rank17.append(dict(state=state,utc_hours=[start,end],expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank17.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report17=dict(run=17,tested=tested17,feature_count=len(features17),qualified=len(rank17),candidates=rank17,archive_count=len(archive17),limitations=['OHLC proxies not order book','fixed UTC blocks','training-only feature ranking','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run17.json').write_text(json.dumps(report17,indent=2))
print(json.dumps(report17,indent=2))


# Run 18: consolidation, local levels and multi-horizon disagreement.
archive18=archive17+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank17 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive18.json').write_text(json.dumps(archive18,indent=2))
features18={}
for p in [5,10,20,40,80,120]:
 hi=h.shift(1).rolling(p).max(); lo=l.shift(1).rolling(p).min()
 width=(hi-lo).replace(0,np.nan)
 features18['level_position%d'%p]=(c-lo)/width
 features18['compression%d'%p]=width/(h.shift(1).rolling(p*3).max()-l.shift(1).rolling(p*3).min()).replace(0,np.nan)
 features18['range_shock%d'%p]=(h-l)/((h-l).shift(1).rolling(p).mean().replace(0,np.nan))
 features18['alternation%d'%p]=(np.sign(r)!=np.sign(r.shift(1))).rolling(p).mean()
 features18['return_to_high%d'%p]=(h-hi)/atr
 features18['return_to_low%d'%p]=(l-lo)/atr
 features18['trend_disagreement%d'%p]=c.diff(p)/atr-c.diff(p*3)/(3*atr)
 features18['body_reversal%d'%p]=((c-o)* (c-o).shift(1)<0).rolling(p).mean()
 features18['range_change%d'%p]=(h-l).rolling(p).mean()/((h-l).rolling(p).mean().shift(p).replace(0,np.nan))
rank18=[]; tested18=0
for state in eligible10:
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&(state10==state).to_numpy()
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=1.5)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features18.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    best=None
    for quant in [.1,.2,.3,.7,.8,.9]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     if mask[train_mask].mean()>.95: continue
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
    if best is not None: proposals.append(best)
   proposals.sort(reverse=True)
   top=proposals[:18]
   masks=[features18[q[1]].to_numpy()<=q[2] if q[3]==-1 else features18[q[1]].to_numpy()>=q[2] for q in top]
   for size in [1,2]:
    for rule in combinations(range(len(top)),size):
     tested18+=1
     mask=masks[rule[0]].copy()
     for j in rule[1:]: mask &= masks[j]
     edge=mask&~np.r_[False,mask[:-1]]
     ix=np.flatnonzero(edge&valid)
     parts=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in ix[(ix>=a)&(ix+k<b)]:
       if i>=last: chosen.append(i); last=i+k
      parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
     tr,va=map(stats,parts[:2])
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      rank18.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank18.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report18=dict(run=18,tested=tested18,feature_count=len(features18),qualified=len(rank18),candidates=rank18,archive_count=len(archive18),limitations=['OHLC proxies','training-only feature ranking','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run18.json').write_text(json.dumps(report18,indent=2))
print(json.dumps(report18,indent=2))


# Run 19: path geometry and monthly robustness.
archive19=archive18+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank18 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive19.json').write_text(json.dumps(archive19,indent=2))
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
month19=t.dt.strftime('%Y-%m').to_numpy()
rank19=[]; tested19=0
for state in eligible10:
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&(state10==state).to_numpy()
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=1.5)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features19.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    best=None
    for quant in [.1,.2,.3,.7,.8,.9]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     if mask[train_mask].mean()>.95: continue
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
    if best is not None: proposals.append(best)
   proposals.sort(reverse=True)
   top=proposals[:18]
   masks=[features19[q[1]].to_numpy()<=q[2] if q[3]==-1 else features19[q[1]].to_numpy()>=q[2] for q in top]
   for size in [1,2]:
    for rule in combinations(range(len(top)),size):
     tested19+=1
     mask=masks[rule[0]].copy()
     for j in rule[1:]: mask &= masks[j]
     edge=mask&~np.r_[False,mask[:-1]]
     ix=np.flatnonzero(edge&valid)
     parts=[]; indices=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in ix[(ix>=a)&(ix+k<b)]:
       if i>=last: chosen.append(i); last=i+k
      chosen=np.array(chosen,dtype=int)
      indices.append(chosen)
      parts.append(delta11[k][chosen]*direction)
     tr,va=map(stats,parts[:2])
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      monthly=[]
      for split in range(3):
       for month in np.unique(month19[indices[split]]):
        st=stats(parts[split][month19[indices[split]]==month])
        monthly.append(dict(split=split,month=month,**st))
      rank19.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),monthly=monthly,baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank19.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report19=dict(run=19,tested=tested19,feature_count=len(features19),qualified=len(rank19),candidates=rank19,archive_count=len(archive19),limitations=['monthly statistics descriptive','M1 multi-horizon proxies not separate timeframe candles','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run19.json').write_text(json.dumps(report19,indent=2))
print(json.dumps(dict(report19,candidates=[{k:v for k,v in q.items() if k!='monthly'} for q in rank19]),indent=2))


# Run 20: causal volatility transitions and directional persistence.
archive20=archive19+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank19 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive20.json').write_text(json.dumps(archive20,indent=2))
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
rank20=[]; tested20=0
for state in eligible10:
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&(state10==state).to_numpy()
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=1.5)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features20.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    best=None
    for quant in [.1,.2,.3,.7,.8,.9]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     if mask[train_mask].mean()>.95: continue
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
    if best is not None: proposals.append(best)
   proposals.sort(reverse=True)
   top=proposals[:18]
   masks=[features20[q[1]].to_numpy()<=q[2] if q[3]==-1 else features20[q[1]].to_numpy()>=q[2] for q in top]
   for size in [1,2]:
    for rule in combinations(range(len(top)),size):
     tested20+=1
     mask=masks[rule[0]].copy()
     for j in rule[1:]: mask &= masks[j]
     edge=mask&~np.r_[False,mask[:-1]]
     ix=np.flatnonzero(edge&valid)
     parts=[]; indices=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in ix[(ix>=a)&(ix+k<b)]:
       if i>=last: chosen.append(i); last=i+k
      chosen=np.array(chosen,dtype=int)
      indices.append(chosen)
      parts.append(delta11[k][chosen]*direction)
     tr,va=map(stats,parts[:2])
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      monthly=[]
      for split in range(3):
       for month in np.unique(month19[indices[split]]):
        st=stats(parts[split][month19[indices[split]]==month])
        monthly.append(dict(split=split,month=month,**st))
      rank20.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),monthly=monthly,baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank20.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report20=dict(run=20,tested=tested20,feature_count=len(features20),qualified=len(rank20),candidates=rank20,archive_count=len(archive20),limitations=['monthly statistics descriptive','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run20.json').write_text(json.dumps(report20,indent=2))
print(json.dumps(dict(report20,candidates=[{k:v for k,v in q.items() if k!='monthly'} for q in rank20]),indent=2))


# Run 21: underrepresented regimes, directional excursion and recovery.
archive21=archive20+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank20 if q['holdout']['n']<50 or q['holdout']['wr']<.57]
Path('research/results/wave5_archive21.json').write_text(json.dumps(archive21,indent=2))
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
rank21=[]; tested21=0
for state in sorted(eligible10,key=lambda s:s!='down_normal'):
 for k in [5,30,60]:
  valid=valid11[k].to_numpy()&(state10==state).to_numpy()
  train_mask=valid&(np.arange(n)+k<cuts[1])
  future=((c.shift(-k)-o.shift(-1))/atr).to_numpy()
  for direction in [1,-1]:
   strong=train_mask&(future*direction>=1.5)
   if strong.sum()<100: continue
   proposals=[]
   for name,v in features21.items():
    arr=v.to_numpy(); ref=arr[train_mask&np.isfinite(arr)]
    if len(ref)<100: continue
    best=None
    for quant in [.1,.2,.3,.7,.8,.9]:
     threshold=float(np.quantile(ref,quant)); side=-1 if quant<.5 else 1
     mask=arr<=threshold if side==-1 else arr>=threshold
     if mask[train_mask].mean()>.95: continue
     enrichment=float(mask[strong].mean()-mask[train_mask].mean())
     if enrichment>0 and (best is None or enrichment>best[0]): best=(enrichment,name,threshold,side)
    if best is not None: proposals.append(best)
   proposals.sort(reverse=True)
   top=proposals[:18]
   masks=[features21[q[1]].to_numpy()<=q[2] if q[3]==-1 else features21[q[1]].to_numpy()>=q[2] for q in top]
   for size in [1,2]:
    for rule in combinations(range(len(top)),size):
     tested21+=1
     mask=masks[rule[0]].copy()
     for j in rule[1:]: mask &= masks[j]
     edge=mask&~np.r_[False,mask[:-1]]
     ix=np.flatnonzero(edge&valid)
     parts=[]
     for a,b in zip(cuts[:-1],cuts[1:]):
      chosen=[]; last=-1
      for i in ix[(ix>=a)&(ix+k<b)]:
       if i>=last: chosen.append(i); last=i+k
      parts.append(delta11[k][np.array(chosen,dtype=int)]*direction)
     tr,va=map(stats,parts[:2])
     if tr['n']>=100 and va['n']>=50 and min(tr['wr'],va['wr'])>=.57:
      rank21.append(dict(state=state,expiry=k,direction=direction,rule=[dict(feature=top[j][1],threshold=top[j][2],side=top[j][3]) for j in rule],train=tr,validation=va,holdout=stats(parts[2]),baseline_busy_at_signal=float(busy10[ix[ix<cuts[2]]].mean()) if (ix<cuts[2]).any() else 1))
rank21.sort(key=lambda q:min(q['train']['wr'],q['validation']['wr']),reverse=True)
report21=dict(run=21,tested=tested21,feature_count=len(features21),qualified=len(rank21),candidates=rank21,archive_count=len(archive21),limitations=['some features overlap prior searches','reused holdout','occupancy against seven only','production five excluded','no broker execution'])
Path('research/results/wave5_run21.json').write_text(json.dumps(report21,indent=2))
print(json.dumps(report21,indent=2))


# Deep audit 1: reconstruct frozen signals, verify counts, deduplicate and profile.
reserve22=list(active9); definitions22={}; duplicates22=[]; audit22=[]
for run,rank,feat in [(13,rank13,features13),(15,rank15,features15),(16,rank16,features15),(19,rank19,features19),(20,rank20,features20),(21,rank21,features21)]:
 for j,q in enumerate(rank):
  if q['holdout']['n']<50 or q['holdout']['wr']<.57: continue
  k=q['expiry']; direction=q['direction']; mask=np.ones(n,dtype=bool)
  for rule in q['rule']:
   v=feat[rule['feature']].to_numpy(); threshold=rule['threshold']
   mask &= v<=threshold if rule['side']==-1 else v>=threshold
  valid=valid11[k].to_numpy()&(state10==q['state']).to_numpy()
  if 'utc_hours' in q:
   start,end=q['utc_hours']; valid &= ((hour15>=start)&(hour15<end)).to_numpy()
  ix=np.flatnonzero(mask&~np.r_[False,mask[:-1]]&valid)
  label='R%d-%02d'%(run,j)
  events=[(int(i),label,k,float(delta11[k][i]*direction)) for i in ix]
  raw[label]=events
  actual=sim8([label])
  assert all(actual[z]['stats']['n']==q[key]['n'] and actual[z]['stats']['wins']==q[key]['wins'] for z,key in enumerate(['train','validation','holdout'])),label
  signature=[(i,k,d) for i,_,k,d in events]
  duplicate=next((b for b in reserve22 if [(i,k,d) for i,_,k,d in raw[b]]==signature),None)
  if duplicate:
   duplicates22.append(dict(label=label,duplicate_of=duplicate)); continue
  reserve22.append(label); definitions22[label]=q
for label in reserve22:
 monthly={}; hours={}; states={}
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1
  for i,_,k,d in raw[label]:
   if i<a or i+k>=b or i<last: continue
   last=i+k
   for group,key in [(monthly,str(t.iloc[i].strftime('%Y-%m'))),(hours,str(t.iloc[i].hour)),(states,str(state10.iloc[i]))]:
    group.setdefault(key,[]).append(d)
 audit22.append(dict(label=label,individual=sim8([label]),monthly={key:stats(np.array(v)) for key,v in monthly.items()},hours={key:stats(np.array(v)) for key,v in hours.items()},states={key:stats(np.array(v)) for key,v in states.items()}))
sets22={label:set(i for i,_,k,d in raw[label] if i<cuts[2]) for label in reserve22}
overlap22=[]
for j,a in enumerate(reserve22):
 for b in reserve22[j+1:]:
  ratio=len(sets22[a]&sets22[b])/max(1,min(len(sets22[a]),len(sets22[b])))
  if ratio>=.3: overlap22.append(dict(a=a,b=b,ratio=ratio))
archive22=archive21+[dict(definition=q,reasons=['holdout_gate_failed']) for q in rank21 if q['holdout']['n']<50 or q['holdout']['wr']<.57]+duplicates22
Path('research/results/deep_audit_archive.json').write_text(json.dumps(archive22,indent=2))
report22=dict(run=22,reserve=reserve22,duplicates=duplicates22,definitions=definitions22,profiles=audit22,overlaps=overlap22,baseline=sim8(active9),all=sim8(reserve22),limitations=['reused historical control','exact signal deduplication uses full history','production five not included','no broker execution','retrospective gap eligibility'])
Path('research/results/deep_audit_01.json').write_text(json.dumps(report22,indent=2))
print(json.dumps({k:v for k,v in report22.items() if k not in ['profiles','definitions']},indent=2))


# Deep audit 2: replay the exact production signal engine, no broker.
import types,sys
production23=types.ModuleType('production_engine23')
sys.modules[production23.__name__]=production23
exec(compile("\"\"\"Five-candidate EURUSD shadow engine. No broker order submission.\"\"\"\nfrom __future__ import annotations\nfrom dataclasses import dataclass, asdict\nfrom datetime import datetime, timezone, timedelta, date, time\nfrom pathlib import Path\nfrom typing import Optional, Iterable\nfrom zoneinfo import ZoneInfo\nimport csv, math\n\nNY = ZoneInfo(\"America/New_York\")\n\n@dataclass(frozen=True)\nclass Candle:\n    timestamp: datetime\n    open: float\n    high: float\n    low: float\n    close: float\n\n@dataclass(frozen=True)\nclass FeedCheck:\n    ok: bool\n    reason: str\n    count: int\n    latest_age_seconds: Optional[float]\n\n@dataclass(frozen=True)\nclass Signal:\n    candidate_id: str\n    candidate_name: str\n    direction: str\n    signal_time: str\n    entry_time: str\n    expiry_minutes: int\n    entry_reference: float\n    reason: str\n    regime: str = \"UNKNOWN\"\n\n@dataclass(frozen=True)\nclass Outcome:\n    candidate_id: str\n    signal_time: str\n    entry_time: str\n    expiry_time: str\n    direction: str\n    entry_price: float\n    exit_price: Optional[float]\n    result: str\n    payout: float\n    net_units: float\n\n\ndef _utc(dt: datetime) -> datetime:\n    if dt.tzinfo is None: return dt.replace(tzinfo=timezone.utc)\n    return dt.astimezone(timezone.utc)\n\ndef _parse_time(value: str) -> datetime:\n    return _utc(datetime.fromisoformat(value.replace(\"Z\", \"+00:00\")))\n\ndef load_candles(path: str | Path) -> list[Candle]:\n    rows=[]\n    with Path(path).open(\"r\", newline=\"\", encoding=\"utf-8-sig\") as f:\n        reader=csv.DictReader(f); required={\"datetime_utc\",\"open\",\"high\",\"low\",\"close\"}\n        if not required.issubset(reader.fieldnames or []): raise ValueError(f\"CSV must contain columns: {sorted(required)}\")\n        for row in reader:\n            try:\n                c=Candle(_parse_time(row[\"datetime_utc\"]), float(row[\"open\"]), float(row[\"high\"]), float(row[\"low\"]), float(row[\"close\"]))\n            except (TypeError, ValueError, KeyError): continue\n            vals=(c.open,c.high,c.low,c.close)\n            if not all(math.isfinite(x) and x>0 for x in vals): continue\n            if c.high < max(c.open,c.close,c.low) or c.low > min(c.open,c.close,c.high): continue\n            rows.append(c)\n    rows.sort(key=lambda x:x.timestamp)\n    dedup={c.timestamp:c for c in rows}\n    return [dedup[k] for k in sorted(dedup)]\n\ndef check_feed(candles: list[Candle], now: Optional[datetime]=None, min_bars:int=60, max_age_seconds:int=180)->FeedCheck:\n    if len(candles)<min_bars: return FeedCheck(False,f\"need at least {min_bars} valid candles\",len(candles),None)\n    now=_utc(now or datetime.now(timezone.utc)); age=(now-candles[-1].timestamp).total_seconds()\n    if age < -60: return FeedCheck(False,\"latest candle is more than 60s in the future\",len(candles),age)\n    if age>max_age_seconds: return FeedCheck(False,f\"stale feed: {age:.0f}s old\",len(candles),age)\n    for a,b in zip(candles[-min_bars:],candles[-min_bars+1:]):\n        gap=(b.timestamp-a.timestamp).total_seconds()\n        if not 50<=gap<=70: return FeedCheck(False,f\"minute gap detected: {gap:.0f}s\",len(candles),age)\n    return FeedCheck(True,\"fresh continuous feed\",len(candles),age)\n\ndef ema(values:list[float], period:int)->list[Optional[float]]:\n    out=[None]*len(values)\n    if len(values)<period:return out\n    alpha=2/(period+1); cur=sum(values[:period])/period; out[period-1]=cur\n    for i in range(period,len(values)):\n        cur=alpha*values[i]+(1-alpha)*cur; out[i]=cur\n    return out\n\ndef rsi(values:list[float],period:int=14)->list[Optional[float]]:\n    out=[None]*len(values)\n    if len(values)<=period:return out\n    gains=[max(values[i]-values[i-1],0) for i in range(1,len(values))]\n    losses=[max(values[i-1]-values[i],0) for i in range(1,len(values))]\n    ag=sum(gains[:period])/period; al=sum(losses[:period])/period\n    def calc(g,l): return 100.0 if l==0 and g>0 else 50.0 if l==0 else 100-100/(1+g/l)\n    out[period]=calc(ag,al)\n    for i in range(period+1,len(values)):\n        ag=((period-1)*ag+gains[i-1])/period; al=((period-1)*al+losses[i-1])/period\n        out[i]=calc(ag,al)\n    return out\n\ndef aggregate_m5(candles:list[Candle])->list[Candle]:\n    buckets={}\n    for c in candles:\n        t=c.timestamp.replace(second=0,microsecond=0); start=t.replace(minute=t.minute-t.minute%5)\n        buckets.setdefault(start,[]).append(c)\n    out=[]\n    for start,group in sorted(buckets.items()):\n        group.sort(key=lambda x:x.timestamp)\n        if len(group)!=5 or any((b.timestamp-a.timestamp).total_seconds()!=60 for a,b in zip(group,group[1:])): continue\n        if group[0].timestamp!=start: continue\n        out.append(Candle(start,group[0].open,max(x.high for x in group),min(x.low for x in group),group[-1].close))\n    return out\n\ndef _atr_series(m5:list[Candle], period:int=14)->list[Optional[float]]:\n    out=[None]*len(m5); trs=[]\n    for i,c in enumerate(m5):\n        if i==0: trs.append(c.high-c.low)\n        else:\n            pc=m5[i-1].close; trs.append(max(c.high-c.low,abs(c.high-pc),abs(c.low-pc)))\n        if i>=period-1: out[i]=sum(trs[i-period+1:i+1])/period\n    return out\n\ndef candidate_signals(candles:list[Candle])->list[Signal]:\n    \"\"\"Evaluate all five candidates on completed candles only; no future candle is used for a trigger.\"\"\"\n    if len(candles)<60:return []\n    m1_by_time={c.timestamp:c for c in candles}\n    m5=aggregate_m5(candles); out=[]\n    if len(m5)<2:return []\n    # Reset all rolling indicators after any missing M5 interval; never bridge a data gap.\n    e20=[None]*len(m5); e50=[None]*len(m5); r14=[None]*len(m5); atr=[None]*len(m5); segment_starts=[0]*len(m5)\n    segment_start=0\n    boundaries=[]\n    for k in range(1,len(m5)):\n        if (m5[k].timestamp-m5[k-1].timestamp).total_seconds()!=300:\n            boundaries.append((segment_start,k)); segment_start=k\n    boundaries.append((segment_start,len(m5)))\n    for left,right in boundaries:\n        for k in range(left,right): segment_starts[k]=left\n        segment=m5[left:right]\n        if len(segment)<14: continue\n        vals=[x.close for x in segment]\n        se20=ema(vals,20); se50=ema(vals,50); srsi=rsi(vals,14); satr=_atr_series(segment,14)\n        e20[left:right]=se20; e50[left:right]=se50; r14[left:right]=srsi; atr[left:right]=satr\n    # Previous completed UTC day/week levels, computed from M5 bars strictly before each signal bar.\n    daily={}; weekly={}\n    for c in m5:\n        d=c.timestamp.date(); iso=c.timestamp.isocalendar(); wk=(iso.year,iso.week)\n        daily.setdefault(d,[]).append(c); weekly.setdefault(wk,[]).append(c)\n    # Only completed FX trading periods may provide reference levels. A day is\n    # complete only when every expected M5 timestamp is present; Mon-Thu are\n    # full UTC days and Friday ends at 17:00 New York time. Holidays/gaps fail closed.\n    def complete_fx_day(day: date, bars: list[Candle]) -> bool:\n        if day.weekday() > 4:\n            return False\n        start = datetime.combine(day, time(0, 0), timezone.utc)\n        end = (datetime.combine(day, time(17, 0), NY).astimezone(timezone.utc)\n               if day.weekday() == 4 else start + timedelta(days=1))\n        expected = int((end - start).total_seconds() // 300)\n        if len(bars) != expected:\n            return False\n        return all(b.timestamp == start + timedelta(minutes=5*j) for j, b in enumerate(bars))\n\n    complete_days = {d: arr for d, arr in daily.items() if complete_fx_day(d, arr)}\n    day_low = {d: min(x.low for x in arr) for d, arr in complete_days.items()}\n    complete_weeks = {}\n    for week, arr in weekly.items():\n        week_days = [d for d in complete_days if (d.isocalendar().year, d.isocalendar().week) == week]\n        # A full FX week requires all five weekdays, with Friday's shortened session.\n        if len(week_days) == 5 and all(d.weekday() in {0,1,2,3,4} for d in week_days):\n            complete_weeks[week] = arr\n    week_low = {w: min(x.low for x in arr) for w, arr in complete_weeks.items()}\n    # CAND-001, 008, 010, 012 enter at the first M1 open of the next M5 bucket.\n    # The first M1 candle may be the live, still-forming candle supplied by the observer.\n    for i in range(1,len(m5)):\n        c=m5[i]; entry_time=c.timestamp+timedelta(minutes=5); entry_candle=m1_by_time.get(entry_time)\n        if entry_candle is None: continue\n        # EMA/RSI/ATR warm-up is required only by CAND-001 and CAND-012.\n        if e20[i] is not None and e50[i] is not None and r14[i] is not None and atr[i] is not None and r14[i]>=70 and c.close<c.open and e20[i]>e50[i]:\n            # Percentile against the preceding 120 completed M5 ATR values (current excluded).\n            prior=[x for x in atr[max(segment_starts[i],i-120):i] if x is not None]\n            rank=(sum(x<=atr[i] for x in prior)/len(prior)*100) if len(prior)==120 else 0\n            if len(prior)==120 and rank>67:\n                out.append(Signal(\"CAND-001\",\"RSI14 overbought + bearish M5\",\"PUT\",c.timestamp.isoformat(),entry_time.isoformat(),5,entry_candle.open,f\"RSI14={r14[i]:.2f}; bearish M5; EMA20>EMA50; ATR percentile={rank:.1f}\"))\n        # CAND-008: previous completed UTC week low sweep and reclaim, bullish close.\n        iso=c.timestamp.isocalendar(); current_week=(iso.year,iso.week)\n        previous_weeks=[w for w in week_low if w<current_week]\n        prev_key=max(previous_weeks) if previous_weeks else None\n        if prev_key is not None and c.low<week_low[prev_key] and c.close>week_low[prev_key] and c.close>c.open:\n            out.append(Signal(\"CAND-008\",\"Previous UTC-week low sweep/reclaim\",\"CALL\",c.timestamp.isoformat(),entry_time.isoformat(),30,entry_candle.open,f\"M5 swept and reclaimed prior UTC-week low {week_low[prev_key]:.5f}\"))\n        # CAND-010: close crosses below previous completed UTC-day low.\n        previous_days=[d for d in day_low if d<c.timestamp.date()]\n        prev_day=max(previous_days) if previous_days else None\n        if prev_day is not None and i>0 and (c.timestamp-m5[i-1].timestamp).total_seconds()==300 and m5[i-1].close>=day_low[prev_day] and c.close<day_low[prev_day]:\n            out.append(Signal(\"CAND-010\",\"Previous UTC-day low breakdown\",\"PUT\",c.timestamp.isoformat(),entry_time.isoformat(),60,entry_candle.open,f\"M5 close crossed below prior UTC-day low {day_low[prev_day]:.5f}\"))\n        # CAND-012: fresh bearish EMA20/EMA50 cross on completed M5.\n        if i>0 and (c.timestamp-m5[i-1].timestamp).total_seconds()==300 and e20[i-1] is not None and e50[i-1] is not None and e20[i-1]>=e50[i-1] and e20[i]<e50[i] and c.close<e20[i]:\n            out.append(Signal(\"CAND-012\",\"EMA20/EMA50 bearish cross\",\"PUT\",c.timestamp.isoformat(),entry_time.isoformat(),5,entry_candle.open,\"EMA20 crossed below EMA50; close below EMA20\"))\n    # CAND-014: completed NY 18:00->17:00 session downside shock; enter next 18:00 M1.\n    # Session candle timestamps are 18:00 through 16:59 NY (1380 minutes); 17:00-17:59 is excluded.\n    sessions={}\n    for c in candles:\n        local=c.timestamp.astimezone(NY); tm=local.timetz().replace(tzinfo=None)\n        if tm>=time(18,0): sid=local.date()+timedelta(days=1)\n        elif tm<time(17,0): sid=local.date()\n        else: continue\n        sessions.setdefault(sid,[]).append(c)\n    valid=[]\n    for sid,arr in sorted(sessions.items()):\n        arr.sort(key=lambda x:x.timestamp)\n        start_local=datetime.combine(sid-timedelta(days=1),time(18,0),NY)\n        expected_start=start_local.astimezone(timezone.utc)\n        if not arr or arr[0].timestamp!=expected_start: continue\n        # Expected timestamps: 23 trading hours; >=99% coverage; no gap >5 minutes.\n        expected=1380; times=[x.timestamp for x in arr]\n        if len(arr)<math.ceil(expected*.99): continue\n        if any((b-a).total_seconds()>300 for a,b in zip(times,times[1:])): continue\n        last_local=arr[-1].timestamp.astimezone(NY)\n        if last_local.date()!=sid or last_local.time().replace(tzinfo=None)<time(16,59): continue\n        ret=math.log(arr[-1].close/arr[0].open)\n        valid.append((sid,arr,ret,expected_start))\n    for j in range(20,len(valid)):\n        sid,arr,ret,start_utc=valid[j]\n        prior_abs=[abs(x[2]) for x in valid[j-20:j]]\n        threshold=sum(prior_abs)/20\n        if threshold>0 and ret<=-threshold:\n            entry_local=datetime.combine(sid,time(18,0),NY); entry_utc=entry_local.astimezone(timezone.utc)\n            entry=next((x for x in candles if x.timestamp==entry_utc),None)\n            if entry is not None:\n                out.append(Signal(\"CAND-014\",\"NY downside shock rebound\",\"CALL\",arr[-1].timestamp.isoformat(),entry.timestamp.isoformat(),30,entry.open,f\"NY session log return={ret:.5f}; prior-20 mean abs return={threshold:.5f}\"))\n    # Deterministic de-duplication.\n    unique={(s.candidate_id,s.signal_time):s for s in out}\n    return sorted(unique.values(),key=lambda s:(s.entry_time,s.candidate_id))\n\ndef resolve_outcomes(candles:list[Candle], signals:Iterable[Signal], payout:float=.92)->list[Outcome]:\n    \"\"\"Resolve signals only when the exact expiry minute is present; ties are draws.\"\"\"\n    by_time={c.timestamp:c for c in candles}; out=[]\n    for s in signals:\n        entry=_parse_time(s.entry_time); expiry=entry+timedelta(minutes=s.expiry_minutes-1)\n        c=by_time.get(expiry)\n        if c is None:\n            if candles and max(x.timestamp for x in candles)>expiry:\n                out.append(Outcome(s.candidate_id,s.signal_time,s.entry_time,expiry.isoformat(),s.direction.upper(),s.entry_reference,None,\"VOID_MISSING_EXPIRY\",payout,0.0))\n            continue\n        direction=s.direction.upper(); win=c.close>s.entry_reference if direction==\"CALL\" else c.close<s.entry_reference\n        tie=c.close==s.entry_reference; result=\"DRAW\" if tie else \"WIN\" if win else \"LOSS\"\n        net=0.0 if tie else payout if win else -1.0\n        out.append(Outcome(s.candidate_id,s.signal_time,s.entry_time,expiry.isoformat(),direction,s.entry_reference,c.close,result,payout,net))\n    return out\n\ndef append_signal_log(path:str|Path, signals:Iterable[Signal])->int:\n    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True); rows=list(signals)\n    if not rows:return 0\n    exists=path.exists()\n    with path.open(\"a\",newline=\"\",encoding=\"utf-8\") as f:\n        w=csv.DictWriter(f,fieldnames=list(asdict(rows[0]).keys()))\n        if not exists:w.writeheader()\n        for x in rows:w.writerow(asdict(x))\n    return len(rows)\n\ndef append_outcome_log(path:str|Path, outcomes:Iterable[Outcome])->int:\n    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True); rows=list(outcomes)\n    if not rows:return 0\n    exists=path.exists()\n    with path.open(\"a\",newline=\"\",encoding=\"utf-8\") as f:\n        w=csv.DictWriter(f,fieldnames=list(asdict(rows[0]).keys()))\n        if not exists:w.writeheader()\n        for x in rows:w.writerow(asdict(x))\n    return len(rows)\n\nclass DemoExecutionGate:\n    \"\"\"Fail-closed DEMO execution gate; REAL and OTC are never permitted.\"\"\"\n    def __init__(self,*,account_mode=\"DEMO\",instrument=\"EURUSD\",otc=False,explicit_live_authorization=False):\n        self.account_mode=account_mode.upper(); self.instrument=instrument.upper(); self.otc=otc; self.explicit_live_authorization=explicit_live_authorization\n    def can_submit(self,*,feed_ok:bool,payout:float,open_positions:int,daily_loss_units:float,max_daily_loss_units:float=3.0,allow_low_payout:bool=False)->tuple[bool,str]:\n        if self.account_mode!=\"DEMO\":return False,\"account mode must be DEMO\"\n        if self.instrument!=\"EURUSD\" or self.otc:return False,\"only non-OTC EURUSD is permitted\"\n        if not feed_ok:return False,\"feed is stale or discontinuous\"\n        try:\n            payout_value = float(payout)\n        except (TypeError, ValueError, OverflowError):\n            return False,\"payout is missing or invalid\"\n        if not math.isfinite(payout_value) or payout_value < 0 or payout_value > 1:\n            return False,\"payout is missing or invalid\"\n        if payout_value<.92 and not allow_low_payout:return False,\"payout below configured 92% floor\"\n        if open_positions>=1:return False,\"one-position limit reached\"\n        if daily_loss_units>=max_daily_loss_units:return False,\"daily loss limit reached\"\n        return True,\"risk checks passed\"\n    def can_submit_real(self)->bool:return False",'production_engine_snapshot.py','exec'),production23.__dict__)
candles23=[production23.Candle(dt.to_pydatetime(),float(a),float(b),float(cc),float(d)) for dt,a,b,cc,d in zip(t,o,h,l,c)]
signals23=production23.candidate_signals(candles23)
index23={dt:i for i,dt in enumerate(t)}
ids23=['CAND-001','CAND-008','CAND-010','CAND-012','CAND-014']
for label in ids23: raw[label]=[]
for s in signals23:
 entry=index23.get(pd.Timestamp(s.entry_time))
 if entry is None or entry<1: continue
 i=entry-1; k=s.expiry_minutes
 if i+k>=n or not valid11[k].iloc[i]: continue
 raw[s.candidate_id].append((i,s.candidate_id,k,float(delta11[k][i]*(1 if s.direction=='CALL' else -1))))
for label in ids23: raw[label].sort()
combined23=ids23+reserve22
report23=dict(run=23,engine_sha="53f0b88f670bbed5678624005b0a49c945f12fe8",individual={label:sim8([label]) for label in ids23},production=sim8(ids23),research=sim8(reserve22),combined=sim8(combined23),leave_one_out={label:sim8([a for a in combined23 if a!=label]) for label in ids23},limitations=['historical replay only','same reused holdout','weekday and future continuity filter shared with research','production risk gates and broker execution not simulated','no candidate disabled'])
Path('research/results/deep_audit_02.json').write_text(json.dumps(report23,indent=2))
print(json.dumps(report23,indent=2))


# Deep audit 3: diagnose production eligibility and screen inverted/contextual variants.
from collections import Counter
diagnostic24={}
for label in ids23:
 ss=[s for s in signals23 if s.candidate_id==label]
 rejected=Counter()
 for s in ss:
  j=index23.get(pd.Timestamp(s.entry_time))
  if j is None or j<1: rejected['missing_entry']+=1; continue
  i=j-1; k=s.expiry_minutes
  if i+k>=n: rejected['end_of_data']+=1
  elif (t.iloc[i+k]-t.iloc[i]).total_seconds()!=k*60: rejected['gap']+=1
  elif t.iloc[i].dayofweek>=5 or t.iloc[i+k].dayofweek>=5: rejected['weekend']+=1
 diagnostic24[label]=dict(engine_signals=len(ss),eligible=len(raw[label]),rejected=dict(rejected))
variants24=[]; tested24=0
# Fit thresholds on training only; evaluate validation before inspecting historical control.
for label in ids23:
 events=raw[label]
 if not events: continue
 ix=np.array([e[0] for e in events],dtype=int)
 trainmask=ix<cuts[1]
 filters=[('unfiltered',np.ones(len(ix),dtype=bool))]
 for name,v in features15.items():
  values=v.to_numpy()[ix]
  finite=values[trainmask & np.isfinite(values)]
  if len(finite)<30: continue
  for q in [.2,.4,.6,.8]:
   threshold=float(np.quantile(finite,q))
   for side in [-1,1]:
    filters.append((f'{name}:{side}:{threshold:.12g}',values<=threshold if side<0 else values>=threshold))
 for state in state10.unique():
  filters.append(('state:'+state,(state10.iloc[ix]==state).to_numpy()))
 for direction in [1,-1]:
  for rule,mask in filters:
   tested24+=1
   key='variant24'
   raw[key]=[(i,key,k,d*direction) for (i,_,k,d),keep in zip(events,mask) if keep]
   p=sim8([key]); a,b,z=[v['stats'] for v in p]
   if a['n']>=50 and b['n']>=25 and a['wr']>=.57 and b['wr']>=.57:
    variants24.append(dict(candidate=label,inverted=direction==-1,rule=rule,train=a,validation=b,holdout=z,passed=z['n']>=25 and z['wr']>=.57))
raw.pop('variant24',None)
variants24.sort(key=lambda q:(min(q['train']['wr'],q['validation']['wr']),q['validation']['n']),reverse=True)
report24=dict(run=24,diagnostics=diagnostic24,tested=tested24,qualified=len(variants24),passed=[q for q in variants24 if q['passed']],top=variants24[:15],limitations=['exploratory reused control','single filters only','lower sample gates for legacy diagnostics not admission','no live changes'])
Path('research/results/deep_audit_03.json').write_text(json.dumps(report24,indent=2))
print(json.dumps(report24,indent=2))


# Deep audit 4: individual contextual screening of all 30 frozen research candidates.
features25=dict(features15)
for collection in [features19,features20,features21]: features25.update(collection)
results25=[]; tested25=0; profiles25={}
for label in reserve22:
 events=raw[label]; ix=np.array([e[0] for e in events],dtype=int)
 trainmask=ix<cuts[1]
 filters=[]
 for name,v in features25.items():
  values=v.to_numpy()[ix]; finite=values[trainmask & np.isfinite(values)]
  if len(finite)<50: continue
  for q in [.2,.4,.6,.8]:
   threshold=float(np.quantile(finite,q))
   for side in [-1,1]:
    mask=values<=threshold if side<0 else values>=threshold
    filters.append((name,side,threshold,mask))
 base=sim8([label]); candidates=[]
 seen=set()
 for name,side,threshold,mask in filters:
  signature=np.packbits(mask).tobytes()
  if signature in seen: continue
  seen.add(signature); tested25+=1
  key='variant25'
  raw[key]=[(i,key,k,d) for (i,_,k,d),keep in zip(events,mask) if keep]
  p=sim8([key]); a,b,z=[v['stats'] for v in p]
  if a['n']>=50 and b['n']>=25 and a['wr']>=max(.57,base[0]['stats']['wr']) and b['wr']>=max(.57,base[1]['stats']['wr']):
   candidates.append(dict(candidate=label,feature=name,side=side,threshold=threshold,train=a,validation=b,holdout=z,passed=z['n']>=25 and z['wr']>=.57))
 candidates.sort(key=lambda q:(min(q['train']['wr'],q['validation']['wr']),q['validation']['n']),reverse=True)
 results25.extend(candidates)
 profiles25[label]=dict(base=[v['stats'] for v in base],qualified=len(candidates),passed=sum(q['passed'] for q in candidates),top=candidates[:3])
raw.pop('variant25',None)
report25=dict(run=25,tested=tested25,features=len(features25),qualified=len(results25),passed=sum(q['passed'] for q in results25),profiles=profiles25,limitations=['historical exploratory control reused','thresholds fit on train only','single contextual filters','reduced sample gates diagnostic only','no live changes'])
Path('research/results/deep_audit_04.json').write_text(json.dumps(report25,indent=2))
Path('research/results/deep_audit_04_variants.json').write_text(json.dumps(results25,indent=2))
print(json.dumps(report25,indent=2))


# Deep audit 5: threshold sensitivity and bounded pair screening, train/validation selection only.
from itertools import combinations
def assess26(label, rules):
 events=raw[label]; ix=np.array([e[0] for e in events],dtype=int)
 mask=np.ones(len(ix),dtype=bool)
 for name,side,threshold in rules:
  v=features25[name].to_numpy()[ix]
  mask &= v<=threshold if side<0 else v>=threshold
 raw['variant26']=[(i,'variant26',k,d) for (i,_,k,d),keep in zip(events,mask) if keep]
 return [v['stats'] for v in sim8(['variant26'])]
def score26(p):
 return min(p[0]['wr'],p[1]['wr'])
def gate26(p):
 return p[0]['n']>=50 and p[1]['n']>=25 and score26(p)>=.57
report_rows26=[]; tested26=0
for label in reserve22:
 pool=[q for q in results25 if q['candidate']==label]
 pool.sort(key=lambda q:(min(q['train']['wr'],q['validation']['wr']),q['validation']['n']),reverse=True)
 selected=[]; names=set()
 for q in pool:
  if q['feature'] in names: continue
  names.add(q['feature']); selected.append((q['feature'],q['side'],q['threshold']))
  if len(selected)>=12: break
 ix=np.array([e[0] for e in raw[label] if e[0]<cuts[1]],dtype=int)
 candidates=[]
 for rules in [(r,) for r in selected]+list(combinations(selected,2)):
  p=assess26(label,rules); tested26+=1
  if not gate26(p): continue
  neighbors=[]
  for j,(name,side,threshold) in enumerate(rules):
   v=features25[name].to_numpy()[ix]; v=v[np.isfinite(v)]
   step=float(np.quantile(v,.75)-np.quantile(v,.25))*.1
   if step<=0: continue
   for sign in [-1,1]:
    changed=list(rules); changed[j]=(name,side,threshold+sign*step)
    neighbors.append(assess26(label,changed)); tested26+=1
  robust=bool(neighbors) and all(gate26(a) and score26(a)>=score26(p)-.05 for a in neighbors)
  candidates.append(dict(rules=rules,train=p[0],validation=p[1],holdout=p[2],robust=robust,neighbors=len(neighbors),worst_neighbor_score=min([score26(a) for a in neighbors],default=0)))
 candidates.sort(key=lambda q:(q['robust'],min(q['train']['wr'],q['validation']['wr']),q['validation']['n']),reverse=True)
 report_rows26.append(dict(candidate=label,qualified=len(candidates),robust=sum(q['robust'] for q in candidates),top=candidates[:3]))
raw.pop('variant26',None)
report26=dict(run=26,tested=tested26,profiles=report_rows26,limitations=['reused historical control','top twelve distinct features per candidate selected without holdout ranking','threshold perturbation 10 percent of training IQR','reduced diagnostic sample gates','no independent confirmation'])
Path('research/results/deep_audit_05.json').write_text(json.dumps(report26,indent=2))
print(json.dumps(report26,indent=2))


# Deep audit 6: portfolio selection on train/validation only.
pool27=list(reserve22); mapping27={}
for row in report_rows26:
 label=row['candidate']
 for j,q in enumerate(row['top']):
  if not q['robust']: continue
  key=f'OPT-{label}-{j}'
  assess26(label,q['rules'])
  raw[key]=[(i,key,k,d) for i,_,k,d in raw['variant26']]
  pool27.append(key); mapping27[key]=dict(parent=label,rules=q['rules'])
raw.pop('variant26',None)
for j,q in enumerate(variants24):
 label=q['candidate']; rule=q['rule']; events=raw[label]
 ix=np.array([e[0] for e in events],dtype=int)
 if rule=='unfiltered': mask=np.ones(len(ix),dtype=bool)
 elif rule.startswith('state:'): mask=(state10.iloc[ix]==rule.split(':',1)[1]).to_numpy()
 else:
  name,side,threshold=rule.split(':'); v=features15[name].to_numpy()[ix]
  mask=v<=float(threshold) if int(side)<0 else v>=float(threshold)
 key=f'LEG-{j:03d}'
 raw[key]=[(i,key,k,-d if q['inverted'] else d) for (i,_,k,d),keep in zip(events,mask) if keep]
 pool27.append(key); mapping27[key]=dict(parent=label,rule=rule,inverted=q['inverted'])
# Deduplicate using development-period signals only.
seen27=set(); unique27=[]; duplicates27=[]
for key in pool27:
 sig=tuple((i,k,d) for i,_,k,d in raw[key] if i+k<cuts[2])
 if sig in seen27: duplicates27.append(key); continue
 seen27.add(sig); unique27.append(key)
def metrics27(labels):
 p=sim8(labels)
 return p
def dev27(p):
 a,b=p[:2]; return min(a['stats']['wr'],b['stats']['wr']),min(a['per_day'],b['per_day']),max(a['stats']['drawdown'],b['stats']['drawdown']),max(a['stats']['loss_streak'],b['stats']['loss_streak'])
# Compare quality/frequency tradeoffs; no holdout-based selection.
front27=[]
for floor in [.57,.60,.63,.66,.69]:
 chosen=[]; remaining=list(unique27)
 while remaining:
  best=None
  for key in remaining:
   p=metrics27(chosen+[key]); wr,rate,dd,streak=dev27(p)
   if wr<floor or min(v['stats']['n'] for v in p[:2])<25: continue
   score=(rate,wr,-dd,-streak)
   if best is None or score>best[0]: best=(score,key,p)
  if best is None: break
  if chosen and best[0][0]<=dev27(metrics27(chosen))[1]: break
  chosen.append(best[1]); remaining.remove(best[1])
 if chosen:
  p=metrics27(chosen)
  front27.append(dict(floor=floor,labels=chosen,metrics=p,excluded=remaining))
report27=dict(run=27,pool=len(pool27),unique=len(unique27),duplicates=duplicates27,baseline=metrics27(reserve22),frontier=front27,mapping=mapping27,limitations=['greedy search not global optimum','alphabetical simultaneous signal priority','historical control reused','future gap eligibility retained','no broker execution or live changes'])
Path('research/results/deep_audit_06.json').write_text(json.dumps(report27,indent=2))
print(json.dumps({k:v for k,v in report27.items() if k!='mapping'},indent=2))


# Deep audit 7: causal priority policies and development-only pruning.
scores28={}
for label in unique27:
 p=sim8([label])[0]['stats']
 scores28[label]=(p['wins']+10)/(p['n']+20)
def replay28(labels,policy):
 ev=[e for label in labels for e in raw[label]]
 def priority(e):
  i,label,k,d=e
  if policy=='short': return (k,-scores28[label],label)
  if policy=='edge_per_minute': return (-(1.92*scores28[label]-1)/k,-scores28[label],label)
  if policy=='quality': return (-scores28[label],k,label)
  return (label,)
 ev.sort(key=lambda e:(e[0],priority(e)))
 result=[]
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1; outcomes=[]; counts={}; conflicts=0
  for i,label,k,d in ev:
   if i<a or i+k>=b: continue
   if i<last: conflicts+=1; continue
   last=i+k; outcomes.append(d); counts[label]=counts.get(label,0)+1
  result.append(dict(stats=stats(np.array(outcomes)),per_day=len(outcomes)/max(1,days.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].nunique()),counts=counts,blocked=conflicts))
 return result
def utility28(p):
 return min(v['stats']['expectancy']*v['per_day'] for v in p[:2])
rows28=[]
for row in front27:
 labels=row['labels']
 policies={policy:replay28(labels,policy) for policy in ['alphabetical','short','quality','edge_per_minute']}
 policy=max(policies,key=lambda k:utility28(policies[k]))
 chosen=list(labels); removed=[]
 current=policies[policy]
 while len(chosen)>1:
  best=None
  for label in chosen:
   p=replay28([x for x in chosen if x!=label],policy)
   if any(p[j]['stats']['wr']<current[j]['stats']['wr'] or p[j]['stats']['expectancy']<current[j]['stats']['expectancy'] or p[j]['stats']['drawdown']>current[j]['stats']['drawdown']+1e-8 or p[j]['stats']['loss_streak']>current[j]['stats']['loss_streak'] or p[j]['per_day']<current[j]['per_day'] for j in [0,1]): continue
   if best is None or utility28(p)>best[0]: best=(utility28(p),label,p)
  if best is None: break
  chosen.remove(best[1]); removed.append(best[1]); current=best[2]
 rows28.append(dict(floor=row['floor'],policies=policies,selected_policy=policy,labels=chosen,archived_for_this_portfolio=removed,pruned=current))
report28=dict(run=28,rows=rows28,limitations=['priority learned from training only, policy chosen on development splits','historical control reused','retrospective gap eligibility retained','pruning local not global','no live changes'])
Path('research/results/deep_audit_07.json').write_text(json.dumps(report28,indent=2))
print(json.dumps(report28,indent=2))


# Deep audit 8: context profiles with frozen training estimates.
import pickle
context29=np.array([str(s)+'|'+str(int(hh)//8) for s,hh in zip(state10,t.dt.hour)])
profiles29={}
for label in unique27:
 events=raw[label]
 groups={}
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1; part={}
  for i,_,k,d in events:
   if i<a or i+k>=b or i<last: continue
   last=i+k
   part.setdefault(context29[i],[]).append(d)
  for key,vals in part.items(): groups.setdefault(key,{})[str(a)]=stats(np.array(vals))
 profiles29[label]=groups
# Freeze contextual scores using training only; shrink sparse cells.
prior29={}
for label,groups in profiles29.items():
 for key,parts in groups.items():
  p=parts.get(str(cuts[0]),{})
  prior29[label,key]=(p.get('wins',0)+20*scores28[label])/(p.get('n',0)+20)
def replay29(labels,policy):
 ev=[e for label in labels for e in raw[label]]
 def score(e):
  i,label,k,d=e
  q=prior29.get((label,context29[i]),scores28[label])
  return q if policy=='context_quality' else (1.92*q-1)/k
 ev.sort(key=lambda e:(e[0],-score(e),e[1]))
 out=[]
 for a,b in zip(cuts[:-1],cuts[1:]):
  last=-1; outcomes=[]; counts={}
  for i,label,k,d in ev:
   if i<a or i+k>=b or i<last: continue
   last=i+k; outcomes.append(d); counts[label]=counts.get(label,0)+1
  out.append(dict(stats=stats(np.array(outcomes)),per_day=len(outcomes)/max(1,days.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].nunique()),counts=counts))
 return out
rows29=[]
for row in front27:
 labels=row['labels']
 policies={p:replay29(labels,p) for p in ['context_quality','context_edge_per_minute']}
 policies['baseline']=sim8(labels)
 selected=max(policies,key=lambda p:utility28(policies[p]))
 rows29.append(dict(floor=row['floor'],selected=selected,policies=policies))
report29=dict(run=29,profiles=profiles29,rows=rows29,limitations=['context bins fixed at nine trend/volatility states and three UTC blocks','training-only scores with twenty pseudo observations','historical control reused','retrospective gap eligibility retained'])
Path('research/results/context_audit_29.json').write_text(json.dumps(report29,indent=2))
# Trusted local research checkpoint for future standalone stages.
with open('research/results/checkpoint29.pkl','wb') as fp:
 pickle.dump(dict(raw={k:raw[k] for k in unique27},unique=unique27,front=front27,context=context29,days=days,t=t,cuts=cuts,scores=scores28,profiles=profiles29,prior=prior29,rows=rows29),fp,protocol=4)
print(json.dumps(dict(run=29,rows=rows29,profile_count=len(profiles29)),indent=2))


# Deep audit 9: contextual admission, frozen training estimates.
rows30=[]
for row in front27:
 labels=row['labels']; trials=[]
 for threshold in [.52,.55,.57,.60,.63,.66]:
  for minimum in [10,20,40]:
   keys=[]
   for label in labels:
    key='G30-'+label
    def allowed(i):
     ctx=context29[i]
     cell=profiles29[label].get(ctx,{}).get(str(cuts[0]),{})
     return cell.get('n',0)>=minimum and prior29.get((label,ctx),0)>=threshold
    raw[key]=[(i,key,k,d) for i,_,k,d in raw[label] if allowed(i)]
    keys.append(key)
   p=sim8(keys)
   trials.append(dict(threshold=threshold,minimum=minimum,metrics=p))
   for key in keys: raw.pop(key,None)
 baseline=sim8(labels)
 eligible=[q for q in trials if all(q['metrics'][j]['stats']['wr']>=baseline[j]['stats']['wr'] and q['metrics'][j]['stats']['drawdown']<=baseline[j]['stats']['drawdown'] and q['metrics'][j]['stats']['loss_streak']<=baseline[j]['stats']['loss_streak'] and q['metrics'][j]['stats']['n']>=25 for j in [0,1])]
 selected=max(eligible,key=lambda q:utility28(q['metrics']),default=None)
 rows30.append(dict(floor=row['floor'],baseline=baseline,selected=selected,trials=trials))
report30=dict(run=30,rows=rows30,limitations=['training context estimates frozen','selection on development only','frequency tradeoff explicitly reported','reused historical control','monthly replication and free interval search pending'])
Path('research/results/context_gate_30.json').write_text(json.dumps(report30,indent=2))
print(json.dumps(dict(run=30,rows=[{k:v for k,v in q.items() if k!='trials'} for q in rows30]),indent=2))


# Stage 31: five-minute complementary signals, causal occupancy.
base31=front27[0]['labels']
busy31=np.zeros(n,dtype=bool)
last31=-1
for i,label,k,d in sorted([e for label in base31 for e in raw[label]],key=lambda e:(e[0],e[1])):
 if i<last31: continue
 busy31[i+1:i+k]=True
 last31=i+k
free31=~busy31
monthly31={}
for label in unique27:
 groups={}
 last=-1
 for i,_,k,d in raw[label]:
  if i<last: continue
  last=i+k
  groups.setdefault(str(month19[i]),[]).append(d)
 monthly31[label]={m:stats(np.array(v)) for m,v in groups.items()}
# New feature family: short candle geometry and path transitions.
features31={}
for p in [2,3,4,6,9,12,18,24]:
 span=(h-l).replace(0,np.nan)
 signed=(c-o)/span
 features31['geometry_'+str(p)]=signed.rolling(p).mean()
 features31['geometry_shift_'+str(p)]=signed.rolling(p).mean()-signed.rolling(p).mean().shift(p)
 features31['close_rank_'+str(p)]=(c-l.rolling(p).min())/(h.rolling(p).max()-l.rolling(p).min()).replace(0,np.nan)
 features31['range_dispersion_'+str(p)]=span.rolling(p).std()/atr
 features31['gap_pressure_'+str(p)]=(o-c.shift(1)).rolling(p).sum()/atr
 features31['reversal_rate_'+str(p)]=(r*r.shift(1)<0).rolling(p).mean()
rows31=[]; tested31=0
for state in sorted(set(state10)):
 state_mask=(state10==state).to_numpy()
 for name,series in features31.items():
  v=series.to_numpy()
  train=v[:cuts[1]][(state_mask&free31)[:cuts[1]]]
  train=train[np.isfinite(train)]
  if len(train)<100: continue
  for threshold in np.unique(np.quantile(train,[.05,.1,.2,.8,.9,.95])):
   for side in [-1,1]:
    mask=state_mask&np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)&valid11[5].to_numpy()
    ix=np.flatnonzero(mask)
    for direction in [-1,1]:
     tested31+=1
     key='NEW31'
     raw[key]=[(int(i),key,5,float(delta11[5][i]*direction)) for i in ix if free31[i]]
     p=sim8([key])
     if min(p[0]['stats']['n']/100,p[1]['stats']['n']/50)<1 or min(p[0]['stats']['wr'],p[1]['stats']['wr'])<.57: continue
     # Actual portfolio replay uses unrestricted signals; no retrospective occupancy gate.
     raw[key]=[(int(i),key,5,float(delta11[5][i]*direction)) for i in ix]
     combined=sim8(base31+[key])
     rows31.append(dict(state=str(state),feature=name,threshold=float(threshold),side=side,direction=direction,free_metrics=p,combined=combined,passed=p[2]['stats']['n']>=50 and p[2]['stats']['wr']>=.57))
raw.pop('NEW31',None)
report31=dict(run=31,tested=tested31,qualified=len(rows31),passed=sum(q['passed'] for q in rows31),rows=rows31,monthly=monthly31,limitations=['free interval screening uses baseline occupancy; combined replay is unrestricted','historical control reused','five minute features use closed candle data','standalone checkpoint loader pending'])
Path('research/results/complementary_31.json').write_text(json.dumps(report31,indent=2))
print(json.dumps(dict(run=31,tested=tested31,qualified=len(rows31),passed=sum(q['passed'] for q in rows31),rows=sorted(rows31,key=lambda q:min(q['free_metrics'][j]['stats']['wr'] for j in [0,1]),reverse=True)[:30]),indent=2))


# Stage 32: training-only event enrichment and paired sequence rules.
from itertools import combinations
features32=dict(features31)
for p in [3,5,8,13,21]:
 features32['state_switch_'+str(p)]=(state10!=state10.shift(1)).rolling(p).sum()
 features32['trend_transition_'+str(p)]=trend-trend.shift(p)
 features32['vol_transition_'+str(p)]=vol-vol.shift(p)
 features32['path_turn_'+str(p)]=(c-c.shift(p))*(c.shift(p)-c.shift(2*p))/atr.pow(2)
move32=((c.shift(-5)-o.shift(-1))/atr).to_numpy()
rows32=[]; tested32=0
for state in sorted(set(state10)):
 base=(state10==state).to_numpy()&valid11[5].to_numpy()
 dev=base&free31&(np.arange(n)<cuts[1]-5)
 for direction in [-1,1]:
  target=direction*move32>=1.5
  if (dev&target).sum()<50: continue
  rules=[]
  for name,series in features32.items():
   v=series.to_numpy(); sample=v[dev&np.isfinite(v)]
   if len(sample)<100: continue
   for q in [.1,.2,.8,.9]:
    threshold=float(np.quantile(sample,q)); side=-1 if q<.5 else 1
    mask=np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
    m=dev&mask
    if m.sum()<100: continue
    rules.append((float(target[m].mean()),name,side,threshold,mask))
  rules.sort(key=lambda z:z[0],reverse=True)
  top=rules[:16]
  for pair in [(z,) for z in top]+list(combinations(top,2)):
   if len({z[1] for z in pair})!=len(pair): continue
   mask=base.copy()
   for z in pair: mask &= z[4]
   ix=np.flatnonzero(mask); key='NEW32'; tested32+=1
   raw[key]=[(int(i),key,5,float(delta11[5][i]*direction)) for i in ix if free31[i]]
   p=sim8([key])
   if p[0]['stats']['n']<100 or p[1]['stats']['n']<50 or min(p[j]['stats']['wr'] for j in [0,1])<.57: continue
   raw[key]=[(int(i),key,5,float(delta11[5][i]*direction)) for i in ix]
   combined=sim8(base31+[key])
   rows32.append(dict(state=str(state),direction=direction,rules=[list(z[1:4]) for z in pair],free_metrics=p,combined=combined,passed=p[2]['stats']['n']>=50 and p[2]['stats']['wr']>=.57))
raw.pop('NEW32',None)
report32=dict(run=32,tested=tested32,qualified=len(rows32),passed=sum(q['passed'] for q in rows32),rows=rows32,limitations=['future movement used only for training enrichment','historical control reused','baseline free intervals used for screening only','combined replay unrestricted'])
Path('research/results/sequence_32.json').write_text(json.dumps(report32,indent=2))
print(json.dumps(dict(run=32,tested=tested32,qualified=len(rows32),passed=sum(q['passed'] for q in rows32),rows=rows32[:30]),indent=2))


# Stage 33: reconstruct all development-qualified rules, audit six historical passes.
audit33=[]; events33={}
for j,q in enumerate(rows32):
 key=f'S32-{j:02d}'
 mask=(state10==q['state']).to_numpy()&valid11[5].to_numpy()
 for name,side,threshold in q['rules']:
  v=features32[name].to_numpy()
  mask &= np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
 ix=np.flatnonzero(mask)
 raw[key]=[(int(i),key,5,float(delta11[5][i]*q['direction'])) for i in ix]
 events33[key]=set(int(i) for i in ix if i<cuts[2])
 if not q['passed']: continue
 base=sim8([key]); trials=[]
 for name,side,threshold in q['rules']:
  v=features32[name].to_numpy()
  sample=v[:cuts[1]]; sample=sample[np.isfinite(sample)]
  scale=float(np.quantile(sample,.75)-np.quantile(sample,.25))
  for shift in [-.1,.1]:
   m=(state10==q['state']).to_numpy()&valid11[5].to_numpy()
   for nn,ss,tt in q['rules']:
    vv=features32[nn].to_numpy(); tt=tt+shift*scale if nn==name else tt
    m &= np.isfinite(vv)&(vv<=tt if ss<0 else vv>=tt)
   raw['PERT33']=[(int(i),'PERT33',5,float(delta11[5][i]*q['direction'])) for i in np.flatnonzero(m)]
   trials.append(dict(feature=name,shift=shift,metrics=sim8(['PERT33'])))
 months={}; last=-1
 for i,_,k,d in raw[key]:
  if i<last: continue
  last=i+k; months.setdefault(str(month19[i]),[]).append(d)
 audit33.append(dict(label=key,definition=q['rules'],state=q['state'],direction=q['direction'],standalone=base,monthly={m:stats(np.array(v)) for m,v in months.items()},perturbations=trials))
raw.pop('PERT33',None)
overlap33=[]
for a,b in combinations([q['label'] for q in audit33],2):
 x,y=events33[a],events33[b]
 overlap33.append(dict(a=a,b=b,intersection=len(x&y),jaccard=len(x&y)/max(1,len(x|y))))
# Compare additions using development constraints, not historical pass flags.
portfolio33=[]
for row in front27:
 labels=list(row['labels']); baseline=sim8(labels); current=baseline; added=[]
 remaining=list(events33)
 while remaining:
  options=[]
  for key in remaining:
   p=sim8(labels+[key])
   if all(p[j]['stats']['wr']>=current[j]['stats']['wr'] and p[j]['stats']['expectancy']>=current[j]['stats']['expectancy'] and p[j]['stats']['drawdown']<=current[j]['stats']['drawdown']+1e-8 and p[j]['stats']['loss_streak']<=current[j]['stats']['loss_streak'] and p[j]['per_day']>=current[j]['per_day'] for j in [0,1]):
    options.append((min(p[j]['per_day'] for j in [0,1]),key,p))
  if not options: break
  _,key,current=max(options,key=lambda z:(z[0],z[1]))
  labels.append(key); added.append(key); remaining.remove(key)
 portfolio33.append(dict(floor=row['floor'],added=added,baseline=baseline,metrics=current))
report33=dict(run=33,audit=audit33,overlap=overlap33,portfolios=portfolio33,limitations=['six historical passes are exploratory','portfolio selection uses all 25 development-qualified rules','additional filter discovery pending','historical control reused'])
Path('research/results/audit_33.json').write_text(json.dumps(report33,indent=2))
print(json.dumps(dict(run=33,audit=[dict(label=q['label'],standalone=q['standalone']) for q in audit33],overlap=overlap33,portfolios=portfolio33),indent=2))


# Stage 34: development-only loss discrimination and portfolio replacements.
features34=dict(features25); features34.update(features32)
filters34=[]; profiles34={}; tested34=0
for key in events33:
 ev=raw[key]; ix=np.array([e[0] for e in ev],dtype=int); outcomes=np.array([e[3] for e in ev])
 train=ix+5<cuts[1]; base=sim8([key]); ranking=[]
 for name,series in features34.items():
  v=series.to_numpy()[ix]; finite=np.isfinite(v); sample=v[train&finite]
  if len(sample)<100: continue
  win=v[train&finite&(outcomes>0)]; loss=v[train&finite&(outcomes<0)]
  if len(win)<20 or len(loss)<20: continue
  scale=np.quantile(sample,.75)-np.quantile(sample,.25)
  if scale>0: ranking.append((abs(float(np.median(win)-np.median(loss)))/scale,name))
 ranking.sort(reverse=True); profiles34[key]=ranking[:15]
 options=[]
 for _,name in ranking[:15]:
  v=features34[name].to_numpy()[ix]; sample=v[train&np.isfinite(v)]
  for threshold in np.unique(np.quantile(sample,[.2,.4,.6,.8])):
   for side in [-1,1]:
    keep=np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
    raw['TMP34']=[(e[0],'TMP34',e[2],e[3]) for e,kp in zip(ev,keep) if kp]
    p=sim8(['TMP34']); tested34+=1
    if p[0]['stats']['n']<100 or p[1]['stats']['n']<50: continue
    if any(p[j]['stats']['wr']<max(.57,base[j]['stats']['wr']) or p[j]['stats']['expectancy']<base[j]['stats']['expectancy'] for j in [0,1]): continue
    options.append((min(p[j]['stats']['wr'] for j in [0,1]),name,side,float(threshold),p,list(raw['TMP34'])))
 options.sort(key=lambda z:(z[0],z[4][1]['stats']['n']),reverse=True)
 for j,(_,name,side,threshold,p,ev2) in enumerate(options[:2]):
  label=f'F34-{key}-{j}'; raw[label]=[(i,label,k,d) for i,_,k,d in ev2]
  filters34.append(dict(label=label,parent=key,feature=name,side=side,threshold=threshold,metrics=p))
raw.pop('TMP34',None)
# Same-day loss-rate correlation on development dates only, with common active days.
daily34={}
for key in list(events33)+[q['label'] for q in filters34]:
 groups={}; last=-1
 for i,_,k,d in raw[key]:
  if i+k>=cuts[2] or i<last: continue
  last=i+k; groups.setdefault(str(t.iloc[i].date()),[]).append(float(d<0))
 daily34[key]={day:float(np.mean(v)) for day,v in groups.items()}
corr34=[]
for a,b in combinations(daily34,2):
 common=sorted(set(daily34[a])&set(daily34[b]))
 if len(common)<20: continue
 x1=[daily34[a][d] for d in common]; x2=[daily34[b][d] for d in common]
 if np.std(x1)>0 and np.std(x2)>0: corr34.append(dict(a=a,b=b,days=len(common),correlation=float(np.corrcoef(x1,x2)[0,1])))
# Bounded one-for-one swaps: weakest ten by development standalone WR.
swaps34=[]
for row in front27:
 labels=list(row['labels']); baseline=sim8(labels)
 weakest=sorted(labels,key=lambda k:min(p['stats']['wr'] for p in sim8([k])[:2]))[:10]
 best=None; tested=0
 for old in weakest:
  for new in list(events33)+[q['label'] for q in filters34]:
   p=sim8([k for k in labels if k!=old]+[new]); tested+=1
   if not all(p[j]['stats']['wr']>=baseline[j]['stats']['wr'] and p[j]['stats']['expectancy']>=baseline[j]['stats']['expectancy'] and p[j]['stats']['drawdown']<=baseline[j]['stats']['drawdown']+1e-8 and p[j]['stats']['loss_streak']<=baseline[j]['stats']['loss_streak'] and p[j]['per_day']>=baseline[j]['per_day'] for j in [0,1]): continue
   score=min(p[j]['stats']['expectancy']*p[j]['per_day'] for j in [0,1])
   if best is None or score>best[0]: best=(score,old,new,p)
 swaps34.append(dict(floor=row['floor'],tested=tested,selected=None if best is None else dict(removed=best[1],added=best[2],metrics=best[3])))
report34=dict(run=34,tested=tested34,filters=filters34,profiles=profiles34,correlations=corr34,swaps=swaps34,limitations=['daily correlation is descriptive, not causal','bounded swaps only','reused historical control','no production changes'])
Path('research/results/loss_analysis_34.json').write_text(json.dumps(report34,indent=2))
print(json.dumps(dict(run=34,tested=tested34,filters=filters34,correlations=len(corr34),swaps=swaps34),indent=2))


# Stage 35: bounded iterative replacements, paired filters and inverted signals.
pool35=list(events33)+[q['label'] for q in filters34]
for key in list(pool35):
 label='INV35-'+key
 raw[label]=[(i,label,k,-d) for i,_,k,d in raw[key]]
 p=sim8([label])
 if min(z['stats']['wr'] for z in p[:2])>=.57 and p[0]['stats']['n']>=100 and p[1]['stats']['n']>=50: pool35.append(label)
for key in events33:
 variants=[q['label'] for q in filters34 if q['parent']==key]
 if len(variants)<2: continue
 ix=set(e[0] for e in raw[variants[1]])
 label='PAIR35-'+key
 raw[label]=[(i,label,k,d) for i,_,k,d in raw[variants[0]] if i in ix]
 p=sim8([label])
 if min(z['stats']['wr'] for z in p[:2])>=.57 and p[0]['stats']['n']>=100 and p[1]['stats']['n']>=50: pool35.append(label)
rows35=[]
for row in front27:
 labels=list(row['labels']); baseline=sim8(labels); current=baseline; changes=[]; tested=0
 for step in range(4):
  weakest=sorted(labels,key=lambda k:min(p['stats']['wr'] for p in sim8([k])[:2]))[:10]
  best=None
  for old in weakest:
   for new in pool35:
    if new in labels: continue
    trial=[k for k in labels if k!=old]+[new]
    p=sim8(trial); tested+=1
    if not all(p[j]['stats']['wr']>=current[j]['stats']['wr'] and p[j]['stats']['expectancy']>=current[j]['stats']['expectancy'] and p[j]['stats']['drawdown']<=current[j]['stats']['drawdown']+1e-8 and p[j]['stats']['loss_streak']<=current[j]['stats']['loss_streak'] and p[j]['per_day']>=current[j]['per_day'] for j in [0,1]): continue
    score=min(p[j]['stats']['expectancy']*p[j]['per_day'] for j in [0,1])
    if score<=min(current[j]['stats']['expectancy']*current[j]['per_day'] for j in [0,1])+1e-10: continue
    if best is None or score>best[0]: best=(score,old,new,trial,p)
  if best is None: break
  _,old,new,labels,current=best; changes.append(dict(removed=old,added=new))
 rows35.append(dict(floor=row['floor'],tested=tested,changes=changes,labels=labels,baseline=baseline,metrics=current))
report35=dict(run=35,pool=pool35,rows=rows35,limitations=['greedy sequential swaps, not exhaustive simultaneous search','paired filters limited to two selected stage34 filters','historical control reused','no production changes'])
Path('research/results/portfolio_35.json').write_text(json.dumps(report35,indent=2))
print(json.dumps(report35,indent=2))


# Stage 36: frozen-rule chronological diagnostics and execution sensitivity.
rows36=[]
for row in rows35:
 labels=row['labels']; ev=sorted([e for key in labels for e in raw[key]],key=lambda e:(e[0],e[1]))
 monthly={}; stress=[]
 for delay in [0,1,2]:
  for pip in [0,.5,1,2]:
   parts=[]; excluded=0
   for a,b in zip(cuts[:-1],cuts[1:]):
    last=-1; outcomes=[]
    for i,key,k,d in ev:
     if i<a or i+k+delay>=b or i<last: continue
     entry=i+1+delay; end=i+k+delay
     if (t.iloc[end]-t.iloc[i]).total_seconds()!=(k+delay)*60: excluded+=1; continue
     # Direction cannot be inferred from ties; use original price move otherwise.
     original=float(delta11[k][i])
     if original==0: 
      if delay or pip: excluded+=1; continue
      outcome=0.
     else:
      direction=d/original
      outcome=float(np.sign(direction*(c.iloc[end]-o.iloc[entry])-pip*.0001))
     last=end; outcomes.append(outcome)
     if delay==0 and pip==0: monthly.setdefault(str(month19[i]),[]).append(outcome)
    parts.append(stats(np.array(outcomes)))
   stress.append(dict(delay=delay,adverse_pips=pip,metrics=parts,excluded=excluded))
 rows36.append(dict(floor=row['floor'],monthly={m:stats(np.array(v)) for m,v in monthly.items()},stress=stress))
report36=dict(run=36,rows=rows36,limitations=['frozen rules were selected using this archive; chronological diagnostics are not independent walk-forward','original ties excluded from perturbed scenarios because direction is not stored','delay shifts both entry and expiry','no production changes'])
Path('research/results/stability_36.json').write_text(json.dumps(report36,indent=2))
print(json.dumps(report36,indent=2))


# Stage 37: margin-aware screening with training-only threshold selection.
rows37=[]; tested37=0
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
    mask=base.copy()
    for z in pair: mask &= z[4]
    ix=np.flatnonzero(mask); tested37+=1
    metrics=[]
    for pip in [0,.5,1,2]:
     raw['TMP37']=[(int(i),'TMP37',k,float(np.sign(direction*move[i]-pip*.0001))) for i in ix]
     metrics.append(sim8(['TMP37']))
    if any(metrics[0][j]['stats']['n']<([100,50][j]) or metrics[0][j]['stats']['wr']<.57 or metrics[1][j]['stats']['wr']<.55 or metrics[2][j]['stats']['expectancy']<=0 for j in [0,1]): continue
    rows37.append(dict(expiry=k,state=str(state),direction=direction,rules=[list(z[1:4]) for z in pair],metrics=metrics,passed=metrics[0][2]['stats']['n']>=50 and metrics[0][2]['stats']['wr']>=.57 and metrics[1][2]['stats']['wr']>=.55 and metrics[2][2]['stats']['expectancy']>0))
raw.pop('TMP37',None)
report37=dict(run=37,tested=tested37,qualified=len(rows37),passed=sum(q['passed'] for q in rows37),rows=rows37,limitations=['historical control reused','margin thresholds are hypothetical','full nested walk-forward pending','no production changes'])
Path('research/results/margin_37.json').write_text(json.dumps(report37,indent=2))
print(json.dumps(dict(run=37,tested=tested37,qualified=len(rows37),passed=sum(q['passed'] for q in rows37),rows=rows37[:30]),indent=2))
