"""Research-only M1 OHLC morphology audit. No synthetic ticks or broker calls."""
import json, hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from market_atlas_shared import prepare
from v7_adaptive_expiry import signal_rows,replay
from market_atlas_v2 import valid_entries
from adaptive_v2 import passes
from stage42 import load

OUT=Path('research/results/ohlc-morphology')
PIP=.0001

def morphology(x):
    o,h,l,c=(x[k].to_numpy(dtype=float) for k in ('open','high','low','close'))
    span=h-l
    safe=np.where(span>0,span,np.nan)
    body=c-o
    atr=pd.Series(span).rolling(60,min_periods=60).mean().to_numpy()
    atr=np.where(atr>0,atr,np.nan)
    delta=pd.Series(c).diff()
    return dict(body=body/safe,close_position=2*(c-l)/safe-1,
        wick_balance=((np.minimum(o,c)-l)-(h-np.maximum(o,c)))/safe,
        range_ratio=span/atr,
        efficiency5=(pd.Series(c).diff(5)/delta.abs().rolling(5).sum().replace(0,np.nan)).to_numpy(),
        efficiency15=(pd.Series(c).diff(15)/delta.abs().rolling(15).sum().replace(0,np.nan)).to_numpy(),
        return3=(pd.Series(c).diff(3).to_numpy()/atr),
        return15=(pd.Series(c).diff(15).to_numpy()/atr))

def signal_features(x,signals):
    i,k,d,rank,count=signals.T
    f=morphology(x)
    return {name:v[i]*(1 if name=='range_ratio' else d) for name,v in f.items()}

def masks(f):
    for name,v in f.items():
        thresholds=(.5,1,1.5,2,3) if name=='range_ratio' else (-.75,-.5,-.25,0,.25,.5,.75)
        for th in thresholds:
            for side in (-1,1):
                yield (name,side,th),np.isfinite(v)&(v<=th if side<0 else v>=th)

def path_ambiguity(x,signals,a,b):
    # At the first bar after a signal, both barriers may be touched.
    # OHLC cannot identify which was touched first; do not resolve a tie synthetically.
    i=signals[:,0]; i=i[(i>=a)&(i+1<b)]
    o=x.open.to_numpy()[i+1];h=x.high.to_numpy()[i+1];l=x.low.to_numpy()[i+1]
    result={}
    for p in (.5,1,2):
        up=h-o>=p*PIP;down=o-l>=p*PIP
        result[str(p)]=dict(n=len(i),both=int((up&down).sum()),up_only=int((up&~down).sum()),down_only=int((down&~up).sum()),neither=int((~up&~down).sum()))
    return result

def inventory(root):
    data=[]
    for p in sorted(Path(root).glob('*.csv')):
        try:
            x,t=load(p)
            gaps=t.diff().dropna().ne(pd.Timedelta(minutes=1))
            data.append(dict(file=p.name,rows=len(x),first=str(t.iloc[0]),last=str(t.iloc[-1]),non_minute_intervals=int(gaps.sum()),sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
        except (ValueError,AssertionError,KeyError,IndexError) as e:
            data.append(dict(file=p.name,error=str(e)))
    return data

def main():
    x,dates,cuts,events,rows,o,c=prepare()
    t=pd.Series(dates);signals=signal_rows(events);original=signals[:,1]
    valid={h:valid_entries(t,h) for h in range(1,61)}
    f=signal_features(x,signals)
    fit=int(cuts[1]*.7)
    bounds=[(0,fit),(fit,cuts[1]),(cuts[1],cuts[2]),(cuts[2],cuts[3])]
    def measure(keep,part):
        return replay(signals,np.where(keep,original,0),*part,valid,o,c,t)
    all_mask=np.ones(len(signals),dtype=bool)
    baseline=[measure(all_mask,p) for p in bounds]
    candidates=list(masks(f))
    # Single conditions and two-condition intersections selected solely on fit.
    ranked=sorted([(r,m,measure(m,bounds[0])) for r,m in candidates],key=lambda z:z[2]['metrics']['1']['expectancy'],reverse=True)
    top=[(r,m) for r,m,v in ranked if v['metrics']['0']['n']>=100][:16]
    pool=[([r],m) for r,m in candidates]
    for j,(r,m) in enumerate(top):
        for s,n in top[j+1:]:
            if r[0]!=s[0]:pool.append(([r,s],m&n))
    pool.append(([],all_mask))
    train=[(r,m,measure(m,bounds[0])) for r,m in pool]
    scenarios=[]
    for target in (5,8,10,15):
        eligible=[z for z in train if z[2]['trades_per_day']>=target and z[2]['metrics']['0']['n']>=100]
        if not eligible:
            scenarios.append(dict(target=target,feasible=False));continue
        qualified=[z for z in eligible if passes(z[2],100)]
        # Freeze fit-ranked shortlist; calibration chooses only from these.
        shortlist=sorted(qualified or eligible,key=lambda z:(z[2]['metrics']['1']['expectancy'],z[2]['metrics']['0']['wr']),reverse=True)[:12]
        cal=[(r,m,v,measure(m,bounds[1])) for r,m,v in shortlist]
        feasible=[z for z in cal if z[3]['trades_per_day']>=target]
        if not feasible:
            scenarios.append(dict(target=target,feasible=False,reason='calibration frequency below target'));continue
        ok=[z for z in feasible if passes(z[3],50)]
        r,m,v,w=max(ok or feasible,key=lambda z:(z[3]['metrics']['1']['expectancy'],z[3]['metrics']['0']['wr']))
        ms=[v,w]+[measure(m,p) for p in bounds[2:]]
        scenarios.append(dict(target=target,rules=r,splits=ms,
            passed_historical=passes(ms[0],100) and all(passes(z,50) for z in ms[1:]),
            goal_met=all(z['trades_per_day']>=target and z['metrics']['0']['wr']>=.70 and passes(z,50) for z in ms)))
    report=dict(mode='ohlc-morphology',baseline=baseline,policies_tested=len(pool),scenarios=scenarios,
        first_bar_ambiguity=[path_ambiguity(x,signals,*p) for p in bounds],data_inventory=inventory('research/data'),
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['OHLC proxies are not observed intrabar tick sequences','V7 registry already selected on historical archive','original V7 direction and expiry unchanged','filters cannot increase raw signal supply','future continuity in original V7 signal eligibility','only repository CSVs audited; no other currency pair results without their data'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report),flush=True)

if __name__=='__main__':main()
