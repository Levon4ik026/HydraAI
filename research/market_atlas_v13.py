from market_atlas_shared import *
def main():
    x,dates,cuts,events,rows,o,c=prepare()
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
    close=x.close; span=(x.high-x.low).rolling(60,min_periods=60).mean().replace(0,np.nan)
    f=np.column_stack([(close-close.shift(k))/span for k in [1,5,15,60]]+[(close-x.open)/span,(x.high-x.low)/span,np.sin(dates.hour*2*np.pi/24),np.cos(dates.hour*2*np.pi/24)])
    records=[]
    for i,rs in events.items():
        if not np.isfinite(f[i]).all(): continue
        seen=set()
        for k,d,r in sorted(rs,key=lambda z:z[2]):
            if (k,d) in seen: continue
            seen.add((k,d));records.append((i,k,d,r))
    a=np.asarray(records,dtype=int);i,k,d,r=a.T
    features=np.column_stack([f[i],k/60,d, f[i,:4]*d[:,None]])
    y=(d*(c[i+k]-o[i+1])>.0001).astype(int)
    mid=int(cuts[1]*.7); fit=i+k<mid
    model=make_pipeline(StandardScaler(),LogisticRegression(max_iter=500))
    model.fit(features[fit],y[fit]);p=model.predict_proba(features)[:,1]
    def subset(threshold):
        ev={}
        for j in np.flatnonzero(p>=threshold):
            ii,kk,dd,rr=map(int,a[j]);ev.setdefault(ii,[]).append((kk,dd,-float(p[j])))
        return ev
    calibration=[]
    for threshold in np.arange(.50,.96,.025):
        ev=subset(threshold);q=measure(ev,mid,cuts[1],o,c,dates)
        calibration.append((float(threshold),q))
    report=[]
    for target in [.65,.68,.70,.75,.80]:
        valid=[z for z in calibration if qualifies(z[1],target) and z[1]['metrics']['0']['n']>=50]
        best=max(valid,key=lambda z:z[1]['metrics']['0']['n']) if valid else None
        ev=subset(best[0]) if best else {}
        report.append(dict(target=target,threshold=best[0] if best else None,calibration=best[1] if best else None,splits=[measure(ev,l,h,o,c,dates) for l,h in zip(cuts[1:-1],cuts[2:])] if best else []))
    baseline={i:[z for z in rs if z[2]<2] for i,rs in events.items()}
    save('v13',dict(baseline=[measure(baseline,l,h,o,c,dates) for l,h in zip(cuts[:-1],cuts[1:])],scenarios=report,fit_events=int(fit.sum()),limitations=['historical registry reuse','logistic score uses causal OHLC features, expiry and hour','calibration is internal historical training holdout, not independent']))
if __name__=='__main__': main()
