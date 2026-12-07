"""Stage 42: frozen historical candidates, strictly later EURUSD candles."""
import hashlib
import json
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
from stage41 import evaluate

DATA=Path('research/data/EURUSD_M1_STAGE42_NEW.csv')
HISTORY=Path('research/data/eurusd_research_clean.csv')
WARMUP=1800
EXPECTED='10aa9a4d0aeb7f8bad01cc08b57f42048756255a69d9e7bce671e1426b6aa326'

def load(path):
 x=pd.read_csv(path)
 assert list(x.columns)==['datetime_utc','open','high','low','close']
 t=pd.to_datetime(x.datetime_utc,utc=True)
 assert t.is_monotonic_increasing and t.is_unique and t.notna().all()
 a=x[['open','high','low','close']].to_numpy(dtype=float)
 assert np.isfinite(a).all() and (a>0).all()
 assert (x.high>=x[['open','low','close']].max(axis=1)).all()
 assert (x.low<=x[['open','high','close']].min(axis=1)).all()
 return x,t

def status(m):
 if m[0]['n']<50: return 'insufficient_sample'
 return 'passed_independent' if m[0]['wr']>=.57 and m[1]['wr']>=.55 and m[2]['expectancy']>0 else 'failed_independent'

def feature_context(x):
 source=Path('research/stage40_context.py').read_text()
 prefix=source.split('# Rebuild only feature context, never execute stages 1–37.')[0]
 original="x=pd.read_csv('research/data/eurusd_research_clean.csv')"
 assert prefix.count(original)==1
 ns={'input_frame':x}
 exec(compile(prefix.replace(original,'x=input_frame'),'stage40_frozen_features','exec'),ns)
 return ns

def main():
 assert hashlib.sha256(DATA.read_bytes()).hexdigest()==EXPECTED
 old,told=load(HISTORY); raw,traw=load(DATA)
 assert traw.min()>told.max(), 'Independent data overlaps historical archive'
 assert traw.diff().dropna().eq(pd.Timedelta(minutes=1)).all()
 # Historical archive uses near-continuous weekday data. Do not trade on closed weekends.
 # Do not bridge the multi-week gap with old feature warmup.
 # Preserve the original feature calendar; valid11 excludes weekend trade endpoints.
 x=raw.copy()
 assert len(x)>WARMUP+60
 ns=feature_context(x)
 n=len(x); t=ns['t']; states=ns['state10'].to_numpy(); features=ns['features25']
 cuts=[WARMUP,n]
 dbpath=next(Path('registry').rglob('stage39.sqlite'))
 with sqlite3.connect(dbpath) as db:
  rows=db.execute("select definition,version from evaluations where status='passed_historical'").fetchall()
  versions={r[0] for r in db.execute('select distinct version from evaluations')}
 assert len(versions)==1
 assert next(iter(versions)).split(':')[0]==hashlib.sha256(HISTORY.read_bytes()).hexdigest()
 candidates={d:39 for d,v in rows}
 prior=json.loads(next(Path('expanded').rglob('stage41.json')).read_text())
 assert prior['passed_historical']==73 and not prior['independent_validation']
 added=0
 for line in next(Path('expanded').rglob('stage41-evaluations.jsonl')).read_text().splitlines():
  r=json.loads(line)
  if r['status']=='passed_historical':
   key=json.dumps(r['definition'],sort_keys=True)
   assert key not in candidates
   candidates[key]=41; added+=1
 assert added==prior['passed_historical'] and candidates
 out=Path('research/results'); out.mkdir(exist_ok=True)
 counts={}; by_stage={}
 c=x.close.to_numpy(); o=x.open.to_numpy()
 with (out/'stage42-evaluations.jsonl').open('w') as f:
  for definition,stage in sorted(candidates.items()):
   k,s,d,rules=json.loads(definition)
   assert k in [5,30,60] and d in [-1,1]
   move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
   mask=(states==s)&ns['valid11'][k].to_numpy()
   for name,side,threshold in rules:
    assert side in [-1,1] and np.isfinite(threshold)
    v=features[name].to_numpy()
    mask &= np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
   ix=np.flatnonzero(mask)
   m=[part[0] for part in evaluate(ix,k,move,d,cuts)]
   verdict=status(m)
   counts[verdict]=counts.get(verdict,0)+1
   bucket=by_stage.setdefault(str(stage),{})
   bucket[verdict]=bucket.get(verdict,0)+1
   f.write(json.dumps(dict(definition=json.loads(definition),source_stage=stage,metrics=m,status=verdict))+'\n')
 assert sum(counts.values())==len(candidates)
 result=dict(run=42,source_sha256=EXPECTED,history_last=str(told.max()),new_first=str(traw.min()),new_last=str(traw.max()),raw_candles=len(raw),weekend_trade_endpoints_excluded=True,weekend_context_candles=int((traw.dt.dayofweek>=5).sum()),warmup_candles=WARMUP,test_start=str(t.iloc[WARMUP]),test_candles=n-WARMUP,candidates=len(candidates),counts=counts,by_stage=by_stage,independent_new_data=True,thresholds_frozen=True,portfolio_eligible=counts.get('passed_independent',0),production_changes=False,limitations=['short observation window','no threshold optimization on independent data','weekend bars retained as feature context, weekend trade endpoints excluded as in stage 40; initial 1800 bars used only for causal warmup','insufficient samples remain unresolved'])
 (out/'stage42.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result))
if __name__=='__main__': main()
