"""Analyze saved MB2 maps, no new signal search or admission."""
import json
from pathlib import Path
from collections import defaultdict
def main():
    rows=[json.loads(s) for s in next(Path('mb2-input').rglob('maps.jsonl')).read_text().splitlines()]
    assert len(rows)==6240
    groups=defaultdict(list)
    for r in rows:
        m=r['splits'][0]['disjoint']
        if m['n']<100:continue
        for d in ('up','down'):
            groups[r['context']].append((m[d],m['n'],-r['horizon'],d,r))
    records=[]
    for key,v in groups.items():
        _,_,_,d,r=max(v,key=lambda z:z[:4])
        parts=[s['disjoint'] for s in r['splits']]
        records.append(dict(context=key,horizon=r['horizon'],direction=d,splits=parts,
            minimum_probability=min(s[d] for s in parts) if all(s['n'] for s in parts) else None,
            sufficient=all(s['n']>=n for s,n in zip(parts,(100,50,50))),
            signed_mean=[s['mean_pips']*(1 if d=='up' else -1) if s['n'] else None for s in parts]))
    ranked=sorted([r for r in records if r['sufficient']],key=lambda r:(-r['splits'][0][r['direction']],r['context']))
    stable=[r for r in ranked if r['minimum_probability']>=.60 and min(r['signed_mean'])>0]
    out=Path('research/results/mb2-analysis');out.mkdir(parents=True,exist_ok=True)
    report=dict(mode='mb2-analysis',maps=len(rows),nominated=len(records),sufficient=len(ranked),stable60=stable,training_top=ranked[:20],all_nominations=records,limitations=['one direction and horizon nominated per context using training only','60 percent descriptive threshold, not admission','historical control reused; no independent evidence','maps contain no adverse-slippage distributions, so stress cannot be inferred from mean','disjoint within each context only, not across contexts'])
    (out/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps({k:v for k,v in report.items() if k!='all_nominations'},allow_nan=False))
if __name__=='__main__':main()
