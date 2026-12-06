"""Stage 40: verify and export cached candidate evaluations without replaying screening."""
import json
import sqlite3
from pathlib import Path
import hashlib

def main():
    p=next(Path("registry").rglob("stage39.sqlite"))
    report=json.loads(next(Path("registry").rglob("stage39.json")).read_text())
    out=Path("research/results")
    out.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(p) as db:
        assert db.execute("pragma integrity_check").fetchone()[0]=="ok"
        rows=db.execute("select id,version,definition,metrics,status,reason from evaluations order by id").fetchall()
    assert rows
    versions={}
    with (out/"stage40-index.jsonl").open("w") as f:
        for key,version,definition,metrics,status,reason in rows:
            assert hashlib.sha256((version+definition).encode()).hexdigest()==key
            record=dict(id=key,version=version,definition=json.loads(definition),metrics=json.loads(metrics),status=status,reason=reason)
            f.write(json.dumps(record)+"\n")
            versions[version]=versions.get(version,0)+1
    assert max(versions.values())>=sum(report["counts"].values())
    (out/"stage40.json").write_text(json.dumps(dict(run=40,records=len(rows),versions=versions,screening_replayed=False,limitations=["cached evaluations only; feature context not restored"]),indent=2))
if __name__=="__main__":
    main()
