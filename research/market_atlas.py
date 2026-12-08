"""Market atlas v1: causal, descriptive labels only; no outcome-based fitting."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load

HISTORY=Path('research/data/eurusd_research_clean.csv')
OUT=Path('research/results/market-atlas')
VERSION='atlas-v1.0'
WARMUP=240

def completed_context(x,t,k):
    # Timestamp contract: M1 timestamp denotes the candle's opening minute.
    # A higher-timeframe bar is visible only once its final M1 candle has closed.
    bucket=t.dt.floor(f'{k}min')
    z=x[['open','high','low','close']].copy()
    z['bucket']=bucket
    z['weekday']=(t.dt.dayofweek<5).astype(int)
    a=z.groupby('bucket',sort=True).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),n=('close','size'),weekdays=('weekday','sum'))
    complete=(a.n==k)&(a.weekdays==k)
    a=a.loc[complete].copy()
    if a.empty: return np.full(len(t),np.nan)
    continuity=a.index.to_series().diff().eq(pd.Timedelta(minutes=k))
    segment=(~continuity).cumsum()
    scale=(a.high-a.low).groupby(segment).transform(lambda s:s.rolling(4,min_periods=4).mean())
    delta=a.close-a.open.groupby(segment).shift(3)
    v=(delta/scale.replace(0,np.nan)).rename('value')
    right=pd.DataFrame({'available':a.index+pd.Timedelta(minutes=k),'value':v.to_numpy()})
    left=pd.DataFrame({'available':t+pd.Timedelta(minutes=1)})
    aligned=pd.merge_asof(left,right,on='available',direction='backward',tolerance=pd.Timedelta(minutes=k-1))
    return aligned.value.to_numpy()

def classify(x,t):
    assert len(x)==len(t) and t.is_unique and t.is_monotonic_increasing
    assert t.dt.second.eq(0).all() and t.dt.microsecond.eq(0).all()
    # Do not silently use synthetic weekend flat candles or bridge missing minutes.
    weekday=t.dt.dayofweek<5
    gap=t.diff().ne(pd.Timedelta(minutes=1))
    segment=(gap|weekday.ne(weekday.shift())).cumsum()
    age=segment.groupby(segment).cumcount()+1
    o,h,l,c=[x[k].astype(float) for k in ('open','high','low','close')]
    span=h-l
    def roll(s,n,method): return s.groupby(segment).transform(lambda q:getattr(q.rolling(n,min_periods=n),method)())
    def lag(s,n=1): return s.groupby(segment).shift(n)
    atr=roll(span,60,'mean').replace(0,np.nan)
    vol=roll(span,15,'mean')/roll(span,240,'mean').replace(0,np.nan)
    move=(c-lag(c,60))/atr
    short=(c-lag(c,10))/atr
    prior=(lag(c,10)-lag(c,60))/atr
    efficiency=(c-lag(c,60)).abs()/roll((c-lag(c)).abs(),60,'sum').replace(0,np.nan)
    prevhi=roll(lag(h),60,'max'); prevlo=roll(lag(l),60,'min')
    width=(prevhi-prevlo)/atr
    oldwidth=lag(width,15)
    loc=(c-prevlo)/(prevhi-prevlo).replace(0,np.nan)
    body=(c-o)/atr
    upper=(h-np.maximum(o,c))/atr
    lower=(np.minimum(o,c)-l)/atr
    eligible=weekday&(age>=WARMUP+1)&atr.notna()&vol.notna()&move.notna()&efficiency.notna()&loc.notna()&oldwidth.notna()
    labels={}; catalog={}
    def add(key,family,description,mask,kind='event',quality=True):
        assert key not in labels
        mask=pd.Series(mask,index=x.index).fillna(False).astype(bool)
        labels[key]=(mask&eligible if quality else mask).to_numpy()
        catalog[key]=dict(family=family,kind=kind,definition=description)
    add('unknown','quality','Weekday but insufficient contiguous history, zero range or undefined context',weekday&~eligible,'quality',False)
    add('closed_weekend','quality','UTC Saturday or Sunday; excluded from trading research',~weekday,'quality',False)
    add('trend_up_strong','trend','60m move >= 4 ATR and efficiency >= .35',(move>=4)&(efficiency>=.35),'regime')
    add('trend_down_strong','trend','60m move <= -4 ATR and efficiency >= .35',(move<=-4)&(efficiency>=.35),'regime')
    add('trend_up_weak','trend','60m move > 2 ATR, not strong',(move>2)&~((move>=4)&(efficiency>=.35)),'regime')
    add('trend_down_weak','trend','60m move < -2 ATR, not strong',(move<-2)&~((move<=-4)&(efficiency>=.35)),'regime')
    add('trend_neutral','trend','Absolute 60m move <= 2 ATR',move.abs()<=2,'regime')
    for key,desc,m in [('low','Ratio < .7',vol<.7),('normal','.7 <= ratio < 1.3',(vol>=.7)&(vol<1.3)),('high','1.3 <= ratio < 2',(vol>=1.3)&(vol<2)),('extreme','Ratio >= 2',vol>=2)]:
        add('vol_'+key,'volatility','15m/240m mean range: '+desc,m,'regime')
    add('range_narrow','range','Prior 60m range < 6 ATR',width<6,'regime')
    add('range_medium','range','Prior 60m range 6 to < 14 ATR',(width>=6)&(width<14),'regime')
    add('range_wide','range','Prior 60m range >= 14 ATR',width>=14,'regime')
    add('noise_high','noise','60m directional efficiency < .15',efficiency<.15,'regime')
    add('noise_mixed','noise','60m efficiency .15 to < .35',(efficiency>=.15)&(efficiency<.35),'regime')
    add('noise_directional','noise','60m efficiency >= .35',efficiency>=.35,'regime')
    add('range_contracting','compression','Prior range <= 75% of its value 15m ago',width<=.75*oldwidth)
    add('range_expanding','compression','Prior range >= 125% of its value 15m ago',width>=1.25*oldwidth)
    add('volatility_squeeze','compression','Narrow relative range and volatility ratio < .7',(width<6)&(vol<.7))
    add('volatility_release','compression','15m/240m ratio crosses above 1.3 from below .7 in past 15m',(vol>=1.3)&(lag(vol,15)<.7)&(lag(vol)<1.3))
    for sign,side in [(1,'up'),(-1,'down')]:
        opp='down' if sign==1 else 'up'
        m=sign*move; sh=sign*short; pr=sign*prior
        add('trend_start_'+side,'transition','60m move crosses signed 2 ATR threshold',(m>2)&(sign*lag(move)<=2))
        add('trend_end_'+side,'transition','60m move crosses back below signed 2 ATR threshold',(m<=2)&(sign*lag(move)>2))
        add('trend_accelerating_'+side,'trend','Existing signed trend and 10m signed move > 2 ATR',(m>2)&(sh>2))
        add('trend_decelerating_'+side,'trend','Existing signed trend and last 10m move <= 0',(m>2)&(sh<=0))
        add('pullback_shallow_'+side,'correction','Prior 50m signed move > 3 ATR; opposite 10m retracement <= 33%',(pr>3)&(sh<0)&(-sh<=pr/3))
        add('pullback_deep_'+side,'correction','Prior 50m signed move > 3 ATR; opposite retracement > 33% but < 100%',(pr>3)&(-sh>pr/3)&(-sh<pr))
        add('pullback_recovery_'+side,'correction','Prior trend intact; last 10m was opposite, now signed 10m move positive',(m>2)&(sign*lag(short)<0)&(sh>0))
        add('impulse_'+side,'impulse','10m signed move >= 3 ATR and current signed body >= 1 ATR',(sh>=3)&(sign*body>=1))
        add('impulse_exhaustion_proxy_'+side,'impulse','Previous signed 10m move >= 3 ATR and current opposite body or rejection wick',(sign*lag(short)>=3)&((sign*body<0)|((upper if sign==1 else lower)>=1)))
        add('reversal_proxy_'+side,'reversal','Prior 50m move opposite >= 3 ATR and last 10m signed move >= 2 ATR',(pr<=-3)&(sh>=2))
        add('large_candle_'+side,'anomaly','Current signed candle body >= 3 ATR',sign*body>=3)
        add('engulfing_'+side,'candle','Opposite previous body; current body encloses previous body',(sign*body>0)&(sign*lag(body)<0)&(np.minimum(o,c)<=lag(np.minimum(o,c)))&(np.maximum(o,c)>=lag(np.maximum(o,c))))
        add('rejection_wick_'+side,'candle','Wick opposing named direction >= 1 ATR and twice body',(lower if sign==1 else upper).ge(1)&((lower if sign==1 else upper)>=2*body.abs()))
        add('consecutive_bodies_'+side,'candle','Three closed bodies in named direction',(sign*body>0)&(sign*lag(body)>0)&(sign*lag(body,2)>0))
        # Breakout / failure is an observation at the current close, never a future label.
        level=prevhi if sign==1 else prevlo
        crossed=(sign*(c-level)>0)&(sign*(lag(c)-level)<=0)
        failed=(sign*((h if sign==1 else l)-level)>0)&(sign*(c-level)<=0)
        add('breakout_observed_'+side,'breakout','Close crosses outside previous 60m extreme',crossed)
        add('failed_breakout_observed_'+side,'breakout','Current wick crosses prior extreme, close returns inside',failed)
        old_level=lag(level)
        add('breakout_held_'+side,'breakout','Previous close beyond its prior extreme; current close holds beyond that same level',lag(crossed).fillna(False)&(sign*(c-old_level)>0))
        add('breakout_return_'+side,'breakout','Previous close broke out; current close returns inside previous breakout level',lag(crossed).fillna(False)&(sign*(c-old_level)<=0))
        add('breakout_retest_'+side,'breakout','Previous breakout; current wick touches old level and close remains beyond',lag(crossed).fillna(False)&(sign*((l if sign==1 else h)-old_level)<=0)&(sign*(c-old_level)>0))
        add('near_level_'+side,'level','Close within 0.5 ATR of prior 60m extreme',(c-level).abs()<=.5*atr)
        add('range_edge_rejection_'+side,'level','Price touches prior extreme and closes back inside',failed&((upper if sign==1 else lower)>=.5))
    add('range_center','level','Close lies in central 30% of prior range',(loc>=.35)&(loc<=.65))
    add('indecision','candle','Body <= .15 ATR and total range >= .6 ATR',(body.abs()<=.15)&(span>=.6*atr))
    add('range_shock','anomaly','Current high-low >= 4 ATR',span>=4*atr)
    add('opening_discontinuity','anomaly','Opening price differs from preceding close by >= 1 ATR',(o-lag(c)).abs()>=atr)
    add('time_gap','quality','Observed timestamp gap over one minute (not a price signal)',gap&weekday,'quality',False)
    hours=t.dt.hour
    for name,lo,hi in [('asia_utc',0,8),('europe_utc',8,16),('america_utc',16,24)]:
        add('session_'+name,'session',f'Fixed UTC hour [{lo},{hi})',(hours>=lo)&(hours<hi),'context')
    # Fixed local-session overlap proxies are not asserted as true exchange hours.
    for name,lo,hi in [('asia_europe_proxy',7,9),('europe_america_proxy',13,17)]:
        add('session_'+name,'session',f'Illustrative UTC overlap [{lo},{hi}); no DST adjustment',(hours>=lo)&(hours<hi),'context')
    mtf=[]
    for k in (1,5,15,30,60):
        v=completed_context(x,t,k)
        mtf.append(v)
        add(f'mtf_{k}_up','multiframe',f'Completed M{k}: four-bar signed movement > 1 mean bar range',v>1,'context')
        add(f'mtf_{k}_down','multiframe',f'Completed M{k}: four-bar signed movement < -1 mean bar range',v<-1,'context')
        add(f'mtf_{k}_neutral','multiframe',f'Completed M{k}: absolute normalized movement <= 1',np.abs(v)<=1,'context')
        add(f'mtf_{k}_unknown','multiframe',f'Completed M{k}: insufficient contiguous complete bars',~np.isfinite(v),'context')
    a=np.vstack(mtf)
    known=np.isfinite(a).all(axis=0)
    add('mtf_aligned_up','multiframe','All five completed timeframes positive beyond +1',known&(a>1).all(axis=0))
    add('mtf_aligned_down','multiframe','All five completed timeframes negative beyond -1',known&(a<-1).all(axis=0))
    add('mtf_conflict','multiframe','At least one completed timeframe up and one down',(a>1).any(axis=0)&(a<-1).any(axis=0))
    add('mtf_incomplete','multiframe','At least one completed timeframe unavailable',~known,'context')
    frame=pd.DataFrame(labels,index=x.index)
    for family in ('trend','volatility','range','noise'):
        core=[k for k,v in catalog.items() if v['family']==family and v['kind']=='regime']
        assert np.array_equal(frame[core].sum(axis=1).to_numpy(),eligible.astype(int).to_numpy()),family
    return frame,catalog,eligible

def summarize(frame,catalog,t,eligible):
    n=len(t); cuts=[0,n//2,3*n//4,n]
    days=t.dt.normalize()
    contiguous=t.diff().eq(pd.Timedelta(minutes=1)).to_numpy()
    rows=[]
    for key,meta in catalog.items():
        m=frame[key].to_numpy()
        starts=m & ~(np.r_[False,m[:-1]]&contiguous)
        ends=m & ~(np.r_[m[1:],False]&np.r_[contiguous[1:],False])
        durations=np.flatnonzero(ends)-np.flatnonzero(starts)+1
        rows.append(dict(id=key,**meta,candles=int(m.sum()),episodes=int(starts.sum()),days=int(days[m].nunique()),median_episode_minutes=float(np.median(durations)) if len(durations) else 0.,max_episode_minutes=int(durations.max()) if len(durations) else 0,split_counts=[int(m[a:b].sum()) for a,b in zip(cuts[:-1],cuts[1:])]))
    families={}
    for family in sorted({v['family'] for v in catalog.values()}):
        keys=[k for k,v in catalog.items() if v['family']==family]
        families[family]=dict(labels=len(keys),observed_labels=sum(bool(frame[k].any()) for k in keys),covered_eligible=int((frame[keys].any(axis=1)&eligible).sum()))
    event_keys=[k for k,v in catalog.items() if v['kind']=='event']
    weekday=t.dt.dayofweek<5
    report=dict(version=VERSION,candles=n,first=str(t.iloc[0]),last=str(t.iloc[-1]),weekday_candles=int(weekday.sum()),weekend_candles=int((~weekday).sum()),eligible_candles=int(eligible.sum()),unknown_weekday_candles=int((weekday&~eligible).sum()),coverage_weekday=float(eligible.sum()/max(1,weekday.sum())),event_coverage=int((frame[event_keys].any(axis=1)&eligible).sum()),labels=len(rows),observed_labels=sum(r['candles']>0 for r in rows),families=families,split_sizes=[b-a for a,b in zip(cuts[:-1],cuts[1:])],split_eligible=[int(eligible.iloc[a:b].sum()) for a,b in zip(cuts[:-1],cuts[1:])],holdout_read=False,strategies_selected=0,orders_enabled=False,production_changes=False,limitations=['v1 descriptive taxonomy not exhaustive; overlapping labels are intentional','thresholds are fixed engineering hypotheses, not optimized or verified profitable','only OHLC and timestamp available; no order-book, tick, news, payout or broker execution context','UTC weekend and time bands are proxies; actual market schedule not verified','candle timestamp assumed opening minute per existing replay contract; live reconciliation still required','initial 240 contiguous weekday minutes and undefined contexts marked unknown','episode counts are descriptive, not independent samples'])
    return rows,report

def main():
    p=argparse.ArgumentParser(); p.add_argument('--out',type=Path,default=OUT); a=p.parse_args()
    x,t=load(HISTORY)
    digest=hashlib.sha256(HISTORY.read_bytes()).hexdigest()
    assert digest=='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
    assert len(x)==486488 and t.max()==pd.Timestamp('2026-11-05T16:08:00Z')
    frame,catalog,eligible=classify(x,t)
    rows,report=summarize(frame,catalog,t,eligible)
    report['history_sha256']=digest
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'catalog.json').write_text(json.dumps(catalog,indent=2))
    (a.out/'summary.json').write_text(json.dumps(report,indent=2))
    pd.DataFrame(rows).to_csv(a.out/'coverage.csv',index=False)
    export=frame.astype('uint8'); export.insert(0,'eligible',eligible.astype('uint8')); export.insert(0,'datetime_utc',t)
    export.to_csv(a.out/'labels.csv.gz',index=False,compression='gzip')
    print(json.dumps(report),flush=True)
    print(json.dumps([dict(id=r['id'],candles=r['candles'],episodes=r['episodes']) for r in rows]),flush=True)

if __name__=='__main__': main()
