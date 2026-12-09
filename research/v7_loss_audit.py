"""V7 loss audit. Counterfactual upper bounds are not actionable signals."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from market_atlas_shared import prepare,replay
from market_atlas_v2 import valid_entries
from stage41 import stats

OUT=Path('research/results/v7-loss-audit')
DELAYS=(0,1,2,3,5,10)
HORIZONS=tuple(range(1,61))

def signed_move(i,k,d,o,c):
    return d*(c[i+k]-o[i+1])

def alternatives(i,k,d,b,valid,o,c):
    """Retrospective overlapping hypotheses, not causal trade decisions."""
    original=signed_move(i,k,d,o,c)
    flags=dict(delay=False,expiry=False,reverse=False,joint=False)
    for lag in DELAYS:
        j=i+lag
        for h in HORIZONS:
            if j+h>=b or not valid[h][j]: continue
            m=signed_move(j,h,d,o,c)
            flags['delay'] |= lag>0 and h==k and m>0
            flags['expiry'] |= lag==0 and h!=k and m>0
            flags['reverse'] |= lag==0 and h==k and -m>0
            flags['joint'] |= m>0 or -m>0
    return original,flags

def policy(anchors,a,b,valid,o,c,days,lag,horizon,flip):
    busy=-1; moves=[]; censored=0
    for i,k,d,_ in anchors:
        j=i+lag; h=k if horizon==0 else horizon
        if j<busy or j+h>=b: continue
        busy=j+h
        if not valid[h][j]: censored+=1; continue
        moves.append(signed_move(j,h,d*flip,o,c))
    m=np.asarray(moves)
    return dict(trades_per_day=len(m)/max(1,days),censored=censored,metrics={str(p):stats(np.sign(m-p*.0001)) for p in (0,.5,1,2)})

def main():
    x,dates,cuts,events,rows,o,c=prepare()
    ev={i:q for i,r in events.items() if (q:=[v for v in r if v[2]<824])}
    t=pd.Series(dates)
    valid={h:valid_entries(t,h) for h in HORIZONS}
    parts=[]; all_rows=[]
    for a,b in zip(cuts[:-1],cuts[1:]):
        anchors,_=replay(ev,a,b)
        days=int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique())
        parts.append((anchors,a,b,days))
        losses=[z for z in anchors if signed_move(*z[:3],o,c)<0]
        counts={key:0 for key in ('delay','expiry','reverse','joint')}
        patterns={}
        for i,k,d,rank in losses:
            _,flags=alternatives(i,k,d,b,valid,o,c)
            for key,v in flags.items(): counts[key]+=int(v)
            pattern='+'.join(key for key in ('delay','expiry','reverse') if flags[key]) or 'none'
            patterns[pattern]=patterns.get(pattern,0)+1
        all_rows.append(dict(trades=len(anchors),losses=len(losses),recoverable_hindsight=counts,overlapping_patterns=patterns))
    assert [len(z[0]) for z in parts]==[1760,820,726], 'V7 replay differs from reference'
    def evaluate(part,rule):
        anchors,a,b,days=part
        return policy(anchors,a,b,valid,o,c,days,*rule)
    rules=[(lag,h,flip) for lag in DELAYS for h in (0,*HORIZONS) for flip in (1,-1)]
    grid=[(rule,evaluate(parts[0],rule)) for rule in rules]
    scenarios=[]
    for target in (5,8,10):
        feasible=[z for z in grid if z[1]['trades_per_day']>=target]
        if not feasible:
            scenarios.append(dict(target=target,feasible=False));continue
        def gate(m,n):
            q=m['metrics'];return q['0']['n']>=n and q['0']['wr']>=.57 and q['0.5']['wr']>=.55 and q['1']['expectancy']>0 and q['2']['expectancy']>0
        passed=[z for z in feasible if gate(z[1],100)]
        rule,train=max(passed or feasible,key=lambda z:(z[1]['metrics']['1']['expectancy'],z[1]['metrics']['0']['wr']))
        ms=[train]+[evaluate(part,rule) for part in parts[1:]]
        scenarios.append(dict(target=target,rule=dict(delay=rule[0],expiry=rule[1],direction_multiplier=rule[2]),splits=ms,passed_historical=gate(ms[0],100) and all(gate(m,50) for m in ms[1:])))
    report=dict(mode='v7-loss-audit',audit=all_rows,baseline=[evaluate(p,(0,0,1)) for p in parts],rules_tested=len(rules),scenarios=scenarios,independent_validation=False,orders_enabled=False,production_changes=False,limitations=['V7 anchors selected on reused history','hindsight flags overlap; do not identify causal reasons','fixed-delay policies replay original anchors only, not a rescheduled live signal stream','future discontinuities censored','expiry 0 means original expiry'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report),flush=True)

if __name__=='__main__':main()
