"""Expanded historical search; unchanged Stage 37 admission gates."""
import json, sqlite3, hashlib
from pathlib import Path
from itertools import combinations
import numpy as np
import pandas as pd

def stats(a):
 w=int((a>0).sum()); loss=int((a<0).sum()); ties=int((a==0).sum())
 pnl=np.where(a>0,.92,np.where(a<0,-1.,0.))
 eq=np.r_[0,np.cumsum(pnl)]; streak=best=0
 for v in a:
  if v<0: streak+=1; best=max(best,streak)
  elif v>0: streak=0
 return dict(n=len(a),wins=w,losses=loss,ties=ties,wr=w/max(1,len(a)),expectancy=float(pnl.mean()) if len(a) else 0,drawdown=float((np.maximum.accumulate(eq)-eq).max()),loss_streak=best)

def evaluate(ix,k,move,direction,cuts):
 parts=[]
 for a,b in zip(cuts[:-1],cuts[1:]):
  chosen=[]; last=-1
  for i in ix[(ix>=a)&(ix+k<b)]:
   if i>=last: chosen.append(i); last=i+k
  parts.append(direction*move[np.array(chosen,dtype=int)])
 return [[stats(np.sign(p-pip*.0001)) for p in parts] for pip in [0,.5,1,2]]

def gate(m,j):
 return m[0][j]['n'] >= [100,50,50][j] and m[0][j]['wr']>=.57 and m[1][j]['wr']>=.55 and m[2][j]['expectancy']>0

def main():
 report=json.loads(next(Path('context').rglob('stage40-context.json')).read_text())
 with sqlite3.connect(next(Path('registry').rglob('stage39.sqlite'))) as db:
  rows=db.execute('select version,definition,metrics from evaluations').fetchall()
 assert len(rows)==report['unique']
 assert {v for v,_,_ in rows}=={report['source_version']}
 assert report['source_version'].split(':')[0]==hashlib.sha256(Path('research/data/eurusd_research_clean.csv').read_bytes()).hexdigest()
 old={d:json.loads(m) for _,d,m in rows}
 with np.load(next(Path('context').rglob('stage40-context.npz')),allow_pickle=False) as z:
  features=z['features']; names=z['names']; state=z['state']; cuts=z['cuts']; o=z['open']; c=z['close']; valid={k:z['valid'+str(k)] for k in [5,30,60]}
 n=len(c); assert features.shape==(n,len(names))
 assert len(names)==report['feature_count']
 out=Path('research/results'); out.mkdir(exist_ok=True)
 seen=set(old); skipped=0; tested=0; passed=0; qualified=0
 with (out/'stage41-evaluations.jsonl').open('w') as f:
  for k in [5,30,60]:
   move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
   for s in sorted(set(state)):
    base=(state==s)&valid[k]; train=base&(np.arange(n)+k<cuts[1])
    for direction in [-1,1]:
     target=direction*move>=.00015; ranked=[]
     for j,name in enumerate(names):
      v=features[:,j]; finite=np.isfinite(v); sample=v[train&finite]
      if len(sample)<200: continue
      for q in [.1,.2,.3,.7,.8,.9]:
       th=float(np.quantile(sample,q)); side=-1 if q<.5 else 1
       mask=finite&(v<=th if side<0 else v>=th); m=train&mask
       if m.sum()<200: continue
       ranked.append((float(target[m].mean()),str(name),side,th,j))
     ranked.sort(key=lambda z:z[0],reverse=True)
     top=ranked[:24]
     masks=[]
     for _,name,side,th,j in top:
      v=features[:,j]; masks.append(np.isfinite(v)&(v<=th if side<0 else v>=th))
     for pair in [(j,) for j in range(len(top))]+list(combinations(range(len(top)),2)):
      rules=sorted([list(top[j][1:4]) for j in pair])
      if len({r[0] for r in rules})!=len(rules): continue
      definition=json.dumps([k,str(s),direction,rules],sort_keys=True)
      if definition in seen: skipped+=1; continue
      seen.add(definition); mask=base.copy()
      for j in pair: mask &= masks[j]
      metrics=evaluate(np.flatnonzero(mask),k,move,direction,cuts)
      dev=gate(metrics,0) and gate(metrics,1); ok=dev and gate(metrics,2)
      tested+=1; qualified+=int(dev); passed+=int(ok)
      f.write(json.dumps(dict(definition=json.loads(definition),metrics=metrics,status='passed_historical' if ok else 'failed_control' if dev else 'rejected'))+'\n')
 assert tested>0
 result=dict(run=41,tested=tested,qualified=qualified,passed_historical=passed,duplicate_calls_skipped=skipped,prior_registry=len(old),historical_control_reused=True,independent_validation=False,production_changes=False,search_top=24,quantiles=[.1,.2,.3,.7,.8,.9])
 (out/'stage41.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result))
if __name__=='__main__': main()
