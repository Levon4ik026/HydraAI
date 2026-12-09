from market_atlas_shared import *
def main():
    x,dates,cuts,events,rows,o,c=prepare()
    by={}
    for i,rs in events.items():
        for k,d,r in rs: by.setdefault(r,{})[i]=[(k,d,r)]
    def merge(a,b):
        z=a.copy()
        for i,rs in b.items(): z[i]=z.get(i,[])+rs
        return z
    def m(e): return measure(e,0,cuts[1],o,c,dates)
    def splits(e): return [measure(e,a,b,o,c,dates) for a,b in zip(cuts[:-1],cuts[1:])]
    baseline=merge(by[0],by[1])
    assert m(baseline)['metrics']['0']['n']==206
    pool=sorted(by,key=lambda r:-rows[r]['metrics'][2][0]['expectancy'])[:100]
    report=[]
    for target in [.65,.68,.70,.75,.80]:
        seeds=[(m(by[r]),[r],by[r]) for r in pool]
        seeds=[s for s in seeds if qualifies(s[0],target)]
        seeds.sort(key=lambda s:-s[0]['metrics']['0']['n'])
        best=None
        for score,ids,e in seeds[:3]:
            for step in range(8):
                options=[]
                for r in pool:
                    if r in ids: continue
                    z=merge(e,by[r]); q=m(z)
                    if qualifies(q,target) and q['metrics']['0']['n']>score['metrics']['0']['n']:
                        options.append((q,r,z))
                if not options: break
                score,r,e=max(options,key=lambda s:s[0]['metrics']['0']['n']);ids=ids+[r]
            if best is None or score['metrics']['0']['n']>best[0]['metrics']['0']['n']: best=(score,ids,e)
        report.append(dict(target=target,ranks=best[1] if best else [],splits=splits(best[2]) if best else []))
    save('v12',dict(baseline=splits(baseline),scenarios=report,pool_size=len(pool),limitations=['bounded greedy search, top 100 by training stress expectancy','historical registry reuse']))
if __name__=='__main__': main()
