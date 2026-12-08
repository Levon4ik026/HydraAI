"""Atlas V4: audit frozen V3 winners; contiguous expiry plateaus and block-null test.
All decisions use the old archive only. No candidate is admitted to production.
"""
import json, hashlib, csv
from pathlib import Path
from collections import defaultdict
import numpy as np
import pandas as pd
from market_atlas import HISTORY, classify
from market_atlas_v2 import valid_entries
from stage42 import load
from stage41 import evaluate,gate
from portfolio_walkforward import metrics
OUT=Path('research/results/atlas-v4')
PIPS=(0,.5,1,2)
TRIALS=312052
DRAWS=1999
SEED=20261208
def runs(ks):
    result=[]
    for k in sorted(set(ks)):
        if not result or k!=result[-1][-1]+1: result.append([k])
        else: result[-1].append(k)
    return result
def pick_plateau(winners):
    # Pre-existing historical winners only; a plateau is at least 3 adjacent passing expiries.
    groups=defaultdict(list)
    for r in winners: groups[(tuple(sorted(r['labels'])),r['direction'])].append(r)
    result=[]
    for (labels,d),rows in sorted(groups.items()):
        for ks in runs(r['expiry'] for r in rows):
            if len(ks)<3: continue
            k=ks[len(ks)//2]
            result.append(dict(labels=list(labels),direction=d,expiries=ks,expiry=k))
    return groups,result
def thin(ix,k,a,b):
    ix=ix[(ix>=a)&(ix+k<b)]
    chosen=[]; j=0
    while j<len(ix):
        i=int(ix[j]); chosen.append(i)
        j=int(np.searchsorted(ix,i+k))
    return np.array(chosen,dtype=int)
def pnl(z):
    return np.where(z>0,.92,np.where(z<0,-1.,0.))
def daily_blocks(ix,move,t):
    # Blocks contain all outcomes on one UTC signal day; include zero-event weekdays.
    dates=t.dt.normalize()
    days=pd.Index(dates[t.dt.dayofweek<5].unique())
    block=pd.Series(pnl(np.sign(move-.0001)),index=dates.iloc[ix].to_numpy()).groupby(level=0).sum()
    return block.reindex(days,fill_value=0.).to_numpy(dtype=float)
def null_test(block,seed,draws=DRAWS):
    # Sign flip of weekly blocks, preserving within-week dependence.
    # This is a sensitivity diagnostic under symmetry, not proof of market edge.
    rng=np.random.default_rng(seed)
    sums=np.array([block[i:i+5].sum() for i in range(0,len(block),5)])
    observed=float(sums.sum())
    if not len(sums): return 1.
    null=(rng.choice([-1.,1.],size=(draws,len(sums)))*sums).sum(axis=1)
    return float((1+np.count_nonzero(null>=observed))/(draws+1))
def main():
    report=json.loads(next(Path('atlas-v3').rglob('summary.json')).read_text())
    winners=json.loads(next(Path('atlas-v3').rglob('winners.json')).read_text())
    assert report['tested']==TRIALS and report['passed_historical']==len(winners)==360
    assert all(r['passed_historical'] and all(gate(r['metrics'],j) for j in range(3)) for r in winners)
    digest=hashlib.sha256(HISTORY.read_bytes()).hexdigest()
    assert digest=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    x,t=load(HISTORY); labels,catalog,eligible=classify(x,t)
    n=len(t); cuts=[0,n//2,3*n//4,n]
    o=x.open.to_numpy(); c=x.close.to_numpy()
    groups,plateaus=pick_plateau(winners)
    OUT.mkdir(parents=True,exist_ok=True)
    by_label=defaultdict(list)
    for r in winners:
        for key in r['labels']: by_label[key].append(r)
    coverage=[]
    for key,meta in catalog.items():
        if meta['kind']=='quality': continue
        rows=by_label[key]
        coverage.append(dict(label=key,family=meta['family'],candles=int(labels[key].sum()),winning_rules=len(rows),passing_expiries=sorted({r['expiry'] for r in rows}),status='historical_only' if rows else 'no_v3_winner'))
    (OUT/'situation-map.json').write_text(json.dumps(coverage,indent=2))
    valid={k:valid_entries(t,k) for k in range(1,61)}
    maps=[]; audited=[]
    # Map every expiry for each winning label pair/direction, not just winning peaks.
    for (keys,d),rows in sorted(groups.items()):
        mask=eligible.to_numpy().copy()
        for key in keys: mask &= labels[key].to_numpy()
        raw=np.flatnonzero(mask)
        curve=[]
        for k in range(1,61):
            ix=raw[valid[k][raw]]
            move=np.full(n,np.nan); move[:-k]=c[k:]-o[1:n-k+1]
            m=evaluate(ix,k,move,d,cuts)
            curve.append(dict(expiry=k,metrics=m,passed=all(gate(m,j) for j in range(3))))
        maps.append(dict(labels=keys,direction=d,curve=curve))
    (OUT/'expiry-maps.json').write_text(json.dumps(maps))
    for j,r in enumerate(plateaus):
        k=r['expiry']; d=r['direction']
        mask=eligible.to_numpy()&valid[k]
        for key in r['labels']: mask &= labels[key].to_numpy()
        ix=thin(np.flatnonzero(mask),k,cuts[2],cuts[3])
        move=d*(c[ix+k]-o[ix+1])
        block=daily_blocks(ix,move,t)
        # Keep only dates in historical control window (zero days outside are irrelevant).
        days=pd.Index(t.dt.normalize()[t.dt.dayofweek<5].unique())
        block=block[(days>=t.iloc[cuts[2]].normalize())&(days<=t.iloc[-1].normalize())]
        p=null_test(block,SEED+j)
        audited.append(dict(**r,control_metrics=metrics(move),weekly_sign_flip_p=p,bonferroni_upper_bound=min(1.,p*TRIALS),significant_after_search=p*TRIALS<=.05,diagnostic_only=True))
    (OUT/'plateaus.json').write_text(json.dumps(audited,indent=2))
    result=dict(task='atlas-v4-audit',v3_winners=len(winners),distinct_label_direction_groups=len(groups),expiry_plateaus_ge3=len(plateaus),plateau_representatives=len(audited),labels_with_winners=sum(bool(r['winning_rules']) for r in coverage),labels_without_winners=sum(not r['winning_rules'] for r in coverage),labels_observed_without_winners=sum(r['candles']>0 and not r['winning_rules'] for r in coverage),maps=len(maps),historical_sign_flip_unadjusted_p_le_05=sum(r['weekly_sign_flip_p']<=.05 for r in audited),significant_after_search=sum(r['significant_after_search'] for r in audited),null_draws=DRAWS,minimum_resolvable_p=1/(DRAWS+1),trial_count=TRIALS,holdout_read=False,independent_validation=False,production_changes=False,orders_enabled=False,limitations=['V3 winners selected using historical control, so all maps and significance diagnostics are exploratory','weekly sign-flip assumes symmetry; not a matched-market randomization test','1999 draws cannot resolve Bonferroni threshold for 312052 tests; zero confirmed is inconclusive, not proof of no edge','plateau midpoint uses reused historical outcomes, not fresh selection','new untouched observations needed for inferential confirmation','no clustering or broker execution verification in this stage'])
    (OUT/'summary.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result),flush=True)
if __name__=='__main__': main()
