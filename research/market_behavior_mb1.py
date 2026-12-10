"""MB1 descriptive behavior maps and leader audit; no candidate admission."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from market_atlas_shared import prepare
from market_atlas import classify
from market_atlas_v2 import valid_entries
from market_atlas_v10 import impulse_masks
from market_coverage_mc1 import primary
from stage41 import stats
OUT=Path('research/results/market-behavior-mb1')
RANKS=(0,1,840,873)
def matched(ix, pool, dates, h, a,b):
    # Same UTC date and hour, nearest non-event minute, without replacement.
    # Descriptive control, not a causal counterfactual.
    groups={}
    for i in pool:
        if a<=i and i+h<b:groups.setdefault(dates[i].floor('h'),[]).append(int(i))
    out=[]
    for i in ix:
        if not a<=i or i+h>=b:continue
        g=groups.get(dates[i].floor('h'),[])
        if g:
            j=min(range(len(g)),key=lambda j:(abs(g[j]-i),g[j]))
            out.append((int(i),g.pop(j)))
    return np.asarray(out,dtype=int).reshape(-1,2)
def describe(v):
    return dict(n=len(v),up=float(np.mean(v>0)) if len(v) else None,down=float(np.mean(v<0)) if len(v) else None,
        mean_pips=float(v.mean()*1e4) if len(v) else None,median_pips=float(np.median(v)*1e4) if len(v) else None)
def main():
    x,dates,cuts,events,rows,o,c=prepare()
    t=pd.Series(dates);labels,catalog,eligible=classify(x,t)
    state=primary(labels,eligible.to_numpy());n=len(c)
    bounds=list(zip(cuts[:-1],cuts[1:]))
    valid={h:valid_entries(t,h) for h in range(1,61)}
    masks={k:labels[k].to_numpy()&eligible.to_numpy() for k,v in catalog.items() if v['kind']!='quality'}
    masks.update({'primary:'+k:state==k for k in sorted(set(state)-{'unclassified'})})
    masks['all']=eligible.to_numpy()
    wanted={tuple(rows[r]['labels']) for r in RANKS if r>=824}
    raw={tuple(k):ix for k,ix in impulse_masks(x,t,labels,eligible) if tuple(k) in wanted}
    for r in RANKS:
        m=eligible.to_numpy().copy()
        if r<824:
            for k in rows[r]['labels']:m &= labels[k].to_numpy()
        else:
            m[:]=False;m[raw[tuple(rows[r]['labels'])]]=True
        masks['leader:'+str(r)]=m
    OUT.mkdir(parents=True,exist_ok=True)
    # All event minutes, not trades; overlapping horizons are dependent.
    with (OUT/'behavior.jsonl').open('w') as f:
        for h in range(1,61):
            move=np.zeros(n);move[:-h]=c[h:]-o[1:n-h+1]
            for k,m in masks.items():
                parts=[]
                for a,b in bounds:
                    ix=np.flatnonzero(m[a:b-h]&valid[h][a:b-h])+a
                    parts.append(describe(move[ix]))
                f.write(json.dumps(dict(state=k,horizon=h,splits=parts))+'\n')
    audit=[]
    for r in RANKS:
        row=rows[r];h=row['expiry'];d=row['direction'];m=masks['leader:'+str(r)]
        ix=np.flatnonzero(m);pool=np.flatnonzero(eligible.to_numpy()&~m&valid[h])
        parts=[]
        for a,b in bounds:
            pairs=matched(ix[valid[h][ix]],pool,dates,h,a,b)
            i,j=pairs.T
            v=d*(c[i+h]-o[i+1]);w=d*(c[j+h]-o[j+1])
            # Entry gap and candle shape checks; not proof of feed artifacts.
            gap=(o[i+1]-c[i])*1e4
            parts.append(dict(event=describe(v),control=describe(w),event_stress={str(p):stats(np.sign(v-p*.0001)) for p in (0,.5,1,2)},
                control_stress={str(p):stats(np.sign(w-p*.0001)) for p in (0,.5,1,2)},
                entry_gap=describe(gap/1e4),event_hours={str(k):int(np.sum(dates[i].hour==k)) for k in range(24)},
                censored=int(np.sum(m[a:b-h]&~valid[h][a:b-h]))))
        audit.append(dict(rank=r,labels=row['labels'],expiry=h,direction=d,raw_signals=len(ix),splits=parts))
    report=dict(mode='market-behavior-mb1',maps=len(masks),horizons=60,leaders=audit,independent_validation=False,
        limitations=['all event minutes overlap; no independent trade count or significance claim','matched controls same date/hour but not volatility or trend matched; descriptive only','leader selection used historical control expectancy; prior ranking description was inaccurate','future gaps censored for outcome measurement, not live entry eligibility','M1 OHLC cannot verify tick execution or feed provenance','no new strategies admitted'])
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False),flush=True)
if __name__=='__main__':main()
