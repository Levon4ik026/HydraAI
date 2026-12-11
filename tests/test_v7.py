from datetime import datetime, timedelta, timezone

from hydra_demo.feed_status import publish_feed_status, ready_session
from hydra_demo.v7 import Candidate, candidates, choose, evaluate, market_window_open


def test_opposing_signals_cancel_and_priority_determines_expiry():
    first = Candidate(5, 42, "CALL", ("trend_neutral",))
    second = Candidate(42, 3, "CALL", ("trend_neutral",))
    opposite = Candidate(50, 60, "PUT", ("trend_neutral",))
    assert choose([second, first]) == first
    assert choose([second, first, opposite]) is None


def test_uses_only_closed_candles_in_contiguous_window():
    entry = datetime(2026, 11, 30, 12, 17, tzinfo=timezone.utc)
    bars = [dict(time=entry-timedelta(minutes=i), open=1.1, high=1.101,
                 low=1.099, close=1.1+i/1e7) for i in range(310, 0, -1)]
    assert evaluate(bars + [dict(bars[-1], time=entry)], entry)[0] is None
    assert evaluate(bars[:-11] + bars[-10:], entry)[0] is None
    assert evaluate(bars, entry) == evaluate(bars[-299:], entry)


def test_portfolio_uses_real_registry_labels():
    from hydra_demo.v7_atlas import classify
    import pandas as pd

    times = pd.Series(pd.date_range("2026-11-30 04:00", periods=300, freq="min", tz="UTC"))
    frame = pd.DataFrame([dict(open=1.1, high=1.101, low=1.099, close=1.1001)] * len(times))
    labels, _, _ = classify(frame, times)
    assert {label for row in candidates() for label in row.labels} <= set(labels.columns)


def test_no_entry_across_friday_close_or_sunday_reopen():
    friday = datetime(2026, 12, 11, 21, 58, tzinfo=timezone.utc)
    assert market_window_open(friday, 2)
    assert not market_window_open(friday, 3)
    assert not market_window_open(friday + timedelta(days=2, minutes=5), 1)


def test_recovery_revokes_previous_session(tmp_path, monkeypatch):
    marker = tmp_path / "session.json"
    monkeypatch.setenv("HYDRA_V7_FEED_MARKER", str(marker))
    publish_feed_status({"status": "CONNECTED", "time": "before"})
    assert ready_session() == "before"
    publish_feed_status({"status": "DISCONNECTED", "time": "disconnected"})
    assert ready_session() is None
    publish_feed_status({"status": "CONNECTING", "time": "recovering"})
    assert ready_session() is None
    publish_feed_status({"status": "CONNECTED", "time": "after"})
    assert ready_session() == "after"
