"""Repeat MC2 using layered state rather than mutually exclusive event priority."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas import classify
from market_atlas_v2 import valid_entries
from market_coverage_mc1 import primary,strict
from market_coverage_mc2 import STATE,EXISTING,NEW,range_rules,restrict,nominate
from strategy_library_sl2 import collect as batch2,EXPECTED
from strategy_library_sl3 import collect as batch3
from strategy_library_sl4 import metrics
from market_state_engine_v2 import layers,restrict_layer
OUT=Path('research/results/market-state-engine-v2')
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    labels,catalog,eligible=classify(x,t)
    state=primary(labels,eligible.to_numpy())
    engine=layers(x,t,labels,catalog,eligible)
    flat=engine['flat_medium']
    assert int(np.sum(state==STATE))==48851
    seg=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum().to_numpy()
    sources={**batch2(x,t),**batch3(x,t)}
    signals={k:sources[k] for k in EXISTING}
    # Exact state at completed signal close, not simply the prior bar.
    raw={k:[] for k in NEW}
    for _,a in x.groupby(seg):
        if len(a)<75:continue
        for key,d in range_rules(a).items():
            ix=np.flatnonzero(d)
            raw[key].extend(zip(a.index.to_numpy()[ix],d[ix]))
    for key,v in raw.items():signals[key]=np.asarray(v,dtype=int).reshape(-1,2)
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    days=[int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique()) for a,b in bounds]
    valid={h:valid_entries(t,h) for h in range(1,61)}
    OUT.mkdir(parents=True,exist_ok=True)
    records=[];filtered={}
    with (OUT/'training-horizons.jsonl').open('w') as f:
        for key,s in sorted(signals.items()):
            v=restrict_layer(s,flat);filtered[key]=v
            assert np.all(flat[v[:,0]])
            trials=[]
            for h in range(1,61):
                m=metrics(v,h,0,cuts[1],valid[h],o,c,days[0])
                trials.append((h,m));f.write(json.dumps(dict(id=key,expiry=h,training=m))+'\n')
            selected=nominate(trials)
            row=dict(id=key,rule=(EXISTING|NEW)[key],raw_signals=len(s),state_signals=len(v),old_state_signals=int(np.sum(state[s[:,0]]==STATE)),event_counts={k:int(engine['events'][k].to_numpy()[v[:,0]].sum()) for k in ('failed_breakout_observed_up','failed_breakout_observed_down','breakout_observed_up','breakout_observed_down')},
                max_training_trades=max(m['metrics']['0']['n'] for _,m in trials),expiry=None,training_qualified=False)
            if selected:
                h,m=selected
                row.update(expiry=h,training=m,training_qualified=strict(m['metrics'],100))
            records.append(row)
    # Freeze a single state champion before evaluating either later split.
    qualified=[r for r in records if r['training_qualified']]
    champion=max(qualified,key=lambda r:(min(r['training']['metrics']['1']['expectancy'],r['training']['metrics']['2']['expectancy']),r['training']['metrics']['0']['n'],r['id'])) if qualified else None
    # Diagnostics on fixed training-nominated horizons; never pick a replacement
    # from later results. No test on under-sampled horizons.
    for row in records:
        h=row['expiry']
        if h is None:continue
        v=filtered[row['id']]
        row['splits']=[row['training']]+[metrics(v,h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds[1:],days[1:])]
        row['mc2_same_expiry']=[metrics(restrict(signals[row['id']],state),h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds,days)]
        row['historical_screen']=row['training_qualified'] and all(strict(m['metrics'],50) for m in row['splits'][1:])
    report=dict(mode='market-state-engine-v2',state=STATE,state_minutes=[int(flat[a:b].sum()) for a,b in bounds],old_state_minutes=[int((state[a:b]==STATE).sum()) for a,b in bounds],
       layer_counts={k:{str(v):int(np.sum(engine[k]==v)) for v in np.unique(engine[k])} for k in ('regime','width','volatility','position')},
       eligible_minutes=int(engine['eligible'].sum()),
       flat_with_sweep=int((flat & (engine['events']['failed_breakout_observed_up'].to_numpy() | engine['events']['failed_breakout_observed_down'].to_numpy())).sum()),
       strategy_count=len(records),training_trials=60*len(records),training_qualified=[r['id'] for r in qualified],
       champion=champion['id'] if champion else None,historical_covered=bool(champion and champion['historical_screen']),
       results=records,independent_validation=False,orders_enabled=False,production_changes=False,
       limitations=['background uses preceding completed M1 bar; local events and location use current completed bar','neutral trend and medium width are original engineering proxies, not externally validated market labels','phases and events can overlap; no exclusive event hierarchy','same 12 fixed MC2 rule implementations; no parameter tuning','all 60 expiries nominated on training only; strict 70 percent per split and prior stress gates unchanged','historical archive repeatedly reused; no independent admission','V8/V15 preserved, no trading code changes'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
