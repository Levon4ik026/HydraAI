"""SL4: apply existing strategy rules only in preregistered market situations.
No parameter grid; context assignment is semantic and frozen before replay.
"""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas import classify
from market_atlas_v2 import valid_entries
from strategy_library_sl2 import collect as batch2,gate,EXPECTED
from strategy_library_sl3 import collect as batch3
from stage41 import stats
OUT=Path('research/results/strategy-library-sl4')
# Context is taken BEFORE signal bar, except clock strategies whose event is the clock.
# {side} follows the strategy direction; {opp} is the opposite.
# Each tuple: OR of listed contexts. Each string may have AND clauses separated by &.
# No context selection by outcomes.
CONTEXT={
'FX01':('clock fixing window',()),
'FX02':('clock local session window',()),
'FX03':('rejection at level',('trend_neutral','trend_{opp}_weak','trend_{opp}_strong')),
'FX04':('directional level break',('trend_{side}_weak','trend_{side}_strong','range_contracting')),
'FX05':('session range expansion',('range_narrow','range_medium','range_contracting','volatility_squeeze')),
'FX06':('breakout from consolidation',('range_contracting','range_narrow','volatility_squeeze','trend_neutral&range_medium')),
'FX07':('emerging trend',('trend_neutral','trend_{side}_weak','trend_end_{opp}')),
'FX08':('pullback in trend',('trend_{side}_strong&trend_decelerating_{side}','pullback_shallow_{side}','pullback_deep_{side}')),
'FX09':('trend transition',('trend_neutral','trend_{side}_weak','trend_end_{opp}','trend_decelerating_{opp}')),
'FX10':('established directional trend',('trend_{side}_strong','trend_{side}_weak')),
'FX11':('correction in directional trend',('pullback_shallow_{side}','pullback_deep_{side}','trend_{side}_strong&trend_decelerating_{side}')),
'FX12':('correction in directional trend',('pullback_shallow_{side}','pullback_deep_{side}','trend_{side}_strong&trend_decelerating_{side}')),
'FX13':('trend resumption after correction',('pullback_shallow_{side}','pullback_deep_{side}','trend_{side}_strong&trend_decelerating_{side}')),
'FX14':('non-directional range',('trend_neutral&noise_high','trend_neutral&noise_mixed')),
'FX15':('volatility compression',('volatility_squeeze','range_contracting&vol_low')),
'FX16':('narrow range before breakout',('range_narrow','range_contracting','volatility_squeeze')),
'FX17':('range release or trend continuation',('range_contracting','volatility_squeeze','trend_{side}_strong')),
'FX18':('emerging momentum from range',('trend_neutral','trend_{side}_weak')),
'FX19':('non-directional range',('trend_neutral&noise_high','trend_neutral&noise_mixed')),
'FX20':('reversal of preceding opposite trend',('trend_{opp}_strong','trend_{opp}_weak','trend_end_{opp}','trend_decelerating_{opp}')),
'FX21':('reversal of preceding opposite trend',('trend_{opp}_strong','trend_{opp}_weak','trend_end_{opp}','trend_decelerating_{opp}')),
'FX22':('directional impulse followed by correction',('pullback_shallow_{side}','pullback_deep_{side}','trend_{side}_strong')),
'FX23':('range consolidation',('trend_neutral','range_contracting','range_narrow')),
'FX24':('range-bound rejection',('trend_neutral&noise_high','trend_neutral&noise_mixed')),
'FX25':('compression before breakout',('range_contracting','range_narrow','volatility_squeeze')),
'FX26':('opposite trend losing momentum',('trend_decelerating_{opp}','trend_end_{opp}','trend_{opp}_weak')),
'FX27':('opposite trend or correction',('trend_{opp}_strong','trend_{opp}_weak','trend_decelerating_{opp}')),
'FX29':('range or opposite trend rejection',('trend_neutral','trend_{opp}_strong','trend_{opp}_weak')),
'FX30':('emerging or established directional trend',('trend_{side}_strong','trend_{side}_weak','trend_neutral')),
}
def context_mask(labels,clauses,d):
    side='up' if d==1 else 'down';opp='down' if d==1 else 'up'
    if not clauses:return np.ones(len(labels),dtype=bool)
    result=np.zeros(len(labels),dtype=bool)
    for clause in clauses:
        m=np.ones(len(labels),dtype=bool)
        for key in clause.format(side=side,opp=opp).split('&'):
            m &= labels[key].to_numpy(dtype=bool)
        result |= m
    return result
def lag_for(key):
    base=key.split('_')[0]
    return 0 if base in ('FX01','FX02') else 1 if base=='FX05' else 15 if base=='FX16' else 5
def contextualize(s,key,labels,eligible,segment):
    base=key.split('_')[0];_,clauses=CONTEXT[base]
    lag=lag_for(key)
    i=s[:,0];d=s[:,1];j=np.maximum(i-lag,0)
    # Clock effects already have a fixed timing rule, no extra Atlas filter invented.
    if not clauses:return s.copy()
    keep=(i>=lag)&(segment[i]==segment[j])&eligible[j]
    keep &= np.where(d==1,context_mask(labels,clauses,1)[j],context_mask(labels,clauses,-1)[j])
    return s[keep]
def metrics(s,h,a,b,valid,o,c,days):
    ix=s[:,0];sel=s[(ix>=a)&(ix+h<b)]
    chosen=[];busy=-1;censored=0
    for i,d in sel:
        if i<busy:continue
        busy=i+h
        if not valid[i]:censored+=1;continue
        chosen.append(d*(c[i+h]-o[i+1]))
    m=np.asarray(chosen)
    return dict(days=days,trades_per_day=len(m)/max(days,1),censored=censored,
        metrics={str(p):stats(np.sign(m-p*.0001)) for p in (0,.5,1,2)})
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    labels,atlas,eligible=classify(x,t);eligible=eligible.to_numpy()
    segment=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum().to_numpy()
    signals={**batch2(x,t),**batch3(x,t)}
    assert set(k.split('_')[0] for k in signals)==set(CONTEXT)
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    days=[int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique()) for a,b in bounds]
    valid={h:valid_entries(t,h) for h in range(1,61)}
    OUT.mkdir(parents=True,exist_ok=True)
    results=[]
    with (OUT/'training-horizons.jsonl').open('w') as f:
        for key,s in sorted(signals.items()):
            base=key.split('_')[0];name,clauses=CONTEXT[base]
            filtered=contextualize(s,key,labels,eligible,segment)
            a,b=bounds[0];trials=[]
            for h in range(1,61):
                m=metrics(filtered,h,a,b,valid[h],o,c,days[0])
                trials.append((h,m))
                f.write(json.dumps(dict(id=key,expiry=h,training=m))+'\n')
            # Only training data selects the expiry. If no qualifying expiry,
            # report best sufficiently sampled training result for diagnosis only.
            h,train=max(trials,key=lambda z:(gate(z[1],100),z[1]['metrics']['1']['expectancy'] if z[1]['metrics']['0']['n']>=100 else -2,-z[0]))
            ms=[train]+[metrics(filtered,h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds[1:],days[1:])]
            baseline=[metrics(s,h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds,days)]
            row=dict(id=key,concept=base,market_situation=name,context=list(clauses),context_lag=lag_for(key),
                raw_signals=len(s),context_signals=len(filtered),expiry=h,training_qualified=gate(train,100),
                passed_historical=gate(train,100) and all(gate(m,50) for m in ms[1:]),splits=ms,unfiltered_same_expiry=baseline)
            results.append(row)
    report=dict(mode='strategy-library-sl4',concepts=len(CONTEXT),strategy_variants=len(results),atlas_labels=len(atlas),
        training_trials=len(results)*60,training_qualified=[r['id'] for r in results if r['training_qualified']],
        passed_historical=[r['id'] for r in results if r['passed_historical']],results=results,
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['context assignments are fixed semantic Hydra proxies, not proven optimal','clock strategies already restricted by event time; no extra price regime imposed','context sampled before signal bar, may miss slow structural patterns with long formation time','only existing signal rules, no reverse direction or parameter optimization','all 60 expiries selected on training only; one nominated expiry evaluated on later historical splits','historical archive previously reused; no independent admission','V8/V15 portfolio integration deferred until new strategies pass','FX28 unavailable genuine gap provenance'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
