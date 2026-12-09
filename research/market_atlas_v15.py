"""Research-only diagnostics; oracle is explicitly non-tradable."""
from market_atlas_shared import *
from stage41 import evaluate
def oracle(o,c,valid,a,b,pip):
    # Earliest finishing winning interval maximizes nonoverlapping count.
    ends=np.full(b-a,b,dtype=int)
    for k in sorted(valid):
        i=np.arange(a,b-k)
        ok=valid[k][i]&(np.abs(c[i+k]-o[i+1])>pip*.0001)
        ends[i[ok]-a]=np.minimum(ends[i[ok]-a],i[ok]+k)
    busy=a; count=0
    for j in np.argsort(ends,kind='stable'):
        if ends[j]>=b: break
        if j+a>=busy: count+=1;busy=ends[j]
    return count
def main():
    import sys
    mode=sys.argv[1]
    x,dates,cuts,events,rows,o,c=prepare()
    end=cuts[1]; _,t=load(HISTORY)
    def splits(e):return [measure(e,a,b,o,c,dates) for a,b in zip(cuts[:-1],cuts[1:])]
    baseline={i:[z for z in rs if z[2]<2] for i,rs in events.items()}
    result=dict(mode=mode,baseline=splits(baseline))
    if mode=='oracle':
        valid={k:valid_entries(t,k) for k in range(1,61)}
        result['bounds']=[dict(pip=p,counts=[oracle(o,c,valid,a,b,p) for a,b in zip(cuts[:-1],cuts[1:])]) for p in [0,1,2]]
        result['non_tradable_future_information']=True
    elif mode=='portfolio':
        by={}
        for i,rs in events.items():
            for k,d,r in rs:by.setdefault(r,{})[i]=[(k,d,r)]
        def merge(a,b):
            z=a.copy()
            for i,rs in b.items():z[i]=z.get(i,[])+rs
            return z
        train={r:{i:rs for i,rs in e.items() if i<end} for r,e in by.items()}
        def m(e):return measure(e,0,end,o,c,dates)
        singles={r:m(e) for r,e in train.items()}
        report=[]
        for target in [.65,.68,.70,.75]:
            seeds=sorted((r for r,q in singles.items() if qualifies(q,target)),key=lambda r:-singles[r]['metrics']['0']['n'])[:2]
            best=None
            for seed in seeds:
                ids=[seed];e=train[seed];q=singles[seed]
                for step in range(6):
                    winner=None
                    for r,z in train.items():
                        if r in ids:continue
                        merged=merge(e,z);v=m(merged)
                        if qualifies(v,target) and v['metrics']['0']['n']>q['metrics']['0']['n'] and (winner is None or v['metrics']['0']['n']>winner[0]['metrics']['0']['n']):winner=(v,r,merged)
                    if winner is None:break
                    q,r,e=winner;ids.append(r)
                if best is None or q['metrics']['0']['n']>best[0]['metrics']['0']['n']:best=(q,ids)
            full={}
            if best:
                for r in best[1]:full=merge(full,by[r])
            report.append(dict(target=target,ranks=best[1] if best else [],splits=splits(full) if best else []))
        result.update(scenarios=report,unique_rules=len(by),limitations=['two seeds per target, six greedy additions, all rules screened at each step'])
    else:
        labels,_,eligible=classify(x,t)
        close=x.close; high=x.high;low=x.low
        atr=(high-low).rolling(60,min_periods=60).mean().replace(0,np.nan)
        features={}
        for k in [5,15,30,60]:
            hi=high.shift(1).rolling(k).max();lo=low.shift(1).rolling(k).min()
            features['break_up_'+str(k)]=((close-hi)/atr).to_numpy()
            features['break_down_'+str(k)]=((lo-close)/atr).to_numpy()
            features['compression_'+str(k)]=((high-low).rolling(k).mean()/atr).to_numpy()
            features['efficiency_'+str(k)]=((close-close.shift(k)).abs()/close.diff().abs().rolling(k).sum().replace(0,np.nan)).to_numpy()
        valid={k:valid_entries(t,k) for k in range(1,61)}
        moves={}
        for k in valid:
            move=np.full(len(x),np.nan);move[:-k]=c[k:]-o[1:len(x)-k+1];moves[k]=move
        winners=[];tested=0
        for name,v in features.items():
            for session in [0,1,2]:
                context=eligible.to_numpy()&(np.asarray(dates.hour)//8==session)&np.isfinite(v)
                sample=v[:end][context[:end]]
                if len(sample)<200:continue
                for quantile in [.05,.95]:
                    threshold=float(np.quantile(sample,quantile))
                    mask=context&(v<=threshold if quantile<.5 else v>=threshold)
                    for k in valid:
                        ix=np.flatnonzero(mask&valid[k])
                        for d in [-1,1]:
                            tested+=1
                            tr=evaluate(ix,k,moves[k],d,[0,end])
                            if tr[0][0]['n']<100 or tr[0][0]['wr']<.57 or tr[1][0]['wr']<.55 or tr[2][0]['expectancy']<=0:continue
                            metrics=evaluate(ix,k,moves[k],d,cuts)
                            if all(gate(metrics,j) for j in range(3)):winners.append(dict(feature=name,session=session,quantile=quantile,threshold=threshold,expiry=k,direction=d,metrics=metrics))
        result.update(tested=tested,winners=winners,limitations=['rolling causal structure, not closed higher timeframe bars','fixed quantile grid'])
    save('v15-'+mode,result)
if __name__=='__main__':main()
