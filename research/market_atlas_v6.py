"""Targeted historical triple search; unchanged admission gates."""
import json, hashlib
from pathlib import Path
from itertools import combinations
import numpy as np
from market_atlas import HISTORY,classify
from market_atlas_v2 import valid_entries
from stage42 import load
from stage41 import evaluate,gate

def triples(catalog,uncovered):
    keys=sorted(k for k in catalog if catalog[k]['kind']!='quality')
    for group in combinations(keys,3):
        if uncovered.intersection(group) and len({catalog[k]['family'] for k in group})==3:
            yield group

def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    coverage=json.loads(next(Path('atlas-v4').rglob('situation-map.json')).read_text())
    uncovered={r['label'] for r in coverage if r['candles']>0 and not r['winning_rules']}
    assert len(uncovered)==73
    x,t=load(HISTORY); labels,catalog,eligible=classify(x,t)
    n=len(x); cuts=[0,n//2,3*n//4,n]; o=x.open.to_numpy(); c=x.close.to_numpy()
    masks={k:labels[k].to_numpy() for k in labels}
    groups=[]; seen=set(); duplicate_groups=0
    for keys in triples(catalog,uncovered):
        ix=np.flatnonzero(eligible.to_numpy() & masks[keys[0]] & masks[keys[1]] & masks[keys[2]])
        if np.searchsorted(ix,cuts[1])<100: continue
        digest=hashlib.sha256(ix.tobytes()).digest()
        if digest in seen: duplicate_groups+=1; continue
        seen.add(digest); groups.append((keys,ix))
    out=Path('research/results/atlas-v6');out.mkdir(parents=True,exist_ok=True)
    tested=qualified=duplicates=0; winners=[]
    with (out/'evaluations.jsonl').open('w') as f:
        for k in range(1,61):
            move=np.full(n,np.nan);move[:-k]=c[k:]-o[1:n-k+1]
            valid=valid_entries(t,k);seen=set()
            for keys,raw in groups:
                ix=raw[valid[raw]]
                if np.searchsorted(ix,cuts[1]-k)<100: continue
                digest=hashlib.sha256(ix.tobytes()).digest()
                if digest in seen: duplicates+=1;continue
                seen.add(digest)
                for d in (-1,1):
                    tested+=1
                    if not gate(evaluate(ix,k,move,d,cuts[:2]),0):continue
                    qualified+=1
                    m=evaluate(ix,k,move,d,cuts)
                    ok=all(gate(m,j) for j in range(3))
                    row=dict(labels=keys,expiry=k,direction=d,metrics=m,passed_historical=ok)
                    f.write(json.dumps(row)+'\n')
                    if ok:winners.append(row)
            print(json.dumps(dict(expiry=k,tested=tested,qualified=qualified,passed=len(winners))),flush=True)
    report=dict(targets=len(uncovered),groups=len(groups),duplicate_groups=duplicate_groups,duplicate_masks=duplicates,tested=tested,training_qualified=qualified,passed_historical=len(winners),new_labels=sorted(uncovered.intersection({k for r in winners for k in r['labels']})),independent_validation=False,orders_enabled=False,production_changes=False,limitations=['historical reuse','cross-family triples only','portfolio overlap not yet measured'])
    (out/'winners.json').write_text(json.dumps(winners))
    (out/'summary.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
if __name__=='__main__':main()
