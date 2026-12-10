"""MC1: coverage of existing strategies by disjoint primary market state.
Descriptive audit only, no retrospective admission or new strategy search.
"""
import json
from pathlib import Path
import numpy as np
from market_atlas_shared import prepare,replay
from market_atlas import classify,HISTORY
from stage42 import load
from stage41 import stats

OUT=Path('research/results/market-coverage-mc1')
PORTFOLIOS={'V8':(0,1),'V15':(840,873)}
# Fixed precedence: event labels win over slower background regimes.
# Quality states are excluded; residual eligible minutes are explicitly assigned.
# Each entry minute gets exactly one state; secondary labels remain available.
PRIORITY=(
 'breakout_retest','breakout_return','failed_breakout_observed','breakout_observed',
 'reversal_proxy','impulse_exhaustion_proxy','pullback_recovery',
 'trend_start','trend_end','pullback_deep','pullback_shallow','impulse',
 'trend_accelerating','trend_decelerating',
)
UNDIRECTED=('volatility_release','volatility_squeeze','range_contracting','range_expanding')
BACKGROUND=('trend_up_strong','trend_down_strong','trend_up_weak','trend_down_weak')
STATES=tuple(k+'_'+d for k in PRIORITY for d in ('up','down'))+UNDIRECTED+BACKGROUND+('flat_narrow','flat_medium','flat_wide','other_eligible')
def primary(labels,eligible):
    state=np.full(len(labels),'unclassified',dtype=object)
    state[eligible]='other_eligible'
    def assign(key,m):
        state[(state=='other_eligible')&m&eligible]=key
    for k in PRIORITY:
        for d in ('up','down'):
            key=k+'_'+d;assign(key,labels[key].to_numpy())
    for k in UNDIRECTED+BACKGROUND:assign(k,labels[k].to_numpy())
    for k in ('narrow','medium','wide'):
        assign('flat_'+k,labels['trend_neutral'].to_numpy()&labels['range_'+k].to_numpy())
    return state

def split_metrics(trades,o,c):
    moves=np.asarray([d*(c[i+h]-o[i+1]) for i,h,d,_ in trades],dtype=float)
    return {str(p):stats(np.sign(moves-p*.0001)) for p in (0,.5,1,2)}
def strict(m,n):
    return m['0']['n']>=n and m['0']['wr']>=.70 and m['0.5']['wr']>=.55 and m['1']['expectancy']>0 and m['2']['expectancy']>0

def main():
    x,dates,cuts,events,rows,o,c=prepare()
    _,t=load(HISTORY);labels,atlas,eligible=classify(x,t)
    state=primary(labels,eligible.to_numpy())
    assert len(set(state)-{'unclassified'}-set(STATES))==0
    bounds=list(zip(cuts[:-1],cuts[1:]))
    days=[len(set(dates[a:b][dates[a:b].dayofweek<5].date)) for a,b in bounds]
    by={}
    for i,rs in events.items():
        for h,d,r in rs:by.setdefault(r,[]).append((i,h,d,r))
    # Reproduce historical portfolios with original precedence, then attribute actual
    # nonoverlapping trades to state. Do not separately trade every label.
    portfolios={}
    for key,ranks in PORTFOLIOS.items():
        ev={i:[v for v in rs if v[2] in ranks] for i,rs in events.items() if any(v[2] in ranks for v in rs)}
        chosen=[replay(ev,a,b)[0] for a,b in bounds]
        portfolios[key]=chosen
    assert sum(map(len,portfolios['V8']))==438
    assert sum(map(len,portfolios['V15']))==254
    assert sum(split_metrics(z,o,c)['0']['wins'] for z in portfolios['V8'])==308
    assert sum(split_metrics(z,o,c)['0']['wins'] for z in portfolios['V15'])==199
    # Registry inventory: no retrospective best rule selection. Count distinct rules
    # with at least one entry in state, and candidates with all entry labels compatible.
    associations={k:set() for k in STATES}
    for rank,rs in by.items():
        for k in set(state[np.asarray([v[0] for v in rs],int)]):
            if k in associations:associations[k].add(rank)
    # Map original SL1 strategies by primary state's semantic family.
    library=json.loads(Path('research/strategy_library_sl1.json').read_text())['entries']
    family={
      'breakout_retest':('breakout','level'),'breakout_return':('breakout','level','reversal'),
      'failed_breakout_observed':('breakout','level','range'),'breakout_observed':('breakout','compression'),
      'reversal_proxy':('reversal','transition'),'impulse_exhaustion_proxy':('reversal','impulse'),
      'pullback_recovery':('correction','trend'),'trend_start':('trend','transition'),
      'trend_end':('transition','reversal'),'pullback_deep':('correction',),'pullback_shallow':('correction',),
      'impulse':('impulse','breakout'),'trend_accelerating':('trend','impulse'),'trend_decelerating':('correction','reversal'),
      'volatility_release':('compression','breakout'),'volatility_squeeze':('compression',),
      'range_contracting':('compression','range'),'range_expanding':('breakout','impulse'),
      'trend_up_strong':('trend','correction'),'trend_down_strong':('trend','correction'),
      'trend_up_weak':('trend','transition'),'trend_down_weak':('trend','transition'),
      'flat_narrow':('range','compression'),'flat_medium':('range','level'),'flat_wide':('range','level'),
      'other_eligible':()
    }
    coverage=[]
    for k in STATES:
        f=family.get(k,family.get(k.rsplit('_',1)[0],()))
        record=dict(state=k,minutes=[int((state[a:b]==k).sum()) for a,b in bounds],
          registry_rules_with_signals=len(associations[k]),registry_ranks=sorted(associations[k]),
          related_library_concepts=[v['id'] for v in library if v['atlas_family'] in f and v['id']!='FX28'],
          portfolios={})
        for name,parts in portfolios.items():
            ms=[split_metrics([v for v in z if state[v[0]]==k],o,c) for z in parts]
            record['portfolios'][name]=dict(splits=ms,
              trades_per_day=sum(m['0']['n'] for m in ms)/sum(days),
              historical_70_screen=all(strict(m,n) for m,n in zip(ms,(100,50,50))))
        record['historical_covered']=any(v['historical_70_screen'] for v in record['portfolios'].values())
        record['independently_covered']=False
        coverage.append(record)
    # Count exact overlap and union of original portfolio signal minutes, not sum of frequencies.
    a={i for i,rs in events.items() if any(v[2] in PORTFOLIOS['V8'] for v in rs)}
    b={i for i,rs in events.items() if any(v[2] in PORTFOLIOS['V15'] for v in rs)}
    union={i:[v for v in rs if v[2] in PORTFOLIOS['V8']+PORTFOLIOS['V15']] for i,rs in events.items() if i in a|b}
    union_metrics=[split_metrics(replay(union,l,r)[0],o,c) for l,r in bounds]
    # Prioritize by exposure, not observed win rate. No promise of trading opportunities.
    queue=sorted((r for r in coverage if not r['historical_covered'] and sum(r['minutes'])>0),key=lambda r:-sum(r['minutes']))
    report=dict(mode='market-coverage-mc1',atlas_labels=len(atlas),primary_states=len(STATES),eligible_minutes=int(eligible.sum()),
        unclassified_minutes=int((state=='unclassified').sum()),registry_unique_rules=len(by),
        historical_covered=[r['state'] for r in coverage if r['historical_covered']],independent_covered=[],
        portfolio_ranks={k:list(v) for k,v in PORTFOLIOS.items()},
        portfolio_definitions={str(r):{k:rows[r][k] for k in ('labels','direction','expiry')} for r in PORTFOLIOS['V8']+PORTFOLIOS['V15']},
        portfolio_totals={k:[split_metrics(z,o,c) for z in v] for k,v in portfolios.items()},
        overlap=dict(v8_signal_minutes=len(a),v15_signal_minutes=len(b),intersection=len(a&b),union=len(a|b),combined_replay=union_metrics),
        coverage=coverage,priority_queue=[r['state'] for r in queue],
        independent_validation=False,orders_enabled=False,production_changes=False,
        limitations=['primary state hierarchy fixed by researcher; not exhaustive market ontology','97 original atlas labels overlap; 40 primary states are a proposed partition','historical portfolio ranks originally selected using reused control outcomes','registry signals include retrospective gap validity from original prepare; descriptive attribution only','related SL1 concepts are semantic suggestions, not qualified strategies','strict state coverage requires 100/50/50 trades and 70 percent nominal WR in each split plus existing stress gates','no new strategies tuned or admitted'])
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    # Compact CI output; full state and candidate inventory in artifact.
    print(json.dumps({**{k:v for k,v in report.items() if k!='coverage'},'coverage':[{'state':r['state'],'minutes':r['minutes'],'registry_rules':r['registry_rules_with_signals'],'related':r['related_library_concepts'],'portfolio':{k:{'n':sum(m['0']['n'] for m in v['splits']),'wins':sum(m['0']['wins'] for m in v['splits']),'historical_70_screen':v['historical_70_screen']} for k,v in r['portfolios'].items()}} for r in coverage]},allow_nan=False),flush=True)
if __name__=='__main__':main()
