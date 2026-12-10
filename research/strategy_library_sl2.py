"""SL2 first batch: frozen, documented strategy adaptations, research only."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from stage41 import stats
from market_atlas_v2 import valid_entries

EXPECTED='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
OUT=Path('research/results/strategy-library-sl2')
# No parameter optimization. Expiry choices frozen before historical evaluation.
HORIZONS=(5,15,30,60)
def bars(x,t,k=5):
    bucket=t.dt.floor(f'{k}min')
    z=x[['open','high','low','close']].copy()
    z['bucket']=bucket;z['ix']=np.arange(len(x))
    a=z.groupby('bucket').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),n=('ix','size'),ix=('ix','last'))
    a=a[(a.n==k)&(a.index.dayofweek<5)].copy()
    a['segment']=a.index.to_series().diff().ne(pd.Timedelta(minutes=k)).cumsum()
    return a
def ewm(s,n,wilder=False):
    return s.ewm(alpha=1/n if wilder else 2/(n+1),adjust=False,min_periods=n).mean()
def cross(a,b):
    return (a>b)&(a.shift()<=b.shift() if isinstance(b,pd.Series) else a.shift()<=b)
def first(m):
    return m & ~m.shift(fill_value=False)
def atr(a,n):
    h,l,c=a.high,a.low,a.close
    tr=pd.concat([h-l,(h-c.shift()).abs(),(l-c.shift()).abs()],axis=1).max(axis=1)
    return ewm(tr,n,True)
def rsi(c,n):
    d=c.diff();g=ewm(d.clip(lower=0),n,True);l=ewm(-d.clip(upper=0),n,True)
    return (100*g/(g+l).replace(0,np.nan))
def supertrend(a):
    tr=atr(a,10);mid=(a.high+a.low)/2
    upper=(mid+3*tr).to_numpy();lower=(mid-3*tr).to_numpy();c=a.close.to_numpy()
    state=np.zeros(len(a),dtype=int)
    for i in range(1,len(a)):
        if not np.isfinite(upper[i]):continue
        if not state[i-1]:state[i]=1;continue
        if not (upper[i]<upper[i-1] or c[i-1]>upper[i-1]):upper[i]=upper[i-1]
        if not (lower[i]>lower[i-1] or c[i-1]<lower[i-1]):lower[i]=lower[i-1]
        state[i]=1 if (state[i-1]<0 and c[i]>upper[i]) else -1 if (state[i-1]>0 and c[i]<lower[i]) else state[i-1]
    return pd.Series(state,index=a.index)
def technical(a):
    c,h,l=a.close,a.high,a.low
    hi=h.shift().rolling(20).max();lo=l.shift().rolling(20).min()
    m5,m8,m13,m20,m50=[ewm(c,n) for n in (5,8,13,20,50)]
    r=rsi(c,2);sma=c.rolling(200).mean()
    mean=c.rolling(20).mean();sd=c.rolling(20).std(ddof=0);up=mean+2*sd;dn=mean-2*sd
    bw=(up-dn)/mean
    squeeze=(bw.shift()<=bw.shift().rolling(120).min())
    tr=atr(a,20);ku=m20+2*tr;kd=m20-2*tr
    st=supertrend(a)
    fast=(h.rolling(9).max()+l.rolling(9).min())/2
    slow=(h.rolling(26).max()+l.rolling(26).min())/2
    sa=((fast+slow)/2).shift(26);sb=((h.rolling(52).max()+l.rolling(52).min())/2).shift(26)
    top=pd.concat([sa,sb],axis=1).max(axis=1,skipna=False);bot=pd.concat([sa,sb],axis=1).min(axis=1,skipna=False)
    eff=(c-c.shift(12)).abs()/c.diff().abs().rolling(12).sum().replace(0,np.nan)
    neutral=eff<.15
    # Round-number proxies: 50-pip grid, level chosen from previous close.
    prev=c.shift();step=.005
    above=(np.floor(prev/step)+1)*step;below=(np.ceil(prev/step)-1)*step
    return {
     'FX03':(first((l<=below)&(c>below)),first((h>=above)&(c<above))),
     'FX04':(c>=above,c<=below),
     'FX06':(cross(c,hi),cross(lo,c)),
     'FX07':(cross(m5,m13)&(m5>m8)&(m8>m13),cross(m13,m5)&(m13>m8)&(m8>m5)),
     'FX08':(first((m20>m50)&(l<=m20)&(c>m20)),first((m20<m50)&(h>=m20)&(c<m20))),
     'FX09':((st==1)&(st.shift()==-1),(st==-1)&(st.shift()==1)),
     'FX10':(cross(fast,slow)&(c>top),cross(slow,fast)&(c<bot)),
     'FX11':(first((c>sma)&(r<5)),first((c<sma)&(r>95))),
     'FX14':(cross(c,dn)&neutral,cross(up,c)&neutral),
     'FX15':(cross(c,up)&squeeze,cross(dn,c)&squeeze),
     'FX17':(cross(c,ku),cross(kd,c)),
     'FX29':(first((l<lo)&(c>lo)),first((h>hi)&(c<hi)))
    }
def collect(x,t):
    result={}
    def add(key,ix,d):
        result.setdefault(key,[]).extend((int(j),d) for j in ix)
    a=bars(x,t)
    for _,z in a.groupby('segment'):
        for key,(up,dn) in technical(z).items():
            add(key,z.loc[up&~dn,'ix'],1);add(key,z.loc[dn&~up,'ix'],-1)
    a15=bars(x,t,15)
    for _,z in a15.groupby('segment'):
        width=z.high-z.low
        setup=width<width.shift().rolling(6).min()
        up=setup.shift(fill_value=False)&(z.close>z.high.shift())
        dn=setup.shift(fill_value=False)&(z.close<z.low.shift())
        add('FX16',z.loc[up,'ix'],1);add('FX16',z.loc[dn,'ix'],-1)
    # Timestamp labels denote minute opens; action at close / next minute open.
    decision=t+pd.Timedelta(minutes=1)
    # Published benchmark clocks, not exact replication of paper's multi-hour windows.
    # Tokyo pre/post, Frankfurt pre, London post. Fixed 60m pre and +5m post.
    for key,zone,h,m,d,offset in [
      ('FX01_tokyo_pre','Asia/Tokyo',9,55,-1,-60),
      ('FX01_tokyo_post','Asia/Tokyo',9,55,1,5),
      ('FX01_ecb_pre','Europe/Berlin',14,15,-1,-60),
      ('FX01_london_post','Europe/London',16,0,1,5),
      ('FX02_europe','Europe/Berlin',8,0,-1,0),
      ('FX02_us','America/New_York',8,0,1,0)]:
        local=decision.dt.tz_convert(zone)
        mask=(local.dt.hour*60+local.dt.minute==h*60+m+offset)&(local.dt.dayofweek<5)
        add(key,np.flatnonzero(mask.to_numpy()),d)
    # 30-minute local opening range; one confirmed M1 close breakout per session.
    for zone,hour in [('Europe/London',8),('America/New_York',8)]:
        local=t.dt.tz_convert(zone);minute=local.dt.hour*60+local.dt.minute
        day=local.dt.date
        for _,ids in pd.Series(np.arange(len(t))).groupby(day):
            ix=ids.to_numpy();mm=minute.iloc[ix].to_numpy()
            start=ix[(mm>=hour*60)&(mm<hour*60+30)]
            if len(start)!=30 or t.iloc[start[0]].dayofweek>=5:continue
            if not np.all(np.diff(t.iloc[start].astype('int64'))==60*10**9):continue
            high=x.high.iloc[start].max();low=x.low.iloc[start].min()
            later=ix[(mm>=hour*60+30)&(mm<hour*60+180)]
            c=x.close.iloc[later].to_numpy()
            hits=np.flatnonzero((c>high)|(c<low))
            if len(hits):
                j=hits[0];add('FX05',[later[j]],1 if c[j]>high else -1)
    return {k:np.asarray(sorted(set(v)),dtype=int).reshape(-1,2) for k,v in result.items()}
def replay(s,h,a,b,valid,o,c,t):
    busy=-1;move=[];censored=0
    for i,d in s:
        if i<a:continue
        if i>=b:break
        if i<busy or i+h>=b:continue
        busy=i+h
        if not valid[i]:censored+=1;continue
        move.append(d*(c[i+h]-o[i+1]))
    m=np.asarray(move);dates=t.iloc[a:b];days=int(dates[dates.dt.dayofweek<5].dt.normalize().nunique())
    return dict(days=days,trades_per_day=len(m)/max(days,1),censored=censored,metrics={str(p):stats(np.sign(m-p*.0001)) for p in (0,.5,1,2)})
def gate(m,n):
    q=m['metrics']
    return q['0']['n']>=n and q['0']['wr']>=.57 and q['0.5']['wr']>=.55 and q['1']['expectancy']>0 and q['2']['expectancy']>0
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    signals=collect(x,t)
    valid={h:valid_entries(t,h) for h in HORIZONS}
    catalog=json.loads(Path('research/strategy_library_sl1.json').read_text())
    entries={r['id']:r for r in catalog['entries']}
    results=[]
    for key,s in sorted(signals.items()):
        base=key.split('_')[0]
        trials=[]
        for h in HORIZONS:
            ms=[replay(s,h,a,b,valid[h],o,c,t) for a,b in bounds]
            trials.append(dict(expiry=h,splits=ms,passed_historical=gate(ms[0],100) and all(gate(m,50) for m in ms[1:])))
        # Nominate ONE expiry using training only; other horizons are diagnostics.
        nominated=max(trials,key=lambda z:(gate(z['splits'][0],100),z['splits'][0]['metrics']['1']['expectancy'] if z['splits'][0]['metrics']['0']['n']>=100 else -2))
        results.append(dict(id=key,concept=base,name=entries[base]['name'],cluster=entries[base]['cluster'],signals=len(s),nominated=nominated,trials=trials))
    tested=sorted({r['concept'] for r in results})
    report=dict(mode='strategy-library-sl2',concepts_tested=tested,remaining=sorted(set(entries)-set(tested)),rules_tested=len(results)*len(HORIZONS),
        nominated_passed=[r['id'] for r in results if r['nominated']['passed_historical']],results=results,
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['all rules are documented Hydra fixed-expiry adaptations, not exact replication','weekdays only; official benchmark holiday schedules not checked','FX01 fixed-clock proxy windows, no actual benchmark print','FX02 08:00 local proxy, not original study replication','FX03/04 round-level proxy; no order-book evidence','FX14 low efficiency filter proxy, not exact Atlas neutral','FX05 3h observation window; missing opening range excluded','FX16 confirmation on following completed M15 bar','historical archive previously reused','existing Hydra references preserved separately; overlap and portfolio not yet evaluated','fixed horizons 5/15/30/60 only in this first batch'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
