"""SL3: second batch of frozen, causal, fixed-expiry adaptations."""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas_v2 import valid_entries
from strategy_library_sl2 import bars,ewm,cross,first,atr,rsi,replay,gate,EXPECTED,HORIZONS

OUT=Path('research/results/strategy-library-sl3')
IDS=('FX12','FX13','FX18','FX19','FX20','FX21','FX22','FX23','FX24','FX25','FX26','FX27','FX30')
def cci(a,n=20):
    p=(a.high+a.low+a.close)/3
    return (p-p.rolling(n).mean())/(.015*p.rolling(n).apply(lambda v:np.mean(np.abs(v-v.mean())),raw=True)).replace(0,np.nan)
def stoch(a,n):
    lo=a.low.rolling(n).min();hi=a.high.rolling(n).max()
    return (100*(a.close-lo)/(hi-lo).replace(0,np.nan)).rolling(3).mean()
def adx(a):
    u=a.high.diff();d=-a.low.diff()
    p=ewm(u.where((u>d)&(u>0),0),14,True)
    m=ewm(d.where((d>u)&(d>0),0),14,True)
    return ewm(100*(p-m).abs()/(p+m).replace(0,np.nan),14,True)
def armed_signal(bias,osc,trigger,low,high):
    result=np.zeros(len(bias),dtype=int);armed=0
    for i,(b,s,q) in enumerate(zip(bias,osc,trigger)):
        if not np.isfinite(b) or b==0:armed=0;continue
        if armed!=b:armed=0
        if b>0 and s<low:armed=1
        if b<0 and s>high:armed=-1
        if armed and q==armed:result[i]=armed;armed=0
    return result
def pivot_events(a,r=3):
    """Emit pivot only at confirmation close, never its original timestamp."""
    h=a.high.to_numpy();l=a.low.to_numpy()
    for i in range(2*r,len(a)):
        j=i-r;hh=h[i-2*r:i+1];ll=l[i-2*r:i+1]
        top=h[j]==hh.max() and (hh==h[j]).sum()==1
        bot=l[j]==ll.min() and (ll==l[j]).sum()==1
        if top!=bot:yield i,(j,1 if top else -1,float(h[j] if top else l[j]))
def geometry(a):
    n=len(a);c=a.close.to_numpy();h=a.high.to_numpy();l=a.low.to_numpy();v=atr(a,20).to_numpy()
    out={key:np.zeros(n,dtype=int) for key in ('FX20','FX21','FX23','FX24','FX25','FX26','FX27')}
    confirmed=dict(pivot_events(a));p=[];pending={};used=set()
    for i in range(1,n):
        if i in confirmed:
            j,s,y=confirmed[i]
            if p and p[-1][1]==s:
                if s*y>s*p[-1][2]:p[-1]=(j,s,y)
            else:p.append((j,s,y))
            p=p[-8:]
            if np.isfinite(v[i]):
                for key,count in [('FX20',3),('FX21',5)]:
                    if len(p)<count:continue
                    pts=p[-count:];ids=tuple(q[0] for q in pts);sg=pts[0][1]
                    if (key,ids) in used:continue
                    ys=np.array([q[2]*sg for q in pts]);tol=.5*v[i]
                    if key=='FX20':
                        ok=abs(ys[0]-ys[2])<=tol and min(ys[0],ys[2])-ys[1]>=v[i]
                        neck=(0.,ys[1])
                    else:
                        ok=abs(ys[0]-ys[4])<=tol and ys[2]-max(ys[0],ys[4])>=v[i] and min(ys[0],ys[4])>max(ys[1],ys[3])
                        slope=(ys[3]-ys[1])/(ids[3]-ids[1]);neck=(slope,ys[1]-slope*ids[1])
                    if ok:
                        pending[key]=(sg,neck,i+24,ids);used.add((key,ids))
                if len(p)>=5:
                    pts=p[-5:];sg=-pts[0][1];ys=np.array([q[2]*sg for q in pts]);X,A,B,C,D=ys;xa=A-X
                    if xa>0 and X<D<B<A and B<C<A and A>B:
                        rb=(A-B)/xa;rd=(A-D)/xa;rc=(C-B)/(A-B);bc=(C-D)/(C-B)
                        ids=tuple(q[0] for q in pts)
                        if abs(rb-.618)<=.05 and abs(rd-.786)<=.05 and .382<=rc<=.886 and 1.13<=bc<=1.618 and (('FX27',ids) not in used):
                            out['FX27'][i]=sg;used.add(('FX27',ids))
        if not np.isfinite(v[i]) or v[i]<=0:continue
        for key,(sg,(slope,intercept),until,ids) in list(pending.items()):
            if i>until:del pending[key];continue
            if sg*c[i]<slope*i+intercept:
                out[key][i]=-sg;del pending[key]
        hi=[q for q in p if q[1]==1];lo=[q for q in p if q[1]==-1]
        if len(hi)<2 or len(lo)<2:continue
        h0,h1=hi[-2:];l0,l1=lo[-2:]
        if i-min(h0[0],l0[0])>48:continue
        su=(h1[2]-h0[2])/(h1[0]-h0[0]);sl=(l1[2]-l0[2])/(l1[0]-l0[0])
        U=h1[2]+su*(i-h1[0]);L=l1[2]+sl*(i-l1[0])
        if U<=L or U-L<v[i]:continue
        breakout=1 if c[i]>U and c[i-1]<=U-su else -1 if c[i]<L and c[i-1]>=L-sl else 0
        ids=(h0[0],h1[0],l0[0],l1[0])
        flat=abs(h1[2]-h0[2])<=.5*v[i] and abs(l1[2]-l0[2])<=.5*v[i]
        if flat:
            upper=(h0[2]+h1[2])/2;lower=(l0[2]+l1[2])/2
            br=1 if c[i]>upper>=c[i-1] else -1 if c[i]<lower<=c[i-1] else 0
            reject=1 if l[i]<lower<c[i]<upper and h[i]<=upper else -1 if h[i]>upper>c[i]>lower and l[i]>=lower else 0
            for key,d in [('FX23',br),('FX24',reject)]:
                if d and (key,ids) not in used:out[key][i]=d;used.add((key,ids))
        if su<0<sl and breakout and ('FX25',ids) not in used:
            out['FX25'][i]=breakout;used.add(('FX25',ids))
        wedge=(su>0 and sl>su and breakout==-1) or (sl<0 and su<sl and breakout==1)
        if wedge and ('FX26',ids) not in used:out['FX26'][i]=breakout;used.add(('FX26',ids))
    return out
def filter_rule(c,threshold=.001):
    result=np.zeros(len(c),dtype=int);direction=0;hi=lo=float(c[0])
    for i in range(1,len(c)):
        p=float(c[i])
        if direction<=0 and p>=lo*(1+threshold):direction=1;hi=p;result[i]=1
        elif direction>=0 and p<=hi*(1-threshold):direction=-1;lo=p;result[i]=-1
        else:hi=max(hi,p);lo=min(lo,p)
    return result
def technical(a,bias):
    c=a.close;v=atr(a,20)
    q=cci(a);b=bias.to_numpy()
    st=stoch(a,14);long=stoch(a,70);ad=adx(a)
    bias_ma=np.sign(c.rolling(20).mean()-c.rolling(150).mean())
    mac=ewm(c,12)-ewm(c,26);hist=mac-ewm(mac,9)
    trigger=np.where(cross(hist,0),1,np.where(cross(-hist,0),-1,0))
    cci_trigger=np.where(cross(q,0),1,np.where(cross(-q,0),-1,0))
    delta=c.diff().to_numpy();streak=np.zeros(len(a))
    for j in range(1,len(a)):
        d=np.sign(delta[j]);streak[j]=d*(abs(streak[j-1])+1) if d==np.sign(streak[j-1]) else d
    ret=c.pct_change()
    pct=ret.rolling(101).apply(lambda x:100*np.mean(x[:-1]<x[-1]),raw=True)
    cr=(rsi(c,3)+rsi(pd.Series(streak,index=a.index),2)+pct)/3
    eff=(c-c.shift(12)).abs()/c.diff().abs().rolling(12).sum().replace(0,np.nan)
    pop=cross(st,80)&(long>50)&(ad<20)
    drop=cross(-st,-20)&(long<50)&(ad<20)
    # Impulse over 6 bars, then 3-bar bounded opposite correction, then breakout.
    impulse=c.shift(4)-c.shift(10);corr=c.shift(1)-c.shift(4)
    up=(impulse>=3*v)&(corr<0)&(-corr<=.5*impulse)&(c>a.high.shift().rolling(3).max())
    dn=(impulse<=-3*v)&(corr>0)&(corr<=-.5*impulse)&(c<a.low.shift().rolling(3).min())
    return dict(FX12=armed_signal(b,q,cci_trigger,-100,100),
        FX13=armed_signal(bias_ma,st,trigger,20,80),FX18=np.where(pop,1,np.where(drop,-1,0)),
        FX19=np.where(cross(cr,10)&(eff<.15),1,np.where(cross(-cr,-90)&(eff<.15),-1,0)),
        FX22=np.where(first(up),1,np.where(first(dn),-1,0)),FX30=filter_rule(c.to_numpy()),**geometry(a))
def collect(x,t):
    result={k:[] for k in IDS}
    a=bars(x,t,5);b=bars(x,t,30);bias_parts=[]
    for _,z in b.groupby('segment'):
        q=cci(z);state=pd.Series(np.where(q>100,1,np.where(q<-100,-1,np.nan)),index=z.index).ffill()
        state.index=state.index+pd.Timedelta(minutes=30)
        bias_parts.append(state)
    bias=pd.concat(bias_parts).sort_index() if bias_parts else pd.Series(dtype=float,index=pd.DatetimeIndex([],tz='UTC'))
    for _,z in a.groupby('segment'):
        available=z.index+pd.Timedelta(minutes=5)
        v=bias.reindex(available,method='ffill',tolerance=pd.Timedelta(minutes=29));v.index=z.index
        for key,sg in technical(z,v).items():
            result[key].extend((int(j),int(d)) for j,d in zip(z.ix,sg) if d in (-1,1))
    return {k:np.asarray(sorted(set(v)),dtype=int).reshape(-1,2) for k,v in result.items()}
def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    cuts=(0,n//2,3*n//4,n);bounds=list(zip(cuts[:-1],cuts[1:]))
    signals=collect(x,t);valid={h:valid_entries(t,h) for h in HORIZONS}
    catalog=json.loads(Path('research/strategy_library_sl1.json').read_text())
    entries={r['id']:r for r in catalog['entries']}
    results=[]
    for key,s in sorted(signals.items()):
        trials=[]
        for h in HORIZONS:
            ms=[replay(s,h,a,b,valid[h],o,c,t) for a,b in bounds]
            trials.append(dict(expiry=h,splits=ms,passed_historical=gate(ms[0],100) and all(gate(m,50) for m in ms[1:])))
        nominated=max(trials,key=lambda z:(gate(z['splits'][0],100),z['splits'][0]['metrics']['1']['expectancy'] if z['splits'][0]['metrics']['0']['n']>=100 else -2))
        results.append(dict(id=key,name=entries[key]['name'],cluster=entries[key]['cluster'],signals=len(s),nominated=nominated,trials=trials))
    report=dict(mode='strategy-library-sl3',concepts_tested=list(IDS),deferred={'FX28':'genuine reopening gap provenance unavailable'},rules_tested=len(results)*len(HORIZONS),
        nominated_passed=[r['id'] for r in results if r['nominated']['passed_historical']],results=results,independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['fixed Hydra adaptations, not exact original implementations','FX18 price-only without volume confirmation','FX27 Gartley proxy ratios and pivot confirmation; not full harmonic method','FX30 0.1% intraday threshold adaptation','M5 confirmed pivots lag three bars; fixed geometry tolerances','same 4 fixed expiries as SL2; no parameter sweep','historical archive reused; no independent validation'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
