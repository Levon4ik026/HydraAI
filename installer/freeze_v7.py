"""Freeze the original V3 + V6 registry used by market_atlas_v7.py."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

SOURCES = (
    (360, "2036ce844efc64f25129e201fb5f49d8c37ded23eefc05a079d9fb4e3395f2a0"),
    (464, "8f84533201a2b8e14cf4868c5edb559a4cf808f2283b9ecb04a79956a40a3021"),
)


def freeze(paths):
    rows = []
    for path, (count, digest) in zip(paths, SOURCES, strict=True):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected GitHub artifact: {path}")
        with ZipFile(path) as archive:
            winners = json.loads(archive.read("winners.json"))
        if len(winners) != count:
            raise ValueError(f"Unexpected candidate count: {path}")
        rows.extend(winners)
    rows.sort(key=lambda r: (-r["metrics"][2][0]["expectancy"],
                             -r["metrics"][0][0]["n"],
                             r["expiry"], r["direction"], r["labels"]))
    return [[r["expiry"], r["direction"], r["labels"]] for r in rows]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path, nargs=2)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(freeze(args.artifacts), separators=(",", ":")) + "\n",
                           encoding="utf-8", newline="\n")
