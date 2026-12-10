"""MB3: fixed recovery mechanism audit, no optimization or admission."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from stage42 import load,HISTORY
from market_atlas import classify
from market_atlas_v2 import valid_entries
from market_behavior_mb2 import impulse
from stage41 import stats
def replay(ix,h,a,b,valid,o,c):
    busy=a;out=[];censored=0
    for i in ix:
        if i<a or i<busy or i+h>=b:continue
        busy=i+h
        if not valid[i]:censored+=1;continue
        out.append(c[i+h]-o[i+1])
    v=np.asarray(out)
    return dict(n=len(v),censored=censored,stress={str(p):stats(np.sign(v-p*.0001)) for p in (0,.5,1,2)})
def main():
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    labels,_,eligible=classify(x,t);e=eligible.to_numpy();hour=t.dt.hour.to_numpy()
    seg=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum()
    atr=(x.high-x.low).groupby(seg).transform(lambda s:s.shift().rolling(60,min_periods=60).mean()).replace(0,np.nan)
    cuts=[0,n//2,3*n//4,n];bounds=list(zip(cuts[:-1],cuts[1:]))
    rules=[(30,4,np.inf,60),(15,4,np.inf,31),(15,2,4,60),(30,2,4,60),(3,2,4,59),(1,4,np.inf,37)]
    report=[]
    for duration,lo,hi,h in rules:
        z=-impulse(x.close,atr,seg,duration).to_numpy()
        base=e&(z>=lo)&(z<hi)
        valid=valid_entries(t,h)
        # Fixed diagnostic contrasts, not candidate selection.
        path=x.close.groupby(seg).diff().abs().groupby(seg).transform(lambda s:s.rolling(duration,min_periods=duration).sum()).to_numpy()
        eff=np.divide(z*atr.to_numpy(),path,out=np.zeros(n),where=path>0)
        for ctx,cm in [('23',hour==23),('outside23',hour!=23)]:
            for shape,sm in [('all',e),('efficient',eff>=.7),('mixed',eff<.7),('downtrend',labels['trend_down_strong'].to_numpy()),('other',~labels['trend_down_strong'].to_numpy())]:
                ix=np.flatnonzero(base&cm&sm)
                report.append(dict(duration=duration,lo=lo,hi=None if np.isinf(hi) else hi,expiry=h,context=ctx,shape=shape,splits=[replay(ix,h,a,b,valid,o,c) for a,b in bounds]))
    out=Path('research/results/market-behavior-mb3');out.mkdir(parents=True,exist_ok=True)
    result=dict(mode='market-behavior-mb3',rules=report,independent_validation=False,limitations=['fixed horizons from MB2; no new tuning','efficiency threshold .7 descriptive choice','one position per rule not joint portfolio','future gaps censored after entry selection','no tick execution evidence'])
    (out/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps(result,allow_nan=False))
if __name__=='__main__':main()
