"""Research only: diagnose coverage and search complementary causal windows."""
from market_atlas_shared import *
from stage41 import evaluate
def free_windows(chosen,n):
    free=np.ones(n,dtype=bool)
    for i,k,d,r in chosen: free[i:i+k]=False
    return free
def causal_features(x):
    c=x.close
    scale=(x.high-x.low).rolling(60,min_periods=60).mean().replace(0,np.nan)
    return {f'return_{k}':((c-c.shift(k))/scale).to_numpy() for k in [1,3,5,15,30,60]}
def main():
    x,dates,cuts,events,rows,o,c=prepare()
    n=len(x); end=cuts[1]
    baseline={i:[z for z in rs if z[2]<2] for i,rs in events.items()}
    chosen,_=replay(baseline,0,end)
    assert len(chosen)==206
    free=free_windows(chosen,n)
    hours=np.asarray(dates.hour)
    days=np.asarray(dates.dayofweek)<5
    coverage=[]
    for h in range(24):
        ix=[i for i in events if i<end and hours[i]==h]
        coverage.append(dict(hour=h,unique_signal_minutes=len(ix),free_signal_minutes=sum(bool(free[i]) for i in ix),raw_signals=sum(len(events[i]) for i in ix),baseline_trades=int(sum(hours[i]==h for i,k,d,r in chosen))))
    # Full registry marginal replay; selection only on training.
    by={}
    for i,rs in events.items():
        for k,d,r in rs: by.setdefault(r,{})[i]=[(k,d,r)]
    def merge(a,b):
        z=a.copy()
        for i,rs in b.items(): z[i]=z.get(i,[])+rs
        return z
    def m(e): return measure(e,0,end,o,c,dates)
    def splits(e): return [measure(e,a,b,o,c,dates) for a,b in zip(cuts[:-1],cuts[1:])]
    # Restrict training replay to training timestamps for speed.
    train={r:{i:rs for i,rs in ev.items() if i<end} for r,ev in by.items()}
    base_train={i:rs for i,rs in baseline.items() if i<end}
    base=m(base_train)
    marginal=[]
    for r,ev in train.items():
        q=m(merge(base_train,ev))
        marginal.append(dict(rank=r,delta=q['metrics']['0']['n']-base['metrics']['0']['n'],training=q))
    # Search new causal rolling contexts in hours with least baseline activity.
    _,t=load(HISTORY)
    labels,_,eligible=classify(x,t)
    valid={k:valid_entries(t,k) for k in range(1,61)}
    features=causal_features(x)
    moves={}
    for k in range(1,61):
        move=np.full(n,np.nan);move[:-k]=c[k:]-o[1:n-k+1];moves[k]=move
    idx=np.arange(n); candidates=[]; tested=0; qualified=0
    selected_hours=sorted(range(24),key=lambda h:coverage[h]['baseline_trades'])[:12]
    for h in selected_hours:
        context=(hours==h)&days&eligible.to_numpy()
        for name,v in features.items():
            sample=v[context&free&(idx<end)&np.isfinite(v)]
            if len(sample)<200: continue
            for quantile in [.1,.9]:
                threshold=float(np.quantile(sample,quantile))
                mask=context&np.isfinite(v)&(v<=threshold if quantile<.5 else v>=threshold)
                for k in range(1,61):
                    ix=np.flatnonzero(mask&valid[k])
                    if len(ix)<200: continue
                    move=moves[k]
                    for d in [-1,1]:
                        tested+=1
                        # Evaluate training first; unchanged candidate gates.
                        tr=evaluate(ix,k,move,d,[0,end])
                        if tr[0][0]['n']<100 or tr[0][0]['wr']<.57 or tr[1][0]['wr']<.55 or tr[2][0]['expectancy']<=0: continue
                        metrics=evaluate(ix,k,move,d,cuts)
                        if not all(gate(metrics,j) for j in range(3)): continue
                        qualified+=1
                        candidates.append(dict(hour=h,feature=name,quantile=quantile,threshold=threshold,expiry=k,direction=d,metrics=metrics))
    # Report frozen single-addition frontier, not a global optimum.
    frontier=[]
    for target in [.65,.68,.70,.75]:
        good=[z for z in marginal if qualifies(z['training'],target)]
        best=max(good,key=lambda z:z['training']['metrics']['0']['n']) if good else None
        frontier.append(dict(target=target,rank=best['rank'] if best else None,splits=splits(merge(baseline,by[best['rank']])) if best else []))
    save('v14',dict(registry_rows=len(rows),unique_rules=len(by),coverage=coverage,baseline=splits(baseline),marginal=marginal,frontier=frontier,new_tested=tested,new_historical_passed=qualified,new_candidates=candidates,limitations=['historical registry reuse','single-addition frontier','rolling horizons, not closed higher timeframe bars','new candidates not yet portfolio optimized']))
if __name__=='__main__':main()
