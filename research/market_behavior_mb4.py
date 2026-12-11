"""MB4: continuation of established trend, fixed causal event definitions."""
import json
from pathlib import Path
import numpy as np
from market_behavior_mb3 import load,HISTORY,classify,valid_entries,stats
def replay(ix,d,h,a,b,valid,o,c):
    busy=a;v=[];censored=0
    for i in ix:
        if i<a or i<busy or i+h>=b:continue
        busy=i+h
        if not valid[i]:censored+=1;continue
        v.append(d*(c[i+h]-o[i+1]))
    v=np.asarray(v)
    return dict(n=len(v),censored=censored,stress={str(p):stats(np.sign(v-p*.0001)) for p in (0,.5,1,2)})
def gate(m,n):
    s=m['stress']
    return m['n']>=n and s['0']['wr']>=.7 and s['0.5']['wr']>=.55 and min(s['1']['expectancy'],s['2']['expectancy'])>0
def main():
    x,t=load(HISTORY);n=len(t);o=x.open.to_numpy();c=x.close.to_numpy()
    l,_,eligible=classify(x,t);e=eligible.to_numpy()&(t.dt.hour.to_numpy()!=23)
    cuts=[0,n//2,3*n//4,n];valid={h:valid_entries(t,h) for h in range(1,61)}
    rows=[]
    for side,d in [('up',1),('down',-1)]:
        for strength in ['strong','weak']:
            trend=l['trend_'+side+'_'+strength].to_numpy()
            prior=np.r_[False,trend[:-1]]
            for event in ['trend_accelerating','pullback_recovery','breakout_held','impulse']:
                signal=l[event+'_'+side].to_numpy()
                ix=np.flatnonzero(e&trend&prior&signal&~np.r_[False,signal[:-1]])
                trials=[(h,replay(ix,d,h,0,cuts[1],valid[h],o,c)) for h in valid]
                sufficient=[(h,m) for h,m in trials if m['n']>=100]
                if not sufficient:
                    rows.append(dict(side=side,strength=strength,event=event,raw=len(ix),status='insufficient'));continue
                h,m=max(sufficient,key=lambda z:(gate(z[1],100),min(z[1]['stress'][p]['expectancy'] for p in ('1','2')),z[1]['n'],-z[0]))
                splits=[m]+[replay(ix,d,h,a,b,valid[h],o,c) for a,b in zip(cuts[1:-1],cuts[2:])]
                rows.append(dict(side=side,strength=strength,event=event,raw=len(ix),expiry=h,splits=splits,passed=all(gate(m,k) for m,k in zip(splits,[100,50,50]))))
    result=dict(mode='market-behavior-mb4',rules=rows,training_trials=960,independent_validation=False,limitations=['outside23 only','fixed atlas event onset and prior trend','training-only expiry nomination','one position per rule','historical archive reused'])
    out=Path('research/results/market-behavior-mb4');out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps(result,allow_nan=False))
if __name__=='__main__':main()
