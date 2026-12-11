"""Offline regression tests for reconnect data gates; no broker connection."""
import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from hydra_data_quality import load_and_check, completed_window_ready

NOW = datetime(2026, 11, 30, 12, 0, 5, tzinfo=timezone.utc)
BOUNDARY = NOW.replace(second=0)
FIELDS = ("datetime_utc", "open", "high", "low", "close")

def rows(count=275):
    return [
        dict(datetime_utc=(BOUNDARY-timedelta(minutes=count-i)).isoformat(),
             open="1.10000", high="1.10020", low="1.09980", close="1.10010")
        for i in range(count)
    ]

class ConnectionSafetyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "candles.csv"

    def load(self, records):
        with self.path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)
        return load_and_check(self.path, now=NOW)

    def test_complete_recovery_window_ready(self):
        self.assertTrue(completed_window_ready(self.load(rows()), NOW))

    def test_fresh_but_missing_latest_minute_blocked(self):
        quality = self.load(rows()[:-1])
        self.assertEqual(quality["status"], "FRESH")
        self.assertFalse(completed_window_ready(quality, NOW))

    def test_gap_in_last_275_blocked_then_repaired(self):
        records = rows(276)
        quality = self.load(records[:20]+records[21:])
        self.assertEqual(quality["status"], "FRESH")
        self.assertFalse(completed_window_ready(quality, NOW))
        self.assertTrue(completed_window_ready(self.load(records), NOW))

    def test_missing_older_minute_outside_window_allowed(self):
        records = rows(280)
        self.assertTrue(completed_window_ready(self.load(records[:1]+records[2:]), NOW))

    def test_conflicting_duplicates_block(self):
        records = rows()
        records.append(dict(records[-1], close="1.10015"))
        quality = self.load(records)
        self.assertEqual(quality["status"], "INVALID")
        self.assertEqual(quality["report"]["conflicting_duplicates"], 1)
        self.assertFalse(completed_window_ready(quality, NOW))

    def test_identical_duplicates_deduplicated(self):
        records = rows()
        quality = self.load(records + [records[-1].copy()])
        self.assertEqual(quality["report"]["duplicates"], 1)
        self.assertTrue(completed_window_ready(quality, NOW))

    def test_non_aligned_minute_blocked(self):
        records = rows()
        records[-1]["datetime_utc"] = (BOUNDARY-timedelta(seconds=59)).isoformat()
        self.assertEqual(self.load(records)["status"], "INVALID")

    def test_unfinished_candle_blocks_readiness(self):
        records = rows()
        records.append(dict(records[-1], datetime_utc=BOUNDARY.isoformat()))
        self.assertFalse(completed_window_ready(self.load(records), NOW))

    def test_stale_cached_window_blocks_after_minute_rollover(self):
        quality = self.load(rows())
        self.assertFalse(completed_window_ready(quality, NOW+timedelta(minutes=1)))

    def test_invalid_encoding_is_reported(self):
        self.path.write_bytes(b"\xff\xfe\xff")
        quality = load_and_check(self.path, now=NOW)
        self.assertEqual(quality["status"], "INVALID")
        self.assertFalse(completed_window_ready(quality, NOW))

    def test_no_data_or_naive_clock_blocks(self):
        self.assertFalse(completed_window_ready(None, NOW))
        self.assertFalse(completed_window_ready(self.load(rows()), NOW.replace(tzinfo=None)))

    def write_revisions(self, records, name="candles_revision_log.csv"):
        path = self.path.with_name(name)
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=("datetime_utc", "field", "old_value", "server_value"))
            writer.writeheader()
            writer.writerows(records)

    def test_revision_conflict_blocks_archive(self):
        records = rows()
        self.write_revisions([dict(datetime_utc=records[0]["datetime_utc"], field="close",
                                   old_value="1.10010", server_value="1.10015")])
        quality = self.load(records)
        self.assertEqual(quality["status"], "INVALID")
        self.assertEqual(quality["report"]["revision_conflict_minutes"], 1)

    def test_revision_outside_archive_does_not_block(self):
        self.write_revisions([dict(datetime_utc=(BOUNDARY-timedelta(days=1)).isoformat(),
                                   field="close", old_value="1.1", server_value="1.2")])
        self.assertTrue(completed_window_ready(self.load(rows()), NOW))

    def test_unrelated_archive_revision_log_ignored(self):
        records = rows()
        self.write_revisions([dict(datetime_utc=records[0]["datetime_utc"], field="close",
                                   old_value="1.1", server_value="1.2")], name="candle_revision_log.csv")
        self.assertTrue(completed_window_ready(self.load(records), NOW))

    def test_legacy_revision_log_is_checked(self):
        self.path = self.path.with_name("eurusd_guest_candles.csv")
        records = rows()
        self.write_revisions([dict(datetime_utc=records[-1]["datetime_utc"], field="close",
                                   old_value="1.1", server_value="1.2")], name="candle_revision_log.csv")
        self.assertEqual(self.load(records)["status"], "INVALID")

    def test_corrupt_revision_log_fails_closed(self):
        self.path.with_name("candles_revision_log.csv").write_text("bad header\n", encoding="utf-8")
        self.assertEqual(self.load(rows())["status"], "INVALID")

    def test_equal_revision_price_is_not_conflict(self):
        records = rows()
        self.write_revisions([dict(datetime_utc=records[-1]["datetime_utc"], field="close",
                                   old_value="1.10010", server_value="1.100100")])
        self.assertTrue(completed_window_ready(self.load(records), NOW))

class ExistingRecoveryTests(unittest.TestCase):
    """Exercise the existing merge function without importing the network client."""

    def setUp(self):
        import ast
        from decimal import Decimal, InvalidOperation
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "eurusd_guest_candles.csv"
        source = Path(__file__).resolve().parents[1] / "guest_feed_reconnect.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        function = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name == "merge_history_candles")

        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)

        from hydra_demo.candle_archive import record_revisions
        namespace = dict(record_revisions=record_revisions, csv=csv, datetime=FixedClock, timezone=timezone,
                         Decimal=Decimal, InvalidOperation=InvalidOperation,
                         ASSET="EURUSD", PERIOD=60, PO_TIME_OFFSET_SECONDS=7200)
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
        self.merge = namespace["merge_history_candles"]
        self.state = {"last_saved_minute": None, "current_candle": None}
        self.counters = {"history_rows": 0}

    def write_rows(self, records):
        with self.path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)

    @staticmethod
    def server_row(row):
        return [int(datetime.fromisoformat(row["datetime_utc"]).timestamp()),
                row["open"], row["close"], row["high"], row["low"]]

    def recover(self, incoming, *, confirmed_history=None):
        import contextlib
        import io
        from hydra_demo.candle_archive import CandleArchive
        with CandleArchive(self.path) as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            with contextlib.redirect_stdout(io.StringIO()):
                self.merge({"asset": "EURUSD", "period": 60, "candles": incoming},
                           stream, writer, self.state, self.counters, timestamp_offset=0,
                           confirmed_history=confirmed_history)

    def test_existing_gap_is_filled(self):
        records = rows(275)
        self.write_rows(records[:20] + records[21:])
        self.recover([self.server_row(records[20])])
        quality = load_and_check(self.path, now=NOW)
        self.assertTrue(completed_window_ready(quality, NOW))
        self.assertEqual(len(quality["candles"]), 275)

    def test_invalid_existing_row_is_not_deleted(self):
        records = rows(3)
        records[0]["close"] = "broken"
        self.write_rows(records)
        original = self.path.read_bytes()
        self.recover([self.server_row(rows(4)[0])])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIsNone(self.state["last_saved_minute"])

    def test_conflicting_existing_duplicate_is_not_overwritten(self):
        records = rows(3)
        self.write_rows(records + [dict(records[0], close="1.10015")])
        original = self.path.read_bytes()
        self.recover([self.server_row(rows(4)[0])])
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_incoming_batch_does_not_partially_rewrite_archive(self):
        records = rows(4)
        self.write_rows(records[2:])
        original = self.path.read_bytes()
        bad = self.server_row(records[0])
        bad[0] += 0.5
        self.recover([self.server_row(records[1]), bad])
        self.assertEqual(self.path.read_bytes(), original)

    def test_same_history_does_not_rewrite_archive(self):
        records = rows(3)
        self.write_rows(records)
        original = self.path.read_bytes()
        self.recover([self.server_row(row) for row in records])
        self.assertEqual(self.path.read_bytes(), original)

    def test_existing_unordered_archive_is_sorted(self):
        records = rows(3)
        self.write_rows(list(reversed(records)))
        self.recover([self.server_row(row) for row in records])
        with self.path.open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), records)

    def test_existing_invalid_header_is_preserved(self):
        self.path.write_text("invalid_header\n", encoding="utf-8")
        original = self.path.read_bytes()
        self.recover([self.server_row(rows(1)[0])])
        self.assertEqual(self.path.read_bytes(), original)

    def test_conflicting_server_revision_is_logged_not_applied(self):
        records = rows(3)
        self.write_rows(records)
        original = self.path.read_bytes()
        changed = dict(records[-1], close="1.10015")
        self.recover([self.server_row(changed)])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(load_and_check(self.path, now=NOW)["status"], "INVALID")

    def test_live_backfill_reconciles_verified_prices_and_retains_audit(self):
        records = rows()
        self.write_rows(records)
        minute = records[-1]["datetime_utc"]
        server = dict(records[-1], high="1.10030", close="1.10025")
        self.recover([self.server_row(server)])
        self.assertEqual(load_and_check(self.path, now=NOW)["status"], "INVALID")

        confirmed = {}
        self.recover([self.server_row(server)], confirmed_history=confirmed)
        restored = load_and_check(self.path, now=NOW)
        self.assertTrue(completed_window_ready(restored, NOW))
        with self.path.with_name("candle_revision_log.csv").open(newline="", encoding="utf-8") as log:
            audit = list(csv.DictReader(log))
        close = next(row for row in audit if row["field"] == "close")
        self.assertEqual((close["datetime_utc"], close["old_value"], close["server_value"],
                          close["confirmed_value"]), (minute, "1.10010", "1.10025", "1.10025"))

        contradicted = dict(server, close="1.10020")
        with self.assertRaisesRegex(ValueError, "pages disagree"):
            self.recover([self.server_row(contradicted)], confirmed_history=confirmed)
        self.assertTrue(completed_window_ready(load_and_check(self.path, now=NOW), NOW))

        with self.assertRaisesRegex(ValueError, "page contains conflicting"):
            self.recover([self.server_row(server), self.server_row(contradicted)], confirmed_history={})

    def test_failed_live_replace_leaves_revision_unresolved(self):
        from unittest.mock import patch
        records = rows()
        self.write_rows(records)
        revised = dict(records[-1], close="1.10015")
        from hydra_demo.candle_archive import CandleArchive
        with patch.object(CandleArchive, "replace_rows", side_effect=PermissionError("busy")):
            with self.assertRaises(PermissionError):
                self.recover([self.server_row(revised)], confirmed_history={})
        self.assertEqual(load_and_check(self.path, now=NOW)["status"], "INVALID")

    def test_old_conflict_stays_in_audit_but_outside_live_context(self):
        records = rows(310)
        self.write_rows(records)
        outside = dict(records[0], close="1.10015")
        self.recover([self.server_row(outside)])
        self.assertEqual(load_and_check(self.path, now=NOW)["status"], "INVALID")
        live = load_and_check(self.path, now=NOW, revision_window=299)
        self.assertTrue(completed_window_ready(live, NOW))
        self.assertEqual(live["report"]["older_revision_conflict_minutes"], 1)

    def test_existing_unaligned_timestamp_is_not_rounded(self):
        records = rows(3)
        records[0]["datetime_utc"] = (BOUNDARY-timedelta(seconds=179)).isoformat()
        self.write_rows(records)
        original = self.path.read_bytes()
        self.recover([self.server_row(rows(4)[0])])
        self.assertEqual(self.path.read_bytes(), original)

    def make_analysis_panel(self):
        """Exercise actual refresh_data without starting any process."""
        import ast
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from hydra_demo.v7 import candidates

        source = Path(__file__).resolve().parents[1] / "main.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        window = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                      and node.name == "HydraWindow")
        function = next(node for node in window.body if isinstance(node, ast.FunctionDef)
                        and node.name == "refresh_data")

        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)

        running = object()
        namespace = dict(
            DATA=self.path,
            load_and_check=lambda path, **kwargs: load_and_check(path, now=NOW, **kwargs),
            LIVE_CONTEXT_MINUTES=299,
            completed_window_ready=completed_window_ready,
            datetime=FixedClock, timezone=timezone,
            candidates=candidates,
            GREEN="green", RED="red", AMBER="amber",
            QProcess=SimpleNamespace(ProcessState=SimpleNamespace(Running=running)),
        )
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
        panel = MagicMock()
        panel.connection_status = "DISCONNECTED"
        panel.live_price = None
        panel.live_candle = None
        panel.demo_autotrade_enabled = False
        panel.last_adaptive_result = None
        panel.displayed_closed_candles = []
        panel.displayed_archive = False
        panel.observer.state.return_value = running
        panel.change.return_value = "0.00000%"
        return panel, namespace["refresh_data"]

    def test_analysis_stays_blocked_until_all_missing_minutes_recovered(self):
        records = rows()
        self.write_rows(records)
        panel, refresh = self.make_analysis_panel()

        # A fresh-looking disk cache is not permission to analyze a disconnected feed.
        refresh(panel)
        self.assertIsNone(panel.last_adaptive_result)
        panel.log.assert_not_called()

        # Model a three-minute data outage and partial backfill.
        self.write_rows(records[:-3])
        panel.connection_status = "CONNECTED"
        self.recover([self.server_row(records[-3])])
        refresh(panel)
        self.assertIsNone(panel.last_adaptive_result)

        # Historical OHLC for all missing minutes is now present.
        self.recover([self.server_row(row) for row in records[-2:]])
        refresh(panel)
        panel.log.assert_not_called()
        self.assertEqual(panel.adaptive_status.set.call_args.args[0], "READY")
        panel.execution_worker.write.assert_not_called()

    def test_archive_chart_stays_visible_until_live_window_is_ready(self):
        records = rows()
        panel, refresh = self.make_analysis_panel()
        previous = [
            dict(time=NOW - timedelta(days=1, minutes=i), close=1.09)
            for i in range(10, 0, -1)
        ]
        panel.displayed_closed_candles = previous
        panel.displayed_archive = True
        panel.connection_status = "CONNECTING"
        refresh(panel)
        panel.chart.set_candles.assert_called_with(previous)
        panel.pro_chart.set_candles.assert_called_with(previous)
        self.assertIn("исторический архив", panel.signal_note.setText.call_args.args[0])
        self.assertEqual(panel.signal.setText.call_args.args[0], "WAIT")

        self.write_rows(records)
        refresh(panel)
        panel.chart.set_candles.assert_called_with(previous)

        panel.connection_status = "CONNECTED"
        refresh(panel)
        self.assertEqual(panel.adaptive_status.set.call_args.args[0], "READY")
        self.assertFalse(panel.displayed_archive)
        self.assertEqual(panel.displayed_closed_candles[-1]["time"], BOUNDARY-timedelta(minutes=1))
        panel.execution_worker.write.assert_not_called()

    def test_conflicting_backfill_keeps_analysis_blocked(self):
        records = rows()
        self.write_rows(records[:-1])
        panel, refresh = self.make_analysis_panel()
        panel.connection_status = "CONNECTED"
        self.recover([self.server_row(dict(records[-2], close="1.10015")),
                      self.server_row(records[-1])])
        refresh(panel)
        self.assertEqual(panel.last_quality["status"], "INVALID")
        self.assertIn("Расхождения OHLC", panel.quality.set.call_args.args[1])
        self.assertIsNone(panel.last_adaptive_result)
        panel.execution_worker.write.assert_not_called()

    def test_failed_storage_commit_keeps_analysis_blocked(self):
        from unittest.mock import patch
        records = rows()
        self.write_rows(records[:-1])
        original = self.path.read_bytes()
        panel, refresh = self.make_analysis_panel()
        panel.connection_status = "CONNECTED"
        with patch("hydra_demo.candle_archive.os.replace", side_effect=PermissionError("busy")):
            with self.assertRaises(PermissionError):
                self.recover([self.server_row(records[-1])])
        self.assertEqual(self.path.read_bytes(), original)
        refresh(panel)
        self.assertIsNone(panel.last_adaptive_result)
        panel.execution_worker.write.assert_not_called()


class ObservedCandleTests(unittest.TestCase):
    def setUp(self):
        import ast
        source = Path(__file__).resolve().parents[1] / "guest_feed_reconnect.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                        and node.name == "aggregate_observed_tick")
        namespace = {}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
        self.aggregate = namespace["aggregate_observed_tick"]

    def tick(self, current, seconds, price="1.10000"):
        from decimal import Decimal
        return self.aggregate(current, BOUNDARY + timedelta(seconds=seconds), Decimal(price))

    def test_first_partial_minute_is_not_saved(self):
        current, closed, accepted = self.tick(None, 30)
        self.assertTrue(accepted)
        self.assertFalse(current["complete"])
        current, closed, accepted = self.tick(current, 60)
        self.assertIsNone(closed)
        self.assertTrue(current["complete"])

    def test_observed_next_minute_aggregates_ohlc(self):
        current, _, _ = self.tick(None, 30)
        current, _, _ = self.tick(current, 60)
        current, _, _ = self.tick(current, 75, "1.10020")
        current, _, _ = self.tick(current, 90, "1.09980")
        current, _, _ = self.tick(current, 119, "1.10010")
        current, closed, _ = self.tick(current, 120)
        self.assertEqual([str(closed[k]) for k in ("open", "high", "low", "close")],
                         ["1.10000", "1.10020", "1.09980", "1.10010"])

    def test_gap_discards_previous_and_first_following_minute(self):
        current, _, _ = self.tick(None, 0)
        current, _, _ = self.tick(current, 60)
        current, closed, _ = self.tick(current, 180)
        self.assertIsNone(closed)
        self.assertFalse(current["complete"])
        current, closed, _ = self.tick(current, 240)
        self.assertIsNone(closed)

    def test_old_tick_cannot_replace_close(self):
        current, _, _ = self.tick(None, 30)
        current, _, _ = self.tick(current, 60)
        current, _, _ = self.tick(current, 80, "1.10020")
        current, closed, accepted = self.tick(current, 70, "1.09900")
        self.assertFalse(accepted)
        self.assertIsNone(closed)
        self.assertEqual(str(current["close"]), "1.10020")
        self.assertEqual(str(current["low"]), "1.10000")

    def test_new_session_starts_without_pending_candle(self):
        current, _, _ = self.tick(None, 0)
        current, _, _ = self.tick(current, 60)
        current, closed, _ = self.tick(None, 85)
        self.assertIsNone(closed)
        self.assertFalse(current["complete"])


class AtomicArchiveTests(unittest.TestCase):
    def setUp(self):
        from hydra_demo.candle_archive import CandleArchive
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "archive.csv"
        self.archive = CandleArchive(self.path)
        with self.path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows(2))

    def test_replace_then_append_uses_new_archive(self):
        with self.archive as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            stream.replace_rows(rows(3)[:-1])
            writer.writerow(rows(3)[-1])
            stream.flush()
        with self.path.open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), rows(3))

    def test_failed_replace_preserves_original_and_reopens(self):
        from unittest.mock import patch
        original = self.path.read_bytes()
        with self.archive as stream:
            with patch("hydra_demo.candle_archive.os.replace", side_effect=PermissionError("blocked")):
                with self.assertRaises(PermissionError):
                    stream.replace_rows(rows(3))
            self.assertEqual(self.path.read_bytes(), original)
            stream.seek(0)
            self.assertEqual(list(csv.DictReader(stream)), rows(2))
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_failed_serialization_preserves_original(self):
        original = self.path.read_bytes()
        with self.archive as stream:
            with self.assertRaises(ValueError):
                stream.replace_rows([dict(rows(1)[0], invalid_field="bad")])
            self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_failed_fsync_preserves_original(self):
        from unittest.mock import patch
        original = self.path.read_bytes()
        with self.archive as stream:
            with patch("hydra_demo.candle_archive.os.fsync", side_effect=OSError("disk error")):
                with self.assertRaises(OSError):
                    stream.replace_rows(rows(3))
            self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
