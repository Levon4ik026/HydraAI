"""PM1/PM2: fixed historical analogue library and predictive-power audit.
Research only. No trades, no synthetic ticks, no independent validation claim.
"""
import hashlib,json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.neighbors import NearestNeighbors
from stage42 import load,HISTORY
from market_atlas_v2 import valid_entries

EXPECTED='6a3cae6e6c48ca25b5ae5b07fedf5a326e821afa8a78650cb1c02287a486cf76'
OUT=Path('research/results/pattern-memory')
SCALES=(15,60,240,480,1440)
STRIDE=5
K=32
H=60

def geometry(x,ix,scale):
    """Fixed causal representation: normalized path plus range, volatility context."""
    o,h,l,c=(x[k].to_numpy(dtype=float) for k in ('open','high','low','close'))
    offsets=np.unique(np.rint(np.linspace(scale,0,13)).astype(int))
    offsets=offsets[::-1]
    path=c[ix[:,None]-offsets]
    step=np.diff(path,axis=1)
    rms=np.sqrt(np.mean(step**2,axis=1))
    norm=np.maximum(rms,1e-5)
    shape=(path[:,1:]-path[:,:1])/norm[:,None]
    span=h-l
    prefix=np.r_[0.,np.cumsum(span)]
    avg=(prefix[ix+1]-prefix[ix-scale+1])/scale
    recent=(prefix[ix+1]-prefix[ix-4])/5
    body=(c[ix]-o[ix])/np.maximum(avg,1e-5)
    context=np.column_stack([np.log1p(rms*1e4),np.log1p(avg*1e4),
        np.log1p(recent/np.maximum(avg,1e-5)),body])
    return np.column_stack([shape,context]).astype(np.float32)

def settled(ix,fit,h=H):
    return ix+h<fit

def targets(x,ix):
    o=x.open.to_numpy();c=x.close.to_numpy()
    move=c[ix[:,None]+np.arange(1,H+1)]-o[ix+1,None]
    return np.stack([move>.0001,move<-.0001],axis=2).astype(np.float32)

def prune(neighbors,train_ix,k=K,spacing=H):
    selected=[]
    for j in neighbors:
        if all(abs(int(train_ix[j])-int(train_ix[p]))>=spacing for p in selected):
            selected.append(int(j))
            if len(selected)==k:break
    return np.array(selected,dtype=int)

def daily_test(gain,t,seed=421):
    """Paired weekly block sign-randomization; descriptive on reused history."""
    frame=pd.DataFrame({'gain':gain,'week':pd.DatetimeIndex(t).strftime('%G-%V')})
    blocks=frame.groupby('week').gain.agg(['sum','count']).to_numpy()
    if not len(blocks):return dict(gain=0.,weeks=0,p=1.)
    observed=float(blocks[:,0].sum())
    rng=np.random.default_rng(seed)
    signs=rng.choice([-1,1],size=(9999,len(blocks)))
    p=float((1+np.sum(signs@blocks[:,0]>=observed))/10000)
    return dict(gain=observed/float(blocks[:,1].sum()),weeks=len(blocks),p=p)

def audit(x,t,scale,fit,end,control):
    n=len(x);i=np.arange(n)
    contiguous=t.diff().eq(pd.Timedelta(minutes=1))&t.dt.dayofweek.lt(5)
    warm=contiguous.rolling(scale).sum().eq(scale).to_numpy()
    valid=valid_entries(t,H)
    sample=np.flatnonzero(warm&valid&(i%STRIDE==0))
    train=sample[settled(sample,fit)]
    query=sample[sample>=end]
    assert len(train)>=500 and len(query)>=500
    assert train.max()+H<query.min()
    f=geometry(x,train,scale);q=geometry(x,query,scale)
    # Scaling fitted on analogue library only.
    mu=f.mean(axis=0);sd=np.maximum(f.std(axis=0),.01)
    f=(f-mu)/sd;q=(q-mu)/sd
    model=NearestNeighbors(n_neighbors=min(256,len(train)),algorithm='brute',metric='euclidean',n_jobs=1).fit(f)
    y=targets(x,train);actual=targets(x,query)
    hours=t.dt.hour.to_numpy()
    hour_pool={h:np.flatnonzero(hours[train]==h) for h in range(24)}
    rng=np.random.default_rng(20261210+scale)
    preds=[];base=[];random=[];kept=[];distances=[];neighbors_used=[]
    for start in range(0,len(query),512):
        ds,ids=model.kneighbors(q[start:start+512])
        for offset,nn in enumerate(ids):
            row=start+offset
            take=prune(nn,train)
            if len(take)<K:continue
            pool=hour_pool[hours[query[row]]]
            if len(pool)<K:continue
            # Random baseline uses same UTC hour, fixed training library, same sample count.
            rand=prune(rng.permutation(pool),train)
            if len(rand)<K:continue
            preds.append(y[take].mean(axis=0))
            base.append(y[pool].mean(axis=0))
            random.append(y[rand].mean(axis=0))
            kept.append(row)
            distances.append(float(ds[offset,0]))
            neighbors_used.append(len(take))
    kept=np.asarray(kept,dtype=int)
    assert len(kept)>0
    query=query[kept];actual=actual[kept]
    p=np.asarray(preds);b=np.asarray(base);r=np.asarray(random)
    distances=np.asarray(distances)
    reports=[]
    for a,z in ((end,control),(control,n)):
        m=(query>=a)&(query<z)
        assert m.any()
        truth=actual[m];pred=p[m];hour=b[m];rand=r[m]
        loss=(pred-truth)**2
        bl=(hour-truth)**2
        rl=(rand-truth)**2
        gain=(bl-loss).mean(axis=(1,2))
        test=daily_test(gain,t.iloc[query[m]])
        # Correct for five scales x two historical evaluation intervals.
        test['p_adjusted']=min(1.,test['p']*len(SCALES)*2)
        d=distances[m];cut=float(np.median(d))
        near=d<=cut;far=d>cut
        per_h=(bl-loss).mean(axis=(0,2))
        reports.append(dict(n=int(m.sum()),brier=float(loss.mean()),hour_brier=float(bl.mean()),
            random_brier=float(rl.mean()),gain_vs_random=float((rl-loss).mean()),paired=test,
            median_distance=cut,near_gain=float(gain[near].mean()),far_gain=float(gain[far].mean()) if far.any() else None,
            horizon_gain={str(h):float(per_h[h-1]) for h in range(1,H+1)}))
    confirmed=all(v['paired']['gain']>0 and v['paired']['p_adjusted']<.05 and v['gain_vs_random']>0 for v in reports)
    return dict(scale=scale,library=len(train),queries=len(sample[sample>=end]),evaluated=len(query),neighbors=K,
        splits=reports,passes_predictability_screen=confirmed)

def main():
    assert hashlib.sha256(HISTORY.read_bytes()).hexdigest()==EXPECTED
    x,t=load(HISTORY);n=len(x)
    results=[audit(x,t,s,int(n*.35),n//2,3*n//4) for s in SCALES]
    report=dict(mode='pattern-memory-pm1-pm2',results=results,passed_scales=[r['scale'] for r in results if r['passes_predictability_screen']],
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['reused archive; not independent','fixed library first 35 percent; later half evaluated, intervening period unused','5-minute subsampling and full 60-minute observed outcome required; diagnostic not trading replay','neighbor selection enforces spacing of outcome windows, feature windows can overlap','weekly block sign-randomization is approximate and does not correct prior research reuse','OHLC only; 1-pip stressed up/down binary outcomes','near/far and individual horizons descriptive, not selection evidence'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)

if __name__=='__main__':main()
