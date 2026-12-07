"""Frequency-oriented discovery on the original historical archive only."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from itertools import combinations
import numpy as np
import pandas as pd
from stage41 import evaluate, gate

MIN_DAILY=1.0
QUANTILES=(.1,.2,.3,.4,.6,.7,.8,.9)
TOP=20

def count_nonoverlap(ix,k):
 last=-1; count=0
 for i in ix:
  if i>=last:
   count+=1; last=i+k
 return count

def classify(m,days):
 rates=[m[0][j]['n']/max(1,days[j]) for j in range(3)]
 dev=all(gate(m,j) and rates[j]>=MIN_DAILY for j in (0,1))
 passed=dev and gate(m,2) and rates[2]>=MIN_DAILY
 return ('passed_historical' if passed else 'failed_control' if dev else 'rejected'),rates

def expiry_range(start,end):
 if not 1<=start<=end<=60: raise ValueError('expiry bounds')
 return [k for k in range(start,end+1) if k not in (5,30,60)]

def valid_expiry(t,k):
 return (((t.shift(-k)-t).dt.total_seconds()==k*60)&(t.dt.dayofweek<5)&(t.shift(-k).dt.dayofweek<5)).to_numpy()

def main():
 p=argparse.ArgumentParser()
 p.add_argument('--start',type=int,required=True)
 p.add_argument('--end',type=int,required=True)
 args=p.parse_args()
 expiries=expiry_range(args.start,args.end)
 assert expiries
 report=json.loads(next(Path('context').rglob('stage40-context.json')).read_text())
 history=Path('research/data/eurusd_research_clean.csv')
 digest=hashlib.sha256(history.read_bytes()).hexdigest()
 assert report['source_version'].split(':')[0]==digest
 with sqlite3.connect(next(Path('registry').rglob('stage39.sqlite'))) as db:
  rows=db.execute('select definition,version from evaluations').fetchall()
 assert len(rows)==report['unique'] and {v for d,v in rows}=={report['source_version']}
 seen={d for d,v in rows}
 prior=json.loads(next(Path('expanded').rglob('stage41.json')).read_text())
 old41=[json.loads(line) for line in next(Path('expanded').rglob('stage41-evaluations.jsonl')).read_text().splitlines()]
 assert len(old41)==prior['tested']
 for rec in old41:
  key=json.dumps(rec['definition'],sort_keys=True)
  assert key not in seen; seen.add(key)
 old_count=len(seen)
 with np.load(next(Path('context').rglob('stage40-context.npz')),allow_pickle=False) as z:
  features=z['features']; names=z['names']; state=z['state']; cuts=z['cuts']; o=z['open']; c=z['close']
 t=pd.to_datetime(pd.read_csv(history,usecols=[0]).iloc[:,0],utc=True)
 n=len(c); assert len(t)==n and features.shape==(n,len(names))
 assert t.max()==pd.Timestamp('2026-11-05T16:08:00Z')
 days=[int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique()) for a,b in zip(cuts[:-1],cuts[1:])]
 out=Path('research/results'); out.mkdir(exist_ok=True)
 counts={}; skipped=0; pruned=0; tested=0; groups={}
 index=np.arange(n)
 with (out/'frequency-evaluations.jsonl').open('w') as f:
  for k in expiries:
   move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
   bucket=groups.setdefault(str(k),dict(tested=0,passed=0))
   valid_k=valid_expiry(t,k)
   for s in sorted(set(state)):
    base=(state==s)&valid_k
    train=base&(index+k<cuts[1])
    ti=np.flatnonzero(train)
    if len(ti)<max(100,days[0]*MIN_DAILY): continue
    for direction in (-1,1):
     ranked=[]
     for j,name in enumerate(names):
      v=features[ti,j]; finite=np.isfinite(v); sample=v[finite]
      if len(sample)<200: continue
      for q in QUANTILES:
       th=float(np.quantile(sample,q)); side=-1 if q<.5 else 1
       m=finite&(v<=th if side<0 else v>=th)
       ix=ti[m]
       if len(ix)<max(200,days[0]*MIN_DAILY): continue
       frequency=count_nonoverlap(ix,k)/days[0]
       if frequency<MIN_DAILY: continue
       quality=float((direction*move[ix]>=.00015).mean())
       ranked.append((quality,frequency,str(name),side,th,j))
     # Two training-only rankings: strength and frequency-weighted strength.
     strong=sorted(ranked,key=lambda z:z[0],reverse=True)[:TOP]
     frequent=sorted(ranked,key=lambda z:z[0]*np.log1p(z[1]),reverse=True)[:TOP]
     top=list(dict.fromkeys(strong+frequent))
     masks=[]
     for _,_,name,side,th,j in top:
      v=features[:,j]; masks.append(np.isfinite(v)&(v<=th if side<0 else v>=th))
     for pair in [(j,) for j in range(len(top))]+list(combinations(range(len(top)),2)):
      rules=sorted([list(top[j][2:5]) for j in pair])
      if len({r[0] for r in rules})!=len(rules): continue
      key=json.dumps([k,str(s),direction,rules],sort_keys=True)
      if key in seen: skipped+=1; continue
      seen.add(key)
      mask=base.copy()
      for j in pair: mask &= masks[j]
      ix=np.flatnonzero(mask)
      # A candidate with too few possible signals cannot pass the unchanged gates.
      tr=ix[ix+k<cuts[1]]
      if count_nonoverlap(tr,k)<max(100,days[0]*MIN_DAILY): pruned+=1; continue
      metrics=evaluate(ix,k,move,direction,cuts)
      verdict,rates=classify(metrics,days)
      tested+=1; bucket['tested']+=1
      bucket['passed']+=int(verdict=='passed_historical')
      counts[verdict]=counts.get(verdict,0)+1
      f.write(json.dumps(dict(definition=json.loads(key),metrics=metrics,trades_per_weekday=rates,status=verdict))+'\n')
 assert sum(counts.values())==tested and set(groups)=={str(k) for k in expiries}
 result=dict(task='frequency-expansion',expiries=expiries,historical_sha256=digest,history_last=str(t.max()),prior_definitions=old_count,duplicate_skips=skipped,training_frequency_pruned=pruned,tested=tested,counts=counts,by_expiry=groups,weekdays=days,min_trades_per_weekday=MIN_DAILY,quantiles=QUANTILES,top_per_ranking=TOP,original_gates_unchanged=True,independent_validation=False,holdout_read=False,production_changes=False,limitations=['historical control reused','expiries are research-only until broker support is verified','frequency is per candidate, not executable portfolio throughput','new candidates require future untouched data'])
 (out/'frequency-discovery.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result),flush=True)

if __name__=='__main__': main()
