"""Historical atlas screening, not independent validation."""
import json
import hashlib
import numpy as np
import pandas as pd
from market_atlas import HISTORY, classify
from stage42 import load
from stage41 import evaluate, gate

def valid_entries(t,k):
    n=len(t)
    v=np.zeros(n,dtype=bool)
    segment=(t.diff().ne(pd.Timedelta(minutes=1)) | t.dt.dayofweek.ge(5)).cumsum().to_numpy()
    v[:-k]=(segment[:-k]==segment[k:]) & (t.dt.dayofweek.to_numpy()[:-k]<5)
    return v

def main():
    from pathlib import Path
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    x,t=load(HISTORY)
    labels,catalog,eligible=classify(x,t)
    n=len(t); cuts=[0,n//2,3*n//4,n]
    o=x.open.to_numpy(); c=x.close.to_numpy()
    out=Path('research/results/atlas-v2'); out.mkdir(parents=True,exist_ok=True)
    tested=passed=0
    with (out/'evaluations.jsonl').open('w') as f:
        for k in range(1,61):
            move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
            valid=valid_entries(t,k)&eligible.to_numpy()
            for name,meta in catalog.items():
                if meta['kind']=='quality': continue
                ix=np.flatnonzero(valid&labels[name].to_numpy())
                for d in (-1,1):
                    m=evaluate(ix,k,move,d,cuts)
                    ok=all(gate(m,j) for j in range(3))
                    tested+=1; passed+=int(ok)
                    f.write(json.dumps(dict(label=name,expiry=k,direction=d,metrics=m,passed_historical=ok))+'\n')
    report=dict(tested=tested,passed_historical=passed,independent_validation=False,production_changes=False,orders_enabled=False,cuts=cuts,limitations=['historical archive reused; no independent evidence','single-label entries only; no portfolio evaluation'])
    (out/'summary.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
if __name__=='__main__': main()
