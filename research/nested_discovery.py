"""Nested chronological discovery; all rules and priorities fitted before forward data."""
import argparse, hashlib, json
from pathlib import Path
from itertools import combinations
import numpy as np
import pandas as pd
from frequency_expansion import valid_expiry
from portfolio_walkforward import replay, metrics, passes, score, partition_metrics

QUANTILES=(.1,.2,.3,.7,.8,.9)
TOP=8
MAX_POOL=100
MAX_MEMBERS=20
WARMUP=1800
MIN_DAILY=1.
OUT=Path('research/results/nested-discovery')

def extra_features(x):
 c=x.close; o=x.open; h=x.high; l=x.low
 r=c.diff(); atr=(h-l).rolling(60).mean().replace(0,np.nan)
 out={}
 for p in (10,30,60,120,240):
  sd=r.rolling(p).std().replace(0,np.nan)
  out[f'new_return_z{p}']=r/sd
  out[f'new_realized_vol_ratio{p}']=sd/r.rolling(1440).std().replace(0,np.nan)
  out[f'new_range_breakout{p}']=(c-h.shift(1).rolling(p).max())/atr
  out[f'new_range_breakdown{p}']=(c-l.shift(1).rolling(p).min())/atr
  out[f'new_signed_body_consistency{p}']=((c-o).rolling(p).mean()/(c-o).rolling(p).std().replace(0,np.nan))
  out[f'new_return_kurtosis{p}']=r.rolling(p).kurt()
  out[f'new_shock_ratio{p}']=r.abs().rolling(p).max()/r.abs().rolling(p).mean().replace(0,np.nan)
  out[f'new_close_z{p}']=(c-c.rolling(p).mean())/c.rolling(p).std().replace(0,np.nan)
 return out

def windows(n,fold):
 a=n*(5+fold)//10; b=n*(6+fold)//10
 return WARMUP,int(a*.75),a,b

def groups(t,states):
 hours=t.dt.hour.to_numpy()
 trend=np.array([s.split('_')[0] for s in states])
 vol=np.array([s.split('_')[-1] for s in states])
 for lo,hi,label in [(0,8,'asia_utc'),(8,16,'europe_utc'),(16,24,'america_utc')]:
  s=(hours>=lo)&(hours<hi)
  yield label+'/all',s
  for v in ('down','flat','up'): yield label+'/trend/'+v,s&(trend==v)
  for v in ('low','normal','high'): yield label+'/vol/'+v,s&(vol==v)

def thin(ix,k,a,b):
 ix=ix[(ix>=a)&(ix+k<b)]
 out=[]; pos=0
 while pos<len(ix):
  i=int(ix[pos]); out.append(i)
  pos=int(np.searchsorted(ix,i+k,'left'))
 return np.asarray(out,dtype=int)

def daily(t,a,b):
 q=t.iloc[a:b]; return int(q[q.dt.dayofweek<5].dt.normalize().nunique())

def fit_rules(features,names,ix):
 # Quantiles only from the fit slice. Cache sparse row indices, never outcomes.
 rules=[]
 for j,name in enumerate(names):
  v=features[ix,j]; fin=np.isfinite(v)
  if fin.sum()<200: continue
  thresholds=np.quantile(v[fin],QUANTILES)
  for q,th in zip(QUANTILES,thresholds):
   side=-1 if q<.5 else 1
   rows=ix[fin&((v<=th) if side<0 else (v>=th))]
   if len(rows)>=100: rules.append((j,str(name),side,float(th),rows))
 return rules

def rank_rules(rules,k,move,valid,fit_end,direction,free):
 # Score only settled outcomes inside fit; second pass weights uncovered fit slots.
 rank=[]
 for j,name,side,th,rows in rules:
  rr=rows[(rows+k<fit_end)&valid[rows]]
  if len(rr)<100: continue
  z=direction*move[rr]
  weight=free[rr]
  quality=float((z>=.00015).mean())
  gap_quality=float(((z>=.00015)*weight).sum()/max(1,weight.sum()))
  rank.append((quality,gap_quality,float(weight.mean()),j,name,side,th))
 first=sorted(rank,key=lambda r:(-r[0],r[4],r[5],r[6]))[:TOP]
 second=sorted(rank,key=lambda r:(-r[1]*r[2],r[4],r[5],r[6]))[:TOP]
 return list(dict.fromkeys(first+second))

def find_candidates(features,names,t,states,o,c,cut,free,seen,old=None):
 start,fit_end,train_end,forward_end=cut
 # Hard boundary: discovery has no price/feature row after train_end.
 assert len(t)==train_end and len(c)==train_end and len(features)==train_end
 days=[daily(t,start,fit_end),daily(t,fit_end,train_end)]
 ix0=np.arange(train_end)
 by_k={k:valid_expiry(t,k) for k in range(1,61)}
 moves={}
 for k in range(1,61):
  m=np.full(train_end,np.nan); m[:-k]=c[k:]-o[1:train_end-k+1]; moves[k]=m
 found={} if old is None else dict(old); tested=0; pruned=0; duplicates=0
 for group,base in groups(t,states):
  fit_ix=np.flatnonzero(base&(ix0>=start)&(ix0<fit_end))
  if len(fit_ix)<200: continue
  rules=fit_rules(features,names,fit_ix)
  base_ix=np.flatnonzero(base&(ix0>=start))
  for k in range(1,61):
   valid=by_k[k]; move=moves[k]
   for d in (-1,1):
    top=rank_rules(rules,k,move,valid,fit_end,d,free)
    eligible=base_ix[valid[base_ix]]
    masks=[]
    for _,_,_,j,name,side,th in top:
     v=features[eligible,j]; masks.append(np.isfinite(v)&(v<=th if side<0 else v>=th))
    for combo in [(i,) for i in range(len(top))]+list(combinations(range(len(top)),2)):
     rs=sorted([(top[i][4],top[i][5],top[i][6]) for i in combo])
     if len({r[0] for r in rs})!=len(rs): continue
     definition=[k,group,d,rs]; key=json.dumps(definition,sort_keys=True)
     if key in seen: duplicates+=1; continue
     seen.add(key)
     mask=masks[combo[0]].copy()
     for i in combo[1:]: mask &= masks[i]
     ix=eligible[mask]
     tr=thin(ix,k,start,fit_end)
     if len(tr)<max(100,days[0]*MIN_DAILY): pruned+=1; continue
     m0=metrics(d*move[tr]); tested+=1
     if not passes(m0,100): continue
     va=thin(ix,k,fit_end,train_end)
     if len(va)<max(50,days[1]*MIN_DAILY): continue
     m1=metrics(d*move[va])
     if not passes(m1,50): continue
     cid=hashlib.sha256(key.encode()).hexdigest()
     found[cid]=dict(candidate_id=cid,definition=definition,fit_metrics=[m0,m1],fit_days=days)
  print(json.dumps(dict(group=group,tested=tested,passed=len(found),pruned=pruned,duplicates=duplicates)),flush=True)
 return found,dict(tested=tested,pruned=pruned,duplicate_skips=duplicates,passed=len(found))

def make_events(pool,features,names,t,states,o,c):
 lookup={str(v):i for i,v in enumerate(names)}
 base=dict(groups(t,states)); valid={k:valid_expiry(t,k) for k in {r['definition'][0] for r in pool.values()}}
 events={}
 for cid,r in pool.items():
  k,g,d,rules=r['definition']
  m=base[g]&valid[k]
  for name,side,th in rules:
   v=features[:,lookup[name]]; m &= np.isfinite(v)&(v<=th if side<0 else v>=th)
  ix=np.flatnonzero(m); events[cid]=(ix,k,d*(c[ix+k]-o[ix+1]))
 return events

def choose(pool,events,cut,t):
 start,fit_end,train_end,_=cut
 win=[(start,fit_end),(fit_end,train_end)]; days=[daily(t,a,b) for a,b in win]
 ranked=sorted(pool,key=lambda cid:(-score(pool[cid]['fit_metrics'],days)[1],-score(pool[cid]['fit_metrics'],days)[0],cid))
 reps=[]; sets={}
 # Deduplicate highly overlapping signal times on fit + selection only.
 for cid in ranked:
  ix,k,_=events[cid]; s=set(ix[(ix>=start)&(ix+k<train_end)].tolist())
  if any(len(s&sets[r])/max(1,len(s|sets[r]))>=.8 for r in reps): continue
  reps.append(cid); sets[cid]=s
  if len(reps)>=MAX_POOL: break
 selected=[]; current=0.
 for _ in range(MAX_MEMBERS):
  best=None
  for cid in reps:
   if cid in selected: continue
   ms=partition_metrics(selected+[cid],events,win)
   if not all(passes(m,lim) for m,lim in zip(ms,(100,50))): continue
   val=score(ms,days)
   if val[0]<=current: continue
   if best is None or val>best[0]: best=(val,cid)
  if best is None: break
  current=best[0][0]; selected.append(best[1])
 return selected,dict(representatives=len(reps),fit_metrics=partition_metrics(selected,events,win))

def free_slots(ids,events,cut):
 start,fit_end,train_end,_=cut
 free=np.ones(train_end,dtype=bool)
 # Exact replay of fixed priorities, mark occupancy by selected candidate expiry.
 items=[]
 for priority,cid in enumerate(ids):
  ix,k,_=events[cid]
  for i in ix[(ix>=start)&(ix+k<fit_end)]: items.append((int(i),priority,k))
 last=-1
 for i,_,k in sorted(items):
  if i<last: continue
  free[i:i+k]=False; last=i+k
 return free

def main():
 p=argparse.ArgumentParser(); p.add_argument('--fold',type=int,required=True); a=p.parse_args()
 assert 0<=a.fold<5
 history=Path('research/data/eurusd_research_clean.csv')
 report=json.loads(next(Path('context').rglob('stage40-context.json')).read_text())
 assert report['source_version'].split(':')[0]==hashlib.sha256(history.read_bytes()).hexdigest()
 x=pd.read_csv(history); t=pd.to_datetime(x.iloc[:,0],utc=True)
 assert t.max()==pd.Timestamp('2026-11-05T16:08:00Z')
 cut=windows(len(x),a.fold); start,fit_end,train_end,end=cut
 with np.load(next(Path('context').rglob('stage40-context.npz')),allow_pickle=False) as z:
  features=z['features'][:end]; names=z['names'].tolist(); states=z['state'][:end]
 assert len(features)==end
 extra=extra_features(x.iloc[:end])
 features=np.column_stack([features]+[v.to_numpy() for v in extra.values()]); names+=list(extra)
 assert len(set(names))==len(names)
 o=x.open.to_numpy()[:end]; c=x.close.to_numpy()[:end]
 train=(features[:train_end],names,t.iloc[:train_end],states[:train_end],o[:train_end],c[:train_end])
 seen=set(); free=np.ones(train_end,dtype=bool)
 pool,first=find_candidates(*train,cut,free,seen)
 events=make_events(pool,*train); ids,initial=choose(pool,events,cut,t.iloc[:train_end])
 free=free_slots(ids,events,cut)
 pool,second=find_candidates(*train,cut,free,seen,old=pool)
 events=make_events(pool,*train); ids,fit=choose(pool,events,cut,t.iloc[:train_end])
 # Freeze selection before opening forward outcomes.
 OUT.mkdir(parents=True,exist_ok=True)
 frozen=dict(fold=a.fold,cut=cut,selected=ids,registry=list(pool.values()),first=first,second=second,initial=initial,fit=fit)
 (OUT/'frozen.json').write_text(json.dumps(frozen,indent=2))
 events=make_events({cid:pool[cid] for cid in ids},features,names,t.iloc[:end],states,o,c)
 ix,moves=replay(ids,events,train_end,end); m=metrics(moves); d=daily(t,train_end,end)
 np.save(OUT/'forward-moves.npy',moves)
 result=dict(fold=a.fold,fit_end=str(t.iloc[fit_end-1]),train_end=str(t.iloc[train_end-1]),forward_first=str(t.iloc[train_end]),forward_last=str(t.iloc[end-1]),expiries=list(range(1,61)),feature_count=len(names),new_features=len(extra),first=first,second=second,selected=len(ids),forward_metrics=m,forward_days=d,trades_per_weekday=len(ix)/max(1,d),passed=passes(m,50),target_met=len(ix)/max(1,d)>=15,holdout_read=False,production_changes=False,orders_enabled=False,limitations=['historical archive previously studied; nested windows are development diagnostics, not untouched live validation','fixed UTC time bands, not exchange-local DST sessions','bounded top-eight rankings and greedy portfolio search','broker expiry support not verified'])
 (OUT/'summary.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result),flush=True)

if __name__=='__main__': main()
