import csv
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hydra_demo.engine import Signal, Outcome
from hydra_demo.runtime import CandidateMonitor
import hydra_demo.runtime as runtime


class DailyBackfillTests(unittest.TestCase):
    def test_backfill_is_separate_idempotent_and_excluded_from_forward_stats(self):
        started = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)

        signals = [
            Signal(
                "CAND-001", "Test candidate", "CALL",
                "2026-11-27T09:55:00+00:00",
                "2026-11-27T09:56:00+00:00",
                5, 1.1000, "historical test"
            ),
            Signal(
                "CAND-008", "Test candidate 2", "PUT",
                "2026-11-27T10:55:00+00:00",
                "2026-11-27T10:56:00+00:00",
                5, 1.1010, "historical test"
            ),
        ]

        candles = [
            SimpleNamespace(timestamp=datetime(2026, 11, 27, h, m, tzinfo=timezone.utc))
            for h, m in [(8, 0), (9, 0), (10, 0), (11, 0), (12, 0)]
        ]

        def fake_resolve(_candles, pending, payout):
            results = []
            for signal in pending:
                results.append(Outcome(
                    signal.candidate_id,
                    signal.signal_time,
                    signal.entry_time,
                    "2026-11-27T11:00:00+00:00",
                    signal.direction,
                    signal.entry_reference,
                    signal.entry_reference + 0.001,
                    "WIN",
                    payout,
                    payout
                ))
            return results

        fake_regime = SimpleNamespace(
            name="TEST_REGIME",
            confidence=1.0,
            details={}
        )

        with tempfile.TemporaryDirectory() as folder:
            monitor = CandidateMonitor(folder, started_at=started)

            with (
                patch.object(runtime, "candidate_signals", return_value=signals),
                patch.object(runtime, "classify_regime", return_value=fake_regime),
                patch.object(runtime, "resolve_outcomes", side_effect=fake_resolve),
                patch.object(runtime, "select_candidate", return_value=(None, "WAIT")),
            ):
                first = monitor.process(
                    candles,
                    feed_ok=True,
                    completed_candles=candles,
                    allow_new_signals=False
                )

                self.assertEqual(first["historical_new_signals"], 2)
                self.assertEqual(first["historical_new_outcomes"], 2)
                self.assertEqual(first["new_signals"], 0)
                self.assertEqual(first["new_outcomes"], 0)
                self.assertEqual(first["new_signal_records"], [])

                second = monitor.process(
                    candles,
                    feed_ok=True,
                    completed_candles=candles,
                    allow_new_signals=False
                )

                self.assertEqual(second["historical_new_signals"], 0)
                self.assertEqual(second["historical_new_outcomes"], 0)

            historical_signals = Path(folder) / "historical_signals.csv"
            historical_outcomes = Path(folder) / "historical_outcomes.csv"

            with historical_signals.open(newline="", encoding="utf-8") as f:
                signal_rows = list(csv.DictReader(f))

            with historical_outcomes.open(newline="", encoding="utf-8") as f:
                outcome_rows = list(csv.DictReader(f))

            self.assertEqual(len(signal_rows), 2)
            self.assertEqual(len(outcome_rows), 2)
            self.assertFalse((Path(folder) / "candidate_signals.csv").exists())
            self.assertFalse((Path(folder) / "candidate_outcomes.csv").exists())
            self.assertEqual(monitor._forward_stats(), [])

        print("PASS: historical backfill, outcome resolution, idempotency and forward isolation")


if __name__ == "__main__":
    unittest.main()
