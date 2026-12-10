"""MC2: one state, flat_medium. Fixed rival range concepts; historical only."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas import classify
from market_atlas_v2 import valid_entries
from market_coverage_mc1 import primary,strict
from strategy_library_sl2 import collect as batch2,EXPECTED
from strategy_library_sl3 import collect as batch3
from strategy_library_sl4 import metrics

OUT=Path('research/results/market-coverage-mc2')
STATE='flat_medium'
# Specific existing range concepts, not a sweep across unrelated strategies.
EXISTING={'FX03':'round-level rejection proxy','FX14':'Bollinger band reentry','FX19':'ConnorsRSI reentry','FX24':'rectangle rejection'}
# Each new concept has exactly one fixed rule, no indicator-parameter tuning.
NEW={
 'R01':'Prior 60m range outer 20%; touch edge zone and close inward with rejection wick >= body',
 'R02':'Prior 60m range sweep; close back inside, fade swept side',
 'R03':'Prior 60m range outer 20%; RSI(14) crosses back through 30/70',
 'R04':'Prior 20m Bollinger bands (2 std) reentry with close still in corresponding outer quarter of prior 60m range',
 'R05':'Prior 60m outer 20%; three consecutive outward closes followed by inward candle closing past previous candle midpoint',
 'R06':'Prior 60m outer 20%; two confirmed touches of same frozen boundary in preceding 15 bars, then inward close across edge-zone threshold',
 'R07':'Prior 60m outer 20%; standardized deviation from 20m mean crosses inward through +/-1.5 standard deviations',
 'R08':'Prior 60m outer 20%; stochastic(14) %K crosses inward through 20/80',
}
def first(m):
    return m.fillna(False)&~m.shift(fill_value=False).fillna(False)
def upcross(s,level):
    return (s>level)&(s.shift()<=level.shift() if isinstance(level,pd.Series) else s.shift()<=level)
def downcross(s,level):
    return (s<level)&(s.shift()>=level.shift() if isinstance(level,pd.Series) else s.shift()>=level)
def range_rules(a):
    o,h,l,c=(a[k].astype(float) for k in ('open','high','low','close'))
    hi=h.shift().rolling(60,min_periods=60).max()
    lo=l.shift().rolling(60,min_periods=60).min()
    w=(hi-lo).replace(0,np.nan);loc=(c-lo)/w
    bottom=lo+.2*w;top=hi-.2*w
    body=(c-o).abs();lower=np.minimum(o,c)-l;upper=h-np.maximum(o,c)
    up=c>o;dn=c<o
    d=c.diff()
    gain=d.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    loss=(-d.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rsi=100*gain/(gain+loss).replace(0,np.nan)
    mean=c.rolling(20).mean();sd=c.rolling(20).std(ddof=0).replace(0,np.nan)
    z=(c-mean)/sd;bblo=mean-2*sd;bbhi=mean+2*sd
    midpoint=(h.shift()+l.shift())/2
    # Freeze level at the beginning of 15-bar touch observation, using older bars only.
    old_hi=hi.shift(15);old_lo=lo.shift(15);old_w=(old_hi-old_lo).replace(0,np.nan)
    # A prior touch against that fixed level is known at each signal; count separate episodes.
    hv=h.to_numpy();lv=l.to_numpy()
    touches_low=np.zeros(len(a),dtype=int);touches_high=np.zeros(len(a),dtype=int)
    ol=old_lo.to_numpy();oh=old_hi.to_numpy();ow=old_w.to_numpy()
    for i in range(75,len(a)):
        if not np.isfinite(ow[i]) or ow[i]<=0:continue
        low=lv[i-15:i]<=ol[i]+.1*ow[i]
        high=hv[i-15:i]>=oh[i]-.1*ow[i]
        touches_low[i]=np.sum(low&~np.r_[False,low[:-1]])
        touches_high[i]=np.sum(high&~np.r_[False,high[:-1]])
    sk=100*(c-l.rolling(14).min())/(h.rolling(14).max()-l.rolling(14).min()).replace(0,np.nan)
    near_low=loc.between(0,.25);near_high=loc.between(.75,1)
    pairs={
      'R01':(first((l<=bottom)&near_low&up&(lower>=body)),first((h>=top)&near_high&dn&(upper>=body))),
      'R02':(first((l<lo)&(c>lo)&near_low),first((h>hi)&(c<hi)&near_high)),
      'R03':(upcross(rsi,30)&near_low,downcross(rsi,70)&near_high),
      'R04':(upcross(c,bblo)&near_low,downcross(c,bbhi)&near_high),
      'R05':((d.shift()<0)&(d.shift(2)<0)&(d.shift(3)<0)&up&(c>midpoint)&near_low,
             (d.shift()>0)&(d.shift(2)>0)&(d.shift(3)>0)&dn&(c<midpoint)&near_high),
      'R06':((touches_low>=2)&upcross(c,old_lo+.2*old_w)&near_low,
             (touches_high>=2)&downcross(c,old_hi-.2*old_w)&near_high),
      'R07':(upcross(z,-1.5)&near_low,downcross(z,1.5)&near_high),
      'R08':(upcross(sk,20)&near_low,downcross(sk,80)&near_high),
    }
    return {k:np.where(u.fillna(False)&~v.fillna(False),1,np.where(v.fillna(False)&~u.fillna(False),-1,0)) for k,(u,v) in pairs.items()}
def restrict(s,state):
    return s[state[s[:,0]]==STATE]
def nominate(trials):
    enough=[(h,m) for h,m in trials if m['metrics']['0']['n']>=100]
    if not enough:return None
    # A strict qualified candidate outranks all diagnostics. Within group, use
    # worst of 1/2 pip EV, then count, then shortest horizon. Training only.
    def key(z):
        h,m=z;q=m['metrics']
        return (strict(q,100),min(q['1']['expectancy'],q['2']['expectancy']),q['0']['n'],-h)
    return max(enough,key=key)
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    labels,_,eligible=classify(x,t);state=primary(labels,eligible.to_numpy())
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
            v=restrict(s,state);filtered[key]=v
            assert np.all(state[v[:,0]]==STATE)
            trials=[]
            for h in range(1,61):
                m=metrics(v,h,0,cuts[1],valid[h],o,c,days[0])
                trials.append((h,m));f.write(json.dumps(dict(id=key,expiry=h,training=m))+'\n')
            selected=nominate(trials)
            row=dict(id=key,rule=(EXISTING|NEW)[key],raw_signals=len(s),state_signals=len(v),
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
        row['historical_screen']=row['training_qualified'] and all(strict(m['metrics'],50) for m in row['splits'][1:])
    report=dict(mode='market-coverage-mc2',state=STATE,state_minutes=[int((state[a:b]==STATE).sum()) for a,b in bounds],
       strategy_count=len(records),training_trials=60*len(records),training_qualified=[r['id'] for r in qualified],
       champion=champion['id'] if champion else None,historical_covered=bool(champion and champion['historical_screen']),
       results=records,independent_validation=False,orders_enabled=False,production_changes=False,
       limitations=['fixed MC1 primary state hierarchy at signal close; adjacent breakout states excluded even if range preceded event','R01-R08 are predeclared research adaptations of familiar range concepts, not verified original published systems','R06 two touches use a frozen historical boundary; R01-R08 share price inputs, not independent','historical archive previously reused; no independent admission','one position per candidate replay; not an integrated portfolio','no registry reranking or modification; V8/V15 unchanged','100/50/50 trades and 70 percent WR in each split, old stress gates preserved','only one training champion; no champion if training gates fail'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
