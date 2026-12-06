"""Stage 39: instrument unchanged stage 37 screening with durable per-rule records."""
import hashlib
import json
import sqlite3
from pathlib import Path
from stage38 import fingerprint, DATA, OUT

SOURCE = Path(__file__).with_name("wave5_screen.py")
def main():
    OUT.mkdir(exist_ok=True)
    source = SOURCE.read_text(encoding="utf-8")
    version = fingerprint(DATA) + ":" + fingerprint(SOURCE) + ":" + fingerprint(Path(__file__))
    db = sqlite3.connect(OUT / "stage39.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS evaluations (id TEXT PRIMARY KEY, version TEXT, definition TEXT, metrics TEXT, status TEXT, reason TEXT)")
    def evaluate(k, state, direction, pair, compute):
        definition = json.dumps([k, str(state), direction, sorted([list(z[1:4]) for z in pair])], sort_keys=True)
        key = hashlib.sha256((version + definition).encode()).hexdigest()
        row = db.execute("SELECT metrics FROM evaluations WHERE id=?", (key,)).fetchone()
        if row:
            return json.loads(row[0])
        metrics = compute()
        reasons = []
        for j in [0,1]:
            if metrics[0][j]['stats']['n'] < [100,50][j]: reasons.append(f"partition {j}: sample")
            if metrics[0][j]['stats']['wr'] < .57: reasons.append(f"partition {j}: nominal win rate")
            if metrics[1][j]['stats']['wr'] < .55: reasons.append(f"partition {j}: stressed win rate")
            if metrics[2][j]['stats']['expectancy'] <= 0: reasons.append(f"partition {j}: stressed expectancy")
        passed = metrics[0][2]['stats']['n']>=50 and metrics[0][2]['stats']['wr']>=.57 and metrics[1][2]['stats']['wr']>=.55 and metrics[2][2]['stats']['expectancy']>0
        status = "rejected" if reasons else ("passed_historical" if passed else "failed_control")
        db.execute("INSERT INTO evaluations VALUES (?,?,?,?,?,?)", (key,version,definition,json.dumps(metrics),status,"; ".join(reasons) or ("historical control failed" if not passed else "")))
        db.commit()
        return metrics
    start = "    metrics=[]\n    for pip in [0,.5,1,2]:\n     raw['TMP37']"
    end = "    if any(metrics[0][j]"
    assert source.count(start)==1
    a = source.index(start)
    b = source.index(end,a)
    original = source[a:b]
    replacement = "    def compute39():\n" + "".join(" "+line+"\n" for line in original.splitlines()) + "     return metrics\n    metrics=evaluate39(k,state,direction,pair,compute39)\n"
    instrumented = source[:a]+replacement+source[b:]
    exec(compile(instrumented,str(SOURCE),"exec"),{"__name__":"__main__","evaluate39":evaluate})
    counts = dict(db.execute("SELECT status, COUNT(*) FROM evaluations WHERE version=? GROUP BY status",(version,)))
    report = json.loads((OUT/"margin_37.json").read_text())
    assert sum(counts.values()) <= report["tested"]
    assert counts.get("passed_historical",0) <= report["passed"]
    (OUT/"stage39.json").write_text(json.dumps({"run":39,"counts":counts,"tested":report["tested"],"historical_control_reused":True,"production_changes":False},indent=2))
    db.close()

if __name__ == "__main__":
    main()
