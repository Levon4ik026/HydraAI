"""Evaluate the frozen V7 portfolio on closed EURUSD M1 candles."""

from dataclasses import dataclass
from datetime import timedelta, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from .market_calendar import is_weekend_closed

# Four closed H1 bars and up to 59 partial M1 bars. The feed gates separately
# on 275 current-session candles and can page further back for H1 context.
from hydra_data_quality import LIVE_CONTEXT_MINUTES as CONTEXT_MINUTES
REGISTRY_PATH = Path(__file__).with_name("v7_candidates.json")


@dataclass(frozen=True)
class Candidate:
    rank: int
    expiry: int
    direction: str
    labels: tuple[str, ...]

    @property
    def id(self):
        return f"V7-{self.rank + 1:03}"


@lru_cache(maxsize=1)
def candidates():
    payload = REGISTRY_PATH.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(payload).hexdigest() != REGISTRY_SHA256:
        raise ValueError("V7 candidate registry failed its integrity check")
    rows = json.loads(payload)
    if len(rows) != 824:
        raise ValueError("V7 requires 824 candidates")
    return tuple(Candidate(rank, expiry, "CALL" if direction == 1 else "PUT", tuple(labels))
                 for rank, (expiry, direction, labels) in enumerate(rows))


@lru_cache(maxsize=1)
def contract():
    return {row.id: (row.direction, row.expiry) for row in candidates()}


def choose(rows):
    """Match original V7: opposing directions cancel; first priority wins."""
    if not rows or len({row.direction for row in rows}) != 1:
        return None
    return min(rows, key=lambda row: row.rank)


def market_window_open(entry, expiry):
    # The replay excludes entries spanning a future gap. In operation only
    # scheduled closure is knowable at entry. Broker timeframe checks follow.
    end = entry + timedelta(minutes=expiry - 1)
    return (entry.astimezone(timezone.utc).weekday() < 5
            and end.astimezone(timezone.utc).weekday() < 5
            and not is_weekend_closed(entry) and not is_weekend_closed(end))


def evaluate(candles, entry):
    import pandas as pd
    from .v7_atlas import classify

    recent = candles[-CONTEXT_MINUTES:]
    times = pd.to_datetime([bar["time"] for bar in recent], utc=True).to_series(index=range(len(recent)))
    if times.empty or times.iloc[-1] != entry - timedelta(minutes=1):
        return None, "Ожидание закрытой свечи M1"
    frame = pd.DataFrame([{key: float(bar[key]) for key in ("open", "high", "low", "close")}
                          for bar in recent])
    labels, _, eligible = classify(frame, times)
    if not bool(eligible.iloc[-1]):
        return None, "Недостаточно данных для условий V7"
    active = {label for label, on in labels.iloc[-1].items() if on}
    supported_windows = {expiry for expiry in {row.expiry for row in candidates()}
                         if market_window_open(entry, expiry)}
    rows = [row for row in candidates() if row.expiry in supported_windows
            and active.issuperset(row.labels)]
    selected = choose(rows)
    if selected:
        return selected, ", ".join(selected.labels)
    return None, "Встречные сигналы V7" if rows else "Условия входа V7 не выполнены"

REGISTRY_SHA256 = "fdafd30d1c12ca7774f1b3c60407eddd793a126d34728a1902edcd0f886a4503"
