"""Stage 38: standalone research infrastructure smoke test, no trading."""
import hashlib
import json
import sqlite3
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "eurusd_research_clean.csv"
OUT = ROOT / "results"

def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()

def inspect_data():
    x = pd.read_csv(DATA)
    t = pd.to_datetime(x.iloc[:, 0], utc=True, errors="raise")
    if len(x) < 4 or not t.is_unique or not t.is_monotonic_increasing or t.isna().any():
        raise ValueError("Invalid chronological dataset")
    return {"candles": len(x), "first": str(t.iloc[0]), "last": str(t.iloc[-1]),
            "cuts": [0, len(x)//2, 3*len(x)//4, len(x)]}

def run():
    OUT.mkdir(exist_ok=True)
    key = fingerprint(DATA) + ":" + fingerprint(Path(__file__))
    with sqlite3.connect(OUT / "stage38.sqlite") as db:
        db.execute("CREATE TABLE IF NOT EXISTS checkpoints (key TEXT PRIMARY KEY, result TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS candidates (id TEXT PRIMARY KEY, definition TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL)")
        row = db.execute("SELECT result FROM checkpoints WHERE key=?", (key,)).fetchone()
        result = json.loads(row[0]) if row else inspect_data()
        db.execute("INSERT OR IGNORE INTO checkpoints VALUES (?,?)", (key, json.dumps(result)))
        count = db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
    report = {"run": 38, "scope": "infrastructure smoke test", "dataset": result,
              "fingerprint": key, "checkpoint_reused": bool(row), "registry_count": count,
              "independent_new_data": False, "production_changes": False}
    temp = OUT / "stage38.tmp"
    temp.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temp.replace(OUT / "stage38.json")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    run()
