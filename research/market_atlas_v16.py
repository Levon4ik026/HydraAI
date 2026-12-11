"""V16 historical hybrid: frozen leaders and training-only removal."""
from market_atlas_shared import *
from market_behavior_mb2 import impulse
def choose(rs,priority):
    if priority:
        elite=[z for z in rs if z[2] in priority]
        if elite:rs=elite
    if len({z[1] for z in rs})!=1:return None
    return min(rs,key=lambda z:z[2])
def replay_raw(events,a,b,valid,o,c,dates,priority=()):
    busy=a;v=[];censored=blocked=conflicts=0;counts={}
    for i,rs in sorted(events.items()):
        if not a<=i<b:continue
        if i<busy:blocked+=1;continue
        z=choose(rs,priority)
        if z is None:conflicts+=1;continue
        k,d,r=z
        if i+k>=b:continue
        busy=i+k
        if not valid[k][i]:censored+=1;continue
        v.append(d*(c[i+k]-o[i+1]));counts[r]=counts.get(r,0)+1
    v=np.asarray(v);days=len(set(dates[a:b][dates[a:b].dayofweek<5].date))
    return dict(days=days,trades_per_day=len(v)/max(1,days),censored=censored,blocked=blocked,conflicts=conflicts,counts=counts,metrics={str(p):stats(np.sign(v-p*.0001)) for p in (0,.5,1,2)})
def main():
    x,dates,cuts,legacy,rows,o,c=prepare()
    _,t=load(HISTORY);l,_,eligible=classify(x,t);e=eligible.to_numpy()
    elite={0,1,840,873,1702,1703};wanted=set(range(824))|elite
    masks={tuple(names):ix for names,ix in impulse_masks(x,t,l,eligible) if tuple(names) in {tuple(rows[j]['labels']) for j in (840,873)}}
    events={};by={}
    def add(r,k,d,ix):
        by[r]=(k,d,ix)
        for i in ix:events.setdefault(int(i),[]).append((k,d,r))
    for r in sorted(wanted-{1702,1703}):
        row=rows[r]
        if r<824:
            mask=e.copy()
            for label in row['labels']:mask &= l[label].to_numpy()
            ix=np.flatnonzero(mask)
        else:ix=masks[tuple(row['labels'])]
        add(r,row['expiry'],row['direction'],ix)
    seg=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum()
    atr=(x.high-x.low).groupby(seg).transform(lambda s:s.shift().rolling(60,min_periods=60).mean()).replace(0,np.nan)
    for r,duration,lo,hi in [(1702,30,4,np.inf),(1703,15,2,4)]:
        z=-impulse(x.close,atr,seg,duration).to_numpy()
        add(r,60,1,np.flatnonzero(e&(t.dt.hour.to_numpy()==23)&(z>=lo)&(z<hi)))
    valid={k:valid_entries(t,k) for k,d,ix in by.values()}
    def subset(ids):return {i:z for i,rs in events.items() if (z:=[v for v in rs if v[2] in ids])}
    def split(ev,priority=()):return [replay_raw(ev,a,b,valid,o,c,dates,priority) for a,b in zip(cuts[:-1],cuts[1:])]
    base=set(range(824));allids=base|elite
    # Rank individual V7 rules on training-only disjoint replay, no future eligibility.
    scores=[]
    for r in base-elite:
        k,d,ix=by[r];ev={int(i):[(k,d,r)] for i in ix if i<cuts[1]}
        m=replay_raw(ev,0,cuts[1],valid,o,c,dates)
        scores.append((m['metrics']['1']['expectancy'],r))
    scores.sort()
    report={'legacy_v7':[measure({i:z for i,rs in legacy.items() if (z:=[v for v in rs if v[2]<824])},a,b,o,c,dates) for a,b in zip(cuts[:-1],cuts[1:])],'raw_v7':split(subset(base)),'elite_only':split(subset(elite)),'A_add':split(subset(allids)),'B_priority':split(subset(allids),elite)}
    # Fixed removal fractions, select on training only by volume then quality.
    options=[]
    for fraction in (.1,.25,.5,.75):
        removed={r for _,r in scores[:int(len(scores)*fraction)]}
        ev=subset(allids-removed);m=replay_raw(ev,0,cuts[1],valid,o,c,dates,elite)
        options.append((fraction,removed,m))
    f,removed,m=max(options,key=lambda z:(z[2]['metrics']['0']['wr']>=.7 and z[2]['metrics']['2']['expectancy']>0 and z[2]['trades_per_day']>=10,z[2]['metrics']['1']['expectancy'],z[2]['trades_per_day']))
    report['C_replace']=split(subset(allids-removed),elite)
    save('v16-hybrid',dict(mode='v16-hybrid',scenarios=report,removed_fraction=f,removed_ranks=sorted(removed),elite=sorted(elite),training_options=[dict(fraction=f,metrics=m) for f,_,m in options],limitations=['registry historically selected on all splits','raw replay differs from legacy gap filtering and deduplication','priority only among simultaneous signals, no preemption','no new strategies or expiry tuning']))
if __name__=='__main__':main()
