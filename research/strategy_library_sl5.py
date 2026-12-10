"""SL5: ordered market episodes, not same-minute context intersection.
Frozen strategy entries; episode rules chosen semantically before replay.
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
from strategy_library_sl4 import context_mask,lag_for,metrics,CONTEXT,contextualize

OUT=Path('research/results/strategy-library-sl5')
# Each stage is an OR of clauses. Stage 1 must precede stage 2 strictly.
# Timing limits in M1 minutes, relative to last fully observed pre-signal bar.
# This is a fixed semantic mapping, not a search over episode configurations.
TREND=('trend_{side}_strong','trend_{side}_weak')
OPPOSITE=('trend_{opp}_strong','trend_{opp}_weak')
CORRECTION=('pullback_shallow_{side}','pullback_deep_{side}','trend_decelerating_{side}')
EXHAUST=('trend_decelerating_{opp}','trend_end_{opp}','impulse_exhaustion_proxy_{opp}')
RANGE=('trend_neutral&noise_high','trend_neutral&noise_mixed')
COMPRESS=('range_contracting','range_narrow','volatility_squeeze')
IMPULSE=('impulse_{side}','trend_accelerating_{side}')
# (earlier stage, later stage, maximum interval between stages, later-stage freshness)
EPISODES={
 'FX01':None,'FX02':None,
 'FX03':(OPPOSITE+RANGE,('near_level_{opp}','range_edge_rejection_{opp}','failed_breakout_observed_{opp}'),120,30),
 'FX04':(COMPRESS+TREND,('near_level_{side}','trend_accelerating_{side}'),120,30),
 'FX05':(RANGE,COMPRESS,120,60),
 'FX06':(RANGE,COMPRESS,120,60),
 'FX07':(RANGE+OPPOSITE,('trend_start_{side}','trend_end_{opp}','trend_{side}_weak'),120,30),
 'FX08':(TREND,CORRECTION,120,30),
 'FX09':(RANGE+OPPOSITE,('trend_start_{side}','trend_end_{opp}','trend_decelerating_{opp}'),120,30),
 'FX10':(TREND,('trend_accelerating_{side}','pullback_recovery_{side}'),120,60),
 'FX11':(TREND,CORRECTION,240,60),
 'FX12':(TREND,CORRECTION,240,120),
 'FX13':(TREND,CORRECTION,240,120),
 'FX14':(RANGE,('near_level_{opp}','range_edge_rejection_{opp}','impulse_{opp}'),120,30),
 'FX15':(RANGE,COMPRESS,240,60),
 'FX16':(RANGE,COMPRESS,120,45),
 'FX17':(COMPRESS+TREND,('range_expanding','volatility_release','trend_accelerating_{side}'),120,30),
 'FX18':(RANGE,('trend_start_{side}','trend_{side}_weak','range_expanding'),120,30),
 'FX19':(RANGE,('near_level_{opp}','impulse_{opp}','range_edge_rejection_{opp}'),120,30),
 'FX20':(OPPOSITE,EXHAUST,240,120),
 'FX21':(OPPOSITE,EXHAUST,240,120),
 'FX22':(IMPULSE,CORRECTION,120,30),
 'FX23':(RANGE,COMPRESS,240,60),
 'FX24':(RANGE,('near_level_{opp}','range_edge_rejection_{opp}'),240,30),
 'FX25':(RANGE,COMPRESS,240,60),
 'FX26':(OPPOSITE,EXHAUST,240,120),
 'FX27':(OPPOSITE,EXHAUST,240,120),
 'FX29':(RANGE+OPPOSITE,('near_level_{opp}','breakout_observed_{opp}','impulse_{opp}'),120,30),
 'FX30':(RANGE+TREND,('trend_start_{side}','trend_accelerating_{side}'),120,30),
}
def latest(mask,segment):
    i=np.arange(len(mask));v=np.maximum.accumulate(np.where(mask,i,-1))
    safe=np.maximum(v,0)
    return np.where((v>=0)&(segment[safe]==segment),v,-1)
def episode_mask(early,late,segment,gap,fresh):
    """At j, a strictly ordered early->late occurrence in the same segment.
    Later stage is allowed to equal j, earlier stage cannot equal later stage.
    """
    ix=np.arange(len(early));prev=latest(early,segment)
    before=np.r_[-1,prev[:-1]]
    safe=np.maximum(before,0)
    valid_late=late&(before>=0)&(segment[safe]==segment)&((ix-before)<=gap)
    last=latest(valid_late,segment)
    return (last>=0)&((ix-last)<=fresh)
def filter_episode(s,key,labels,eligible,segment):
    base=key.split('_')[0];spec=EPISODES[base]
    if spec is None:return s.copy()
    early,late,gap,fresh=spec
    lag=lag_for(key);i=s[:,0];d=s[:,1];j=np.maximum(i-lag,0)
    keep=(i>=lag)&(segment[i]==segment[j])&eligible[j]
    masks=[]
    for direction in (1,-1):
        a=context_mask(labels,early,direction)&eligible
        b=context_mask(labels,late,direction)&eligible
        masks.append(episode_mask(a,b,segment,gap,fresh))
    keep &= np.where(d==1,masks[0][j],masks[1][j])
    return s[keep]
def nominate(trials):
    enough=[(h,m) for h,m in trials if m['metrics']['0']['n']>=100]
    if not enough:return None
    return max(enough,key=lambda z:(gate(z[1],100),z[1]['metrics']['1']['expectancy'],-z[0]))
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    labels,atlas,eligible=classify(x,t);eligible=eligible.to_numpy()
    segment=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum().to_numpy()
    signals={**batch2(x,t),**batch3(x,t)}
    assert set(k.split('_')[0] for k in signals)==set(EPISODES)==set(CONTEXT)
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    days=[int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique()) for a,b in bounds]
    valid={h:valid_entries(t,h) for h in range(1,61)}
    OUT.mkdir(parents=True,exist_ok=True)
    results=[]
    with (OUT/'training-horizons.jsonl').open('w') as f:
        for key,s in sorted(signals.items()):
            base=key.split('_')[0];spec=EPISODES[base]
            filt=filter_episode(s,key,labels,eligible,segment)
            prior=contextualize(s,key,labels,eligible,segment)
            row=dict(id=key,concept=base,episode=spec,context_lag=lag_for(key),raw_signals=len(s),sl4_signals=len(prior),episode_signals=len(filt))
            trials=[];a,b=bounds[0]
            for h in range(1,61):
                m=metrics(filt,h,a,b,valid[h],o,c,days[0])
                trials.append((h,m));f.write(json.dumps(dict(id=key,expiry=h,training=m))+'\n')
            selected=nominate(trials)
            if selected is None:
                row.update(expiry=None,training_qualified=False,passed_historical=False,status='insufficient_training',max_training_trades=max(m['metrics']['0']['n'] for _,m in trials))
            else:
                h,train=selected
                ms=[train]+[metrics(filt,h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds[1:],days[1:])]
                row.update(expiry=h,training_qualified=gate(train,100),passed_historical=gate(train,100) and all(gate(m,50) for m in ms[1:]),status='evaluated_historical',splits=ms,
                    sl4_same_expiry=[metrics(prior,h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds,days)],
                    unfiltered_same_expiry=[metrics(s,h,a,b,valid[h],o,c,dd) for (a,b),dd in zip(bounds,days)])
            results.append(row)
    report=dict(mode='strategy-library-sl5',concepts=len(EPISODES),strategy_variants=len(results),atlas_labels=len(atlas),
        training_trials=len(results)*60,insufficient_training=[r['id'] for r in results if r['expiry'] is None],
        training_qualified=[r['id'] for r in results if r['training_qualified']],passed_historical=[r['id'] for r in results if r['passed_historical']],results=results,
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['fixed two-stage semantic episode proxies, not explicit reconstruction of each geometric pattern formation','strict temporal order, not necessarily causal relationship; overlapping regime labels may persist','episode time limits chosen by researcher before replay, not optimized','clock strategies retain existing timing proxies and are unchanged from SL4','no nominal expiry when all training samples are below 100','historical archive repeatedly reused; no independent admission','V8/V15 preserved, integration deferred until new strategies pass'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
