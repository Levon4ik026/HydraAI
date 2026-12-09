"""Passive capture of existing HYDRA_TICK stdout; no network or order API.
Input may be a live stream or an existing UTF-8 log. Receipt time is local
collector time, not broker receipt time. Preserve duplicates and arrival order.
"""
import argparse,csv,json,math,sys,uuid
from datetime import datetime,timezone
from pathlib import Path

FIELDS=('asset','quote_utc','captured_utc','price','capture_id','sequence','source')
def parse(line):
    prefix='HYDRA_TICK|'
    if not line.startswith(prefix): return None
    d=json.loads(line[len(prefix):])
    t=datetime.fromisoformat(d['time'])
    if t.utcoffset() is None: raise ValueError('missing timezone')
    p=float(d['price'])
    if not math.isfinite(p) or p<=0: raise ValueError('invalid price')
    return t.astimezone(timezone.utc).isoformat(),p

def capture(lines,path,source):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    session=uuid.uuid4().hex;written=rejected=0
    with path.open('a+',encoding='utf-8',newline='') as f:
        f.seek(0)
        first=f.readline().strip()
        if first and first!=','.join(FIELDS): raise ValueError('unexpected CSV schema')
        f.seek(0,2);w=csv.writer(f)
        if not first:w.writerow(FIELDS)
        for line in lines:
            try: row=parse(line)
            except (ValueError,TypeError,KeyError,OverflowError): rejected+=1;continue
            if row is None:continue
            written+=1
            w.writerow(('EURUSD',row[0],datetime.now(timezone.utc).isoformat(),row[1],session,written,source));f.flush()
    return dict(written=written,rejected=rejected,capture_id=session,source=source)

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.input:
        if a.input.resolve()==a.output.resolve():p.error('input and output must differ')
        with a.input.open(encoding='utf-8-sig',errors='replace') as f:report=capture(f,a.output,'log')
    else:report=capture(sys.stdin,a.output,'stdin')
    print(json.dumps(report),file=sys.stderr)
if __name__=='__main__':main()
