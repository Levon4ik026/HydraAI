"""Atlas V3: training-ranked cross-family intersections; historical only."""
import json, hashlib
from pathlib import Path
from itertools import combinations
import numpy as np
from market_atlas import HISTORY, classify
from market_atlas_v2 import valid_entries
from stage42 import load
from stage41 import evaluate, gate

def intersections(labels,catalog):
    keys=[k for k in catalog if catalog[k]['kind']!='quality']
    for a,b in combinations(keys,2):
        if catalog[a]['family']!=catalog[b]['family']:
            yield a,b

def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    x,t=load(HISTORY); labels,catalog,eligible=classify(x,t)
    n=len(t); cuts=[0,n//2,3*n//4,n]
    o=x.open.to_numpy(); c=x.close.to_numpy()
    out=Path('research/results/atlas-v3'); out.mkdir(parents=True,exist_ok=True)
    masks={k:labels[k].to_numpy() for k in labels}
    pairs=[]
    for a,b in intersections(labels,catalog):
        ix=np.flatnonzero(masks[a]&masks[b]&eligible.to_numpy())
        if np.searchsorted(ix,cuts[1])>=100: pairs.append((a,b,ix))
    tested=qualified=passed=duplicates=0
    winners=[]
    with (out/'evaluations.jsonl').open('w') as f:
        for k in range(1,61):
            move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
            valid=valid_entries(t,k)
            seen=set()
            for a,b,raw in pairs:
                ix=raw[valid[raw]]
                if np.searchsorted(ix,cuts[1]-k)<100: continue
                digest=hashlib.sha256(ix.tobytes()).digest()
                if digest in seen: duplicates+=1; continue
                seen.add(digest)
                for d in (-1,1):
                    tested+=1
                    train=evaluate(ix,k,move,d,cuts[:2])
                    if not gate(train,0): continue
                    qualified+=1
                    m=evaluate(ix,k,move,d,cuts)
                    ok=all(gate(m,j) for j in range(3))
                    row=dict(labels=[a,b],expiry=k,direction=d,metrics=m,passed_historical=ok)
                    f.write(json.dumps(row)+'\n')
                    if ok: passed+=1; winners.append(row)
            print(json.dumps(dict(expiry=k,tested=tested,qualified=qualified,passed=passed)),flush=True)
    report=dict(pairs=len(pairs),tested=tested,training_qualified=qualified,passed_historical=passed,duplicate_masks_skipped=duplicates,independent_validation=False,orders_enabled=False,production_changes=False,limitations=['historical reuse','cross-family pairs only','training failures counted but not exported','no portfolio validation'])
    (out/'summary.json').write_text(json.dumps(report,indent=2))
    (out/'winners.json').write_text(json.dumps(winners,indent=2))
    print(json.dumps(report),flush=True)
if __name__=='__main__': main()
