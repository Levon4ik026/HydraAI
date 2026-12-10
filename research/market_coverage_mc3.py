"""MC3: structural quality of a flat-medium range, followed by a confirmed edge reversal.
Fixed engineering hypotheses, not parameter optimization or independent validation.
"""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas import classify
from market_atlas_v2 import valid_entries
from market_state_engine_v2 import layers
from market_coverage_mc1 import strict
from market_coverage_mc2 import range_rules,nominate
from strategy_library_sl2 import EXPECTED
from strategy_library_sl4 import metrics

OUT=Path('research/results/market-coverage-mc3')
RULES={
 'R01_base':'unchanged wick rejection in prior flat-medium regime',
 'R02_base':'unchanged failed-breakout reclaim in prior flat-medium regime',
 'R01_stable':'wick rejection with stable two-sided prior range',
 'R02_stable':'failed breakout with stable two-sided prior range',
 'R02_balanced':'stable range with four alternating visits and balanced occupancy',
 'R02_quality':'balanced range, directional approach and shallow sweep',
 'R02_confirmed':'quality setup followed by first inward confirmation within 3 closed minutes',
}
def geometry(h,l,c):
    """Only 60 completed candles BEFORE setup; use a fixed reference for all features."""
    assert len(c)==len(h)==len(l)==60
    hi=float(np.max(h));lo=float(np.min(l));w=hi-lo
    if not np.isfinite(w) or w<=0:return None
    stable=(abs(float(np.max(h[:30])-np.max(h[30:])))<=.25*w and
            abs(float(np.min(l[:30])-np.min(l[30:])))<=.25*w)
    loc=(c-lo)/w
    side=np.where(loc<=.25,-1,np.where(loc>=.75,1,0))
    visits=[]
    for v in side:
        if v and (not visits or visits[-1]!=v):visits.append(int(v))
    lower=int(np.sum(loc<=.25));upper=int(np.sum(loc>=.75))
    # Three alternating visits require both edges, one revisited.
    stable=bool(stable and len(visits)>=3)
    balanced=bool(stable and len(visits)>=4 and min(lower,upper)>=3 and min(lower,upper)>=.5*max(lower,upper))
    return dict(hi=hi,lo=lo,width=w,stable=stable,balanced=balanced,
                alternating_visits=len(visits),lower_minutes=lower,upper_minutes=upper)
def approach(c,d,w):
    # Five close-to-close changes ending BEFORE signal.
    assert len(c)==6
    delta=float(c[-1]-c[0]);path=float(np.abs(np.diff(c)).sum())
    return bool(path>0 and -d*delta>=.1*w and -d*delta/path>=.5)
def shallow_sweep(h,l,d,g):
    depth=(g['lo']-l) if d==1 else (h-g['hi'])
    return bool(0<depth<=.15*g['width'])
def confirmation(i,d,g,c,h,l,segment):
    """Emit only at the confirming candle, never at the setup timestamp.
    Stop if price breaches the frozen boundary or moves beyond range midpoint.
    """
    for j in range(i+1,min(i+4,len(c))):
        if segment[j]!=segment[i]:break
        if (d==1 and l[j]<g['lo']) or (d==-1 and h[j]>g['hi']):break
        loc=(c[j]-g['lo'])/g['width']
        if (d==1 and loc>.5) or (d==-1 and loc<.5):break
        if d*(c[j]-c[i])>=.1*g['width']:return j
    return None
def clean(rows):
    by={}
    for i,d in rows:by.setdefault(int(i),set()).add(int(d))
    return np.asarray([(i,next(iter(ds))) for i,ds in sorted(by.items()) if len(ds)==1],dtype=int).reshape(-1,2)
def build(base,h,l,c,segment,flat):
    result={k:[] for k in RULES}
    audit=[]
    for key,s in base.items():
        for i,d in s:
            if not flat[i]:continue
            assert i>=60 and segment[i-60]==segment[i]
            result[key+'_base'].append((i,d))
            g=geometry(h[i-60:i],l[i-60:i],c[i-60:i])
            if g is None:continue
            a=approach(c[i-6:i],d,g['width'])
            shallow=shallow_sweep(h[i],l[i],d,g)
            record=dict(id=key,setup=int(i),direction=int(d),**g,
                        approach=a,shallow_sweep=shallow,confirmation=None)
            if g['stable']:result[key+'_stable'].append((i,d))
            if key=='R02' and g['balanced']:
                result['R02_balanced'].append((i,d))
                if a and shallow:
                    result['R02_quality'].append((i,d))
                    j=confirmation(i,d,g,c,h,l,segment)
                    if j is not None:
                        record['confirmation']=int(j)
                        result['R02_confirmed'].append((j,d))
            audit.append(record)
    return {k:clean(v) for k,v in result.items()},audit
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t)
    o,h,l,c=(x[k].to_numpy() for k in ('open','high','low','close'))
    labels,catalog,eligible=classify(x,t)
    engine=layers(x,t,labels,catalog,eligible);flat=engine['flat_medium']
    assert int(flat.sum())==98315
    segment=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum().to_numpy()
    raw={k:[] for k in ('R01','R02')}
    for _,a in x.groupby(segment):
        if len(a)<75:continue
        rules=range_rules(a)
        for k in raw:
            d=rules[k];ix=np.flatnonzero(d)
            raw[k].extend(zip(a.index.to_numpy()[ix],d[ix]))
    base={k:clean(v) for k,v in raw.items()}
    signals,audit=build(base,h,l,c,segment,flat)
    assert len(signals['R01_base'])==2729 and len(signals['R02_base'])==1712
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    days=[int(t.iloc[a:b][t.iloc[a:b].dt.dayofweek<5].dt.normalize().nunique()) for a,b in bounds]
    valid={k:valid_entries(t,k) for k in range(1,61)}
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'setups.json').write_text(json.dumps(audit,allow_nan=False))
    records=[]
    with (OUT/'training-horizons.jsonl').open('w') as f:
        for key,s in signals.items():
            trials=[]
            for expiry in range(1,61):
                m=metrics(s,expiry,0,cuts[1],valid[expiry],o,c,days[0])
                trials.append((expiry,m))
                f.write(json.dumps(dict(id=key,expiry=expiry,training=m))+'\n')
            selected=nominate(trials)
            row=dict(id=key,rule=RULES[key],signals=len(s),
                     signal_counts=[int(((s[:,0]>=a)&(s[:,0]<b)).sum()) for a,b in bounds],
                     max_training_trades=max(m['metrics']['0']['n'] for _,m in trials),
                     expiry=None,training_qualified=False)
            if selected:
                expiry,m=selected
                row.update(expiry=expiry,training=m,training_qualified=strict(m['metrics'],100))
            records.append(row)
    q=[r for r in records if r['training_qualified']]
    champion=max(q,key=lambda r:(min(r['training']['metrics']['1']['expectancy'],r['training']['metrics']['2']['expectancy']),r['training']['metrics']['0']['n'],r['id'])) if q else None
    for row in records:
        expiry=row['expiry']
        if expiry is None:continue
        s=signals[row['id']]
        row['splits']=[row['training']]+[metrics(s,expiry,a,b,valid[expiry],o,c,dd) for (a,b),dd in zip(bounds[1:],days[1:])]
        baseline=signals[row['id'].split('_')[0]+'_base']
        row['baseline_same_expiry']=[metrics(baseline,expiry,a,b,valid[expiry],o,c,dd) for (a,b),dd in zip(bounds,days)]
        row['historical_screen']=row['training_qualified'] and all(strict(m['metrics'],50) for m in row['splits'][1:])
    report=dict(mode='market-coverage-mc3',state='flat_medium',strategy_count=len(records),
        training_trials=60*len(records),training_qualified=[r['id'] for r in q],
        champion=champion['id'] if champion else None,historical_covered=bool(champion and champion['historical_screen']),
        results=records,independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['fixed structural engineering hypotheses: 60m prior range, .25 width edge zones and half-range stability, >=3 alternating visits, balanced >=4 visits and occupancy ratio >=.5, five-minute approach and shallow sweep <=.15 width','delayed confirmation uses observed bars and enters after confirming close; inherits setup regime for at most 3 minutes','baseline R01/R02 unchanged; no parameter grid except original 1-60m expiry selection','strict historical 70 percent per period and stress/sample gates unchanged','historical archive previously reused; no independent admission','V8/V15 and production unchanged'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
