"""Market State Engine V2: separate background from local events.
Reuse Atlas definitions; no outcome-based fitting, no live trading changes.
"""
import numpy as np
import pandas as pd
REGIMES=('trend_up_strong','trend_down_strong','trend_up_weak','trend_down_weak','trend_neutral')
WIDTHS=('range_narrow','range_medium','range_wide')
VOLS=('vol_low','vol_normal','vol_high','vol_extreme')
PHASES=('trend_start','trend_end','trend_accelerating','trend_decelerating','pullback_shallow','pullback_deep','pullback_recovery','impulse_exhaustion_proxy','reversal_proxy')
def exclusive(labels,keys,eligible):
    result=np.full(len(labels),'unknown',dtype=object)
    m=labels[list(keys)].to_numpy(dtype=bool)
    assert np.array_equal(m.sum(axis=1),eligible.astype(int))
    for j,key in enumerate(keys):result[m[:,j]]=key
    return result
def layers(x,t,labels,catalog,eligible):
    """At signal close i, background is from completed minute i-1;
    local event and position are from i. No crossing gaps or weekends.
    Multiple phases/events may coexist rather than compete for a priority.
    """
    eligible=np.asarray(eligible,dtype=bool)
    segment=(t.diff().ne(pd.Timedelta(minutes=1))|t.dt.dayofweek.ge(5)).cumsum().to_numpy()
    prior=np.r_[False,eligible[:-1]] & eligible & np.r_[False,segment[1:]==segment[:-1]]
    def previous(a):
        return np.where(prior,np.concatenate((np.array(['unknown'],dtype=object),a[:-1])),'unknown')
    regime=previous(exclusive(labels,REGIMES,eligible))
    width=previous(exclusive(labels,WIDTHS,eligible))
    volatility=previous(exclusive(labels,VOLS,eligible))
    # Previous 60 candles form the reference range; position measured at i close.
    hi=x.high.groupby(segment).transform(lambda s:s.shift().rolling(60,min_periods=60).max())
    lo=x.low.groupby(segment).transform(lambda s:s.shift().rolling(60,min_periods=60).min())
    loc=((x.close-lo)/(hi-lo).replace(0,np.nan)).to_numpy()
    position=np.full(len(x),'unknown',dtype=object)
    for name,m in [('below',loc<0),('lower_edge',(loc>=0)&(loc<=.25)),('center',(loc>.25)&(loc<.75)),('upper_edge',(loc>=.75)&(loc<=1)),('above',loc>1)]:
        position[prior&m]=name
    phases=labels[[k+'_'+d for k in PHASES for d in ('up','down')]].copy()
    phases.loc[~prior,:]=False
    events=labels[[k for k,v in catalog.items() if v['kind']=='event' and k not in phases.columns]].copy()
    events.loc[~prior,:]=False
    flat_medium=(regime=='trend_neutral')&(width=='range_medium')
    return dict(eligible=prior,regime=regime,width=width,volatility=volatility,position=position,phases=phases,events=events,flat_medium=flat_medium)
def restrict_layer(s,mask):
    return s[mask[s[:,0]]]
