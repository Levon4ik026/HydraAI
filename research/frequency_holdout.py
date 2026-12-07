"""Research-only frozen frequency candidates: holdout, overlap, one-position replay."""
import csv
import hashlib
import itertools
import json
from pathlib import Path
import numpy as np
import pandas as pd
from stage41 import stats, gate
from stage42 import feature_context, status, WARMUP, load
from stage42_shadow import merge, selected

OUT=Path('research/results/frequency-holdout')
PIPS=(0,.5,1,2)
EXPECTED={
 'nov06_28.csv':'c897783d4cfa33b25799fd55be94eec3c881c88e8648ae60621ce89a5b0621fe',
 'EURUSD_M1_STAGE42_NEW.csv':'10aa9a4d0aeb7f8bad01cc08b57f42048756255a69d9e7bce671e1426b6aa326'}
def digest(p):
 return hashlib.sha256(p.read_bytes()).hexdigest()

def registry():
 records={}
 sources=list(Path('frequency').rglob('frequency-evaluations.jsonl'))
 assert len(sources)==7
 expected=0
 for p in sources:
  report=json.loads(p.with_name('frequency-discovery.json').read_text())
  assert report['original_gates_unchanged'] and not report['holdout_read']
  assert report['historical_sha256']==digest(Path('research/data/eurusd_research_clean.csv'))
  count=0; total=0
  for line in p.open():
   r=json.loads(line); total+=1
   if r['status']!='passed_historical': continue
   assert all(gate(r['metrics'],j) for j in range(3))
   assert min(r['trades_per_weekday'])>=1
   key=json.dumps(r['definition'],sort_keys=True)
   assert key not in records
   records[key]=r; count+=1
  assert total==report['tested']
  assert count==report['counts'].get('passed_historical',0)
  expected+=count
 assert expected==len(records)==641
 return records

def valid(t,k):
 return (((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)).to_numpy()

def similarity(a,b,n):
 common=len(a&b); union=len(a|b)
 denom=(len(a)*(n-len(a))*len(b)*(n-len(b)))**.5
 return common,common/union if union else 0.,(n*common-len(a)*len(b))/denom if denom else None

def portfolio(events):
 # Stable priority established solely from historical metrics; never tune on holdout.
 last=-1; chosen=[]
 for row in sorted(events,key=lambda r:(r[0],r[1],r[2])):
  i,priority,key,k,move=row
  if i<last: continue
  chosen.append(row); last=i+k
 return chosen

def main():
 parts=sorted(Path('research/holdout').glob('nov06_28.part*'))
 assert len(parts)==5
 gap=Path('research/holdout/nov06_28.csv')
 gap.write_bytes(b''.join(p.read_bytes() for p in parts))
 latest=Path('research/data/EURUSD_M1_STAGE42_NEW.csv')
 for p in (gap,latest): assert digest(p)==EXPECTED[p.name]
 history,told=load(Path('research/data/eurusd_research_clean.csv'))
 x=merge([gap,latest]); assert x.datetime_utc.min()>told.max()
 assert len(x)==45826
 records=registry()
 # Freeze order using worst historical stressed expectancy, then canonical key.
 order=sorted(records,key=lambda key:(-min(m['expectancy'] for m in records[key]['metrics'][2]),key))
 ns=feature_context(x); t=ns['t']; n=len(x); states=ns['state10'].to_numpy()
 features=ns['features25']; o=x.open.to_numpy(); c=x.close.to_numpy()
 masks={k:valid(t,k) for k in {json.loads(key)[0] for key in records}}
 days=int(t.iloc[WARMUP:][t.iloc[WARMUP:].dt.dayofweek<5].dt.normalize().nunique())
 OUT.mkdir(parents=True,exist_ok=True)
 counts={}; by_expiry={}; events=[]; signal_sets={}; accepted=set(); summaries=[]
 with (OUT/'candidates.jsonl').open('w') as f, (OUT/'trades.csv').open('w',newline='') as tradefile:
  writer=csv.writer(tradefile); writer.writerow(['candidate_id','signal_utc','expiry_minutes','direction','entry','exit','move'])
  for priority,key in enumerate(order):
   k,s,d,rules=json.loads(key); assert 1<=k<=60 and d in (-1,1)
   cid=hashlib.sha256(key.encode()).hexdigest()
   mask=(states==s)&masks[k]
   for name,side,threshold in rules:
    v=features[name].to_numpy(); assert side in (-1,1) and np.isfinite(threshold)
    mask &= np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
   ix=[i for i,settled in selected(np.flatnonzero(mask),k,n) if settled]
   signal_sets[cid]=set(ix)
   a=np.array(ix,dtype=int); moves=d*(c[a+k]-o[a+1])
   m=[stats(np.sign(moves-p*.0001)) for p in PIPS]
   verdict=status(m)
   freq=len(ix)/max(1,days)
   # Keep both the original independent gate and the additional frequency gate.
   if verdict=='passed_independent' and freq<1: verdict='failed_frequency'
   if verdict=='passed_independent': accepted.add(cid)
   counts[verdict]=counts.get(verdict,0)+1
   group=by_expiry.setdefault(str(k),{})
   group[verdict]=group.get(verdict,0)+1
   r=dict(candidate_id=cid,definition=json.loads(key),historical_priority=priority,metrics=m,trades_per_weekday=freq,status=verdict)
   summaries.append(r); f.write(json.dumps(r)+'\n')
   for i,move in zip(ix,moves):
    events.append((i,priority,cid,k,float(move)))
    writer.writerow([cid,t.iloc[i].isoformat(),k,d,float(o[i+1]),float(c[i+k]),float(move)])
 high=0; identical=0; max_jaccard=0.; pairs=0
 with (OUT/'signal-overlap.csv').open('w',newline='') as f:
  w=csv.writer(f); w.writerow(['candidate_a','candidate_b','shared_signals','jaccard','phi'])
  for a,b in itertools.combinations(signal_sets,2):
   common,j,phi=similarity(signal_sets[a],signal_sets[b],n-WARMUP)
   pairs+=1; max_jaccard=max(max_jaccard,j)
   high+=int(j>=.8); identical+=int(j==1)
   if common: w.writerow([a,b,common,j,phi])
 assert pairs==641*640//2 and sum(counts.values())==641
 def summarize_portfolio(label,rows):
  chosen=portfolio(rows)
  move=np.array([r[4] for r in chosen],dtype=float)
  daily={}
  for i,*_ in chosen:
   day=t.iloc[i].strftime('%Y-%m-%d'); daily[day]=daily.get(day,0)+1
  with (OUT/(label+'-portfolio.jsonl')).open('w') as f:
   for i,priority,cid,k,delta in chosen:
    f.write(json.dumps(dict(candidate_id=cid,signal_utc=t.iloc[i].isoformat(),expiry_minutes=k,move=delta))+'\n')
  return dict(input_signals=len(rows),selected=len(chosen),trades_per_weekday=len(chosen)/max(1,days),metrics=[stats(np.sign(move-p*.0001)) for p in PIPS],daily=daily)
 result=dict(task='frequency-holdout',candidates=len(records),counts=counts,by_expiry=by_expiry,raw_candles=n,test_weekdays=days,first=str(t.iloc[0]),last=str(t.iloc[-1]),warmup=WARMUP,history_last=str(told.max()),signals=len(events),max_candidate_trades=max(r['metrics'][0]['n'] for r in summaries),pairs=pairs,pairs_jaccard_ge_08=high,identical_nonempty_signal_pairs=identical,max_jaccard=max_jaccard,all_frozen_portfolio=summarize_portfolio('all-frozen',events),holdout_selected_portfolio=summarize_portfolio('holdout-selected',[r for r in events if r[2] in accepted]),broker_supported_expiries_verified=False,production_changes=False,orders_enabled=False,limitations=['separate data not used in frequency discovery, but aggregate results for earlier candidates on same period were already seen','multiple testing and correlated candidates; passing is not proof of durable edge','holdout-selected portfolio is exploratory, needs fresh validation','all-frozen portfolio uses historical priority only, ignores broker availability and payout changes','per-candidate sample minimum 50; no thresholds refitted'])
 (OUT/'summary.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result),flush=True)

if __name__=='__main__': main()
