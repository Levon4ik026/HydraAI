"""Research-only shadow ledger from completed M1 candles. No broker or orders."""
import argparse, csv, hashlib, json, time
from pathlib import Path
import numpy as np
import pandas as pd
from stage41 import stats
from stage42 import load, feature_context, status, WARMUP

PIPS=[0,.5,1,2]
MIN_DATE=pd.Timestamp('2026-11-05T16:08:00Z')

def merge(paths):
 frames=[]
 for p in paths:
  x,t=load(p); x['datetime_utc']=t; frames.append(x)
 x=pd.concat(frames,ignore_index=True).sort_values('datetime_utc')
 assert x.datetime_utc.min()>MIN_DATE, 'Historical overlap'
 assert x.groupby('datetime_utc')[['open','high','low','close']].nunique().max().max()==1, 'Conflicting duplicate candle'
 x=x.drop_duplicates('datetime_utc').reset_index(drop=True)
 assert x.datetime_utc.diff().dropna().eq(pd.Timedelta(minutes=1)).all(), 'Missing intervals: download missing candles before evaluation'
 assert len(x)>WARMUP+60
 return x

def selected(ix,k,n):
 last=-1
 for i in ix:
  i=int(i)
  if i<WARMUP or i<last: continue
  last=i+k
  yield i, i+k<n

def replay(x,records):
 ns=feature_context(x); t=ns['t']; n=len(x)
 states=ns['state10'].to_numpy(); features=ns['features25']
 o=x.open.to_numpy(); c=x.close.to_numpy()
 ledger=[]; summaries=[]
 for rec in records:
  definition=rec['definition']; k,s,d,rules=definition
  assert k in [5,30,60] and d in [-1,1]
  key=hashlib.sha256(json.dumps(definition,sort_keys=True).encode()).hexdigest()
  # Eligibility uses only current features and known calendar, not future prices.
  mask=(states==s)&(t.dt.dayofweek.to_numpy()<5)&((t+pd.Timedelta(minutes=k)).dt.dayofweek.to_numpy()<5)
  for name,side,threshold in rules:
   assert side in [-1,1] and np.isfinite(threshold)
   v=features[name].to_numpy()
   mask &= np.isfinite(v)&(v<=threshold if side<0 else v>=threshold)
  moves=[]; pending=0
  for i,settled in selected(np.flatnonzero(mask),k,n):
   row=dict(candidate_id=key,signal_utc=t.iloc[i].isoformat(),expiry_minutes=k,direction='CALL' if d==1 else 'PUT',entry_utc=(t.iloc[i]+pd.Timedelta(minutes=1)).isoformat(),expiry_utc=(t.iloc[i]+pd.Timedelta(minutes=k)).isoformat(),state='settled' if settled else 'pending',entry_price=float(o[i+1]) if i+1<n else None,exit_price=float(c[i+k]) if settled else None)
   if settled:
    move=float(d*(c[i+k]-o[i+1])); moves.append(move)
    row['outcomes']=[int(np.sign(move-p*.0001)) for p in PIPS]
   else: pending+=1; row['outcomes']=None
   ledger.append(row)
  m=[stats(np.sign(np.array(moves)-p*.0001)) for p in PIPS]
  summaries.append(dict(candidate_id=key,definition=definition,source_stage=rec['source_stage'],metrics=m,status=status(m),pending=pending))
 return ledger,summaries

def atomic(path,data):
 tmp=path.with_suffix(path.suffix+'.tmp'); tmp.write_text(data,encoding='utf-8'); tmp.replace(path)

def main():
 p=argparse.ArgumentParser()
 p.add_argument('--candles',nargs='+',required=True,type=Path)
 p.add_argument('--manifest',required=True,type=Path)
 p.add_argument('--out',required=True,type=Path)
 p.add_argument('--watch-seconds',type=int,default=0)
 p.add_argument('--verify-baseline',action='store_true')
 a=p.parse_args()
 records=[json.loads(line) for line in a.manifest.read_text().splitlines() if line.strip()]
 assert len(records)==124 and len({json.dumps(r['definition'],sort_keys=True) for r in records})==124
 assert sum(r['source_stage']==39 for r in records)==51
 assert sum(r['source_stage']==41 for r in records)==73
 a.out.mkdir(parents=True,exist_ok=True)
 previous=None
 while True:
  try:
   signature=tuple(hashlib.sha256(p.read_bytes()).hexdigest() for p in a.candles)
   if signature!=previous:
    x=merge(a.candles); ledger,summary=replay(x,records)
    if a.verify_baseline:
     for r,s in zip(records,summary):
      assert r['definition']==s['definition']
      assert r['status']==s['status']
      for expected,actual in zip(r['metrics'],s['metrics']):
       for key in expected:
        assert np.isclose(expected[key],actual[key],rtol=0,atol=1e-12), (r['definition'],key,expected[key],actual[key])
    counts={}
    for s in summary: counts[s['status']]=counts.get(s['status'],0)+1
    atomic(a.out/'shadow-signals.jsonl',''.join(json.dumps(r)+'\n' for r in ledger))
    atomic(a.out/'shadow-candidates.jsonl',''.join(json.dumps(r)+'\n' for r in summary))
    report=dict(candidates=len(records),candles=len(x),first=str(x.datetime_utc.iloc[0]),last=str(x.datetime_utc.iloc[-1]),settled=sum(r['state']=='settled' for r in ledger),pending=sum(r['state']=='pending' for r in ledger),counts=counts,source_sha256=list(signature),baseline_verified=a.verify_baseline,orders_enabled=False,research_only=True,limitations=['batch replay of saved candle data, not live broker fills','requires continuously updated, completed M1 candles without gaps','candidate signals evaluated independently, not portfolio execution'])
    atomic(a.out/'shadow-report.json',json.dumps(report,indent=2)); print(json.dumps(report),flush=True)
    previous=signature
  except Exception as exc:
   if not a.watch_seconds: raise
   print(f'[WAITING FOR VALID INPUT] {type(exc).__name__}: {exc}',flush=True)
  if not a.watch_seconds: break
  time.sleep(max(5,a.watch_seconds))

if __name__=='__main__': main()
