"""Research only: frozen registry, training-window diversification, one-position replay."""
import hashlib
import json
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
from frequency_holdout import registry, valid, similarity
from stage41 import stats, gate

OUT=Path('research/results/portfolio-walkforward')
MAX_MEMBERS=20
MAX_REPRESENTATIVES=80
OVERLAP=.8
PIPS=(0,.5,1,2)

def load_pool():
 result={}
 def add(definition,source):
  key=json.dumps(definition,sort_keys=True)
  assert key not in result
  cid=hashlib.sha256(key.encode()).hexdigest()
  result[key]=dict(candidate_id=cid,definition=definition,source=source)
 with sqlite3.connect(next(Path('registry').rglob('stage39.sqlite'))) as db:
  rows=db.execute("select definition from evaluations where status='passed_historical'").fetchall()
 assert len(rows)==51
 for (key,) in rows: add(json.loads(key),'stage39')
 rows=[json.loads(line) for line in next(Path('expanded').rglob('stage41-evaluations.jsonl')).read_text().splitlines()]
 for r in rows:
  if r['status']=='passed_historical': add(r['definition'],'stage41')
 assert len(result)==124
 for key,r in registry().items(): add(r['definition'],'frequency')
 assert len(result)==765
 return sorted(result.values(),key=lambda r:r['candidate_id'])

def replay(candidates,events,a,b):
 # Each candidate supplies all eligible signal times, including signals skipped
 # when simulating that candidate alone. Select by signal time then fixed priority.
 pieces=[]
 for priority,cid in enumerate(candidates):
  ix,k,moves=events[cid]
  start=np.searchsorted(ix,a); end=np.searchsorted(ix,b-k)
  j=ix[start:end]
  if len(j):
   pieces.append((j,np.full(len(j),priority,dtype=np.int32),np.full(len(j),k,dtype=np.int32),moves[start:end]))
 if not pieces: return np.array([],dtype=int),np.array([],dtype=float)
 ix,priority,k,moves=[np.concatenate(v) for v in zip(*pieces)]
 order=np.lexsort((priority,ix))
 ix,k,moves=ix[order],k[order],moves[order]
 chosen=[]; pos=0
 while pos<len(ix):
  chosen.append(pos)
  pos=int(np.searchsorted(ix,ix[pos]+k[pos],side='left'))
 return ix[chosen],moves[chosen]

def metrics(moves):
 return [stats(np.sign(moves-p*.0001)) for p in PIPS]

def passes(m,min_n):
 return m[0]['n']>=min_n and m[0]['wr']>=.57 and m[1]['wr']>=.55 and m[2]['expectancy']>0

def partition_metrics(ids,events,windows):
 return [metrics(replay(ids,events,a,b)[1]) for a,b in windows]

def score(ms,days):
 rates=[m[0]['n']/max(1,d) for m,d in zip(ms,days)]
 return min(rates),min(m[2]['expectancy'] for m in ms),min(m[0]['wr'] for m in ms)

def choose(pool,events,train_end,days_fn):
 # The earlier 75% of each expanding window is fit; later 25% is selection.
 inner=int(train_end*.75)
 windows=[(0,inner),(inner,train_end)]
 days=[days_fn(a,b) for a,b in windows]
 eligible=[]
 for rec in pool:
  cid=rec['candidate_id']
  ms=partition_metrics([cid],events,windows)
  if not all(passes(m,lim) for m,lim in zip(ms,(100,50))): continue
  if rec['source']=='frequency' and any(m[0]['n']/max(1,d)<1 for m,d in zip(ms,days)): continue
  eligible.append((cid,score(ms,days)))
 eligible.sort(key=lambda r:(-r[1][1],-r[1][2],-r[1][0],r[0]))
 # Group by exact signal-time Jaccard against the earliest representative.
 # Only fit+selection signals are visible; no future fold enters grouping.
 representatives=[]; groups={}; sets={}
 for cid,_ in eligible:
  ix,k,_=events[cid]
  s=set(ix[:np.searchsorted(ix,train_end-k)].tolist())
  leader=next((lead for lead in representatives if similarity(s,sets[lead],train_end)[1]>=OVERLAP),None)
  if leader is None:
   representatives.append(cid); sets[cid]=s; groups[cid]=[]
   leader=cid
  groups[leader].append(cid)
 selected=[]; current=(0.,-float('inf'),0.)
 # Greedy, capped search; preserve previous selection order for simultaneous signals.
 for _ in range(MAX_MEMBERS):
  best=None
  for cid in representatives[:MAX_REPRESENTATIVES]:
   if cid in selected: continue
   ms=partition_metrics(selected+[cid],events,windows)
   if not all(passes(m,lim) for m,lim in zip(ms,(100,50))): continue
   value=score(ms,days)
   if value[0]<=current[0]+1e-12: continue
   if best is None or value>best[0]: best=(value,cid)
  if best is None: break
  current,cid=best; selected.append(cid)
 return selected,dict(inner_cut=inner,eligible=len(eligible),groups=len(groups),group_members=groups,representatives_considered=min(len(representatives),MAX_REPRESENTATIVES),training_metrics=partition_metrics(selected,events,windows),training_days=days)

def main():
 history=Path('research/data/eurusd_research_clean.csv')
 report=json.loads(next(Path('context').rglob('stage40-context.json')).read_text())
 assert report['source_version'].split(':')[0]==hashlib.sha256(history.read_bytes()).hexdigest()
 pool=load_pool()
 t=pd.to_datetime(pd.read_csv(history,usecols=[0]).iloc[:,0],utc=True)
 assert t.max()==pd.Timestamp('2026-11-05T16:08:00Z')
 with np.load(next(Path('context').rglob('stage40-context.npz')),allow_pickle=False) as z:
  features=z['features']; names=z['names']; states=z['state']; o=z['open']; c=z['close']
 n=len(t); assert features.shape==(n,len(names))
 lookup={str(name):i for i,name in enumerate(names)}
 valid_masks={k:valid(t,k) for k in {r['definition'][0] for r in pool}}
 events={}
 for rec in pool:
  k,s,d,rules=rec['definition']
  assert 1<=k<=60 and d in (-1,1)
  mask=(states==s)&valid_masks[k]
  for name,side,threshold in rules:
   v=features[:,lookup[name]]
   mask &= np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
  ix=np.flatnonzero(mask)
  events[rec['candidate_id']]=(ix,k,d*(c[ix+k]-o[ix+1]))
 del features
 def days(a,b):
  t0=t.iloc[a:b]
  return int(t0[t0.dt.dayofweek<5].dt.normalize().nunique())
 OUT.mkdir(parents=True,exist_ok=True)
 # Preserve every registry entry; no candidate is admitted by this experiment.
 (OUT/'registry.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in pool))
 folds=[]; all_moves=[]; total_days=0
 boundaries=[int(n*p/10) for p in range(5,11)]
 for a,b in zip(boundaries[:-1],boundaries[1:]):
  ids,fit=choose(pool,events,a,days)
  ix,moves=replay(ids,events,a,b)
  m=metrics(moves); d=days(a,b)
  all_moves.extend(moves.tolist()); total_days+=d
  fold=dict(train_end=str(t.iloc[a-1]),test_first=str(t.iloc[a]),test_last=str(t.iloc[b-1]),selected=ids,fit=fit,test_metrics=m,test_days=d,test_trades_per_weekday=len(ix)/max(1,d),test_pass=passes(m,50))
  folds.append(fold)
  print(json.dumps({k:v for k,v in fold.items() if k!='fit'}),flush=True)
 final_ids,fit=choose(pool,events,n,days)
 result=dict(task='portfolio-walkforward-development',registry_count=len(pool),folds=folds,combined_forward_metrics=metrics(np.asarray(all_moves,dtype=float)),combined_forward_trades_per_weekday=len(all_moves)/max(1,total_days),combined_forward_days=total_days,final_historical_selection=final_ids,final_fit=fit,target_daily=15,target_met=len(all_moves)/max(1,total_days)>=15,holdout_read=False,production_changes=False,orders_enabled=False,independent_validation=False,limitations=['fixed candidate registry originally screened on entire historical archive: forward folds are conditional development diagnostics, not fully nested discovery or independent validation','portfolio priorities and grouping use only each earlier window; no later fold used in selection','greedy search capped at 80 representatives and 20 members, not exhaustive','fold boundary positions are closed by exclusion; no overlapping positions','broker expiry support and actual payout not verified','fresh untouched data required after freezing final selection'])
 (OUT/'summary.json').write_text(json.dumps(result,indent=2))
 print(json.dumps({k:v for k,v in result.items() if k not in ('folds','final_fit','final_historical_selection')}|{'final_members':len(final_ids),'fold_passes':sum(f['test_pass'] for f in folds)}),flush=True)

if __name__=='__main__': main()
