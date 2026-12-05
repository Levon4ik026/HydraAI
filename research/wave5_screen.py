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
