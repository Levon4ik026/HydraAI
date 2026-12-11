"""Verify the frozen runtime registry against the original artifact entries."""
import hashlib
import json
from pathlib import Path
import sys

ORIGINAL_WINNERS = ('47841d3e9d7e23ec932b40f399e51dd23c56aa49d2b2e2c2e53c7a1ece2714b0', '548343587ca1cec79cbb7a35665ffaa4942d2e2684f263f34ee0bfacb7804d8f')


def verify(paths, installed):
    records = []
    for path, digest, count in zip(paths, ORIGINAL_WINNERS, (360, 464), strict=True):
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest, path
        rows = json.loads(raw)
        assert len(rows) == count
        records.extend(rows)
    records.sort(key=lambda r: (-r["metrics"][2][0]["expectancy"],
                                -r["metrics"][0][0]["n"],
                                r["expiry"], r["direction"], r["labels"]))
    expected = [[r["expiry"], r["direction"], r["labels"]] for r in records]
    assert json.loads(installed.read_bytes()) == expected
    print("All 824 V7 candidate conditions, directions, expiries and ranks match.")


if __name__ == "__main__":
    verify([Path(arg) for arg in sys.argv[1:]], Path("hydra_demo/v7_candidates.json"))
