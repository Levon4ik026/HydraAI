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

if __name__ == "__main__":
    unittest.main()
