import codecs
import csv
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

import guest_feed_reconnect as feed
from hydra_data_quality import completed_window_ready, load_and_check
from hydra_demo.candle_archive import CandleArchive, repair_timestamp_bom

NOW = datetime(2026, 12, 11, 16, 21, tzinfo=timezone.utc)
HEADER = b"datetime_utc,open,high,low,close\r\n"


def line(minute):
    return f"{minute.isoformat()},1.10000,1.10020,1.09980,1.10010\r\n".encode()


def test_read_then_append_does_not_insert_bom(tmp_path):
    path = tmp_path / "candles.csv"
    first = line(NOW - timedelta(minutes=2))
    second = line(NOW - timedelta(minutes=1))
    with CandleArchive(path) as archive:
        archive.write((HEADER + first).decode())
        archive.flush()
        archive.seek(0)
        assert len(list(csv.DictReader(archive))) == 1
        archive.write(second.decode())
    assert path.read_bytes() == codecs.BOM_UTF8 + HEADER + first + second


def test_repair_keeps_backup_and_restores_closed_window(tmp_path):
    path = tmp_path / "eurusd_guest_candles.csv"
    bars = [line(NOW - timedelta(minutes=i)) for i in range(275, 0, -1)]
    correct = codecs.BOM_UTF8 + HEADER + b"".join(bars)
    for i in (0, 81, -1):
        bars[i] = codecs.BOM_UTF8 + bars[i]
    original = codecs.BOM_UTF8 + HEADER + b"".join(bars)
    path.write_bytes(original)

    with patch.object(feed, "CSV_PATH", path):
        with pytest.raises(ValueError):
            feed.load_last_saved_minute()
        assert repair_timestamp_bom(path) == 3
        assert feed.load_last_saved_minute() == NOW - timedelta(minutes=1)

    assert path.read_bytes() == correct
    assert completed_window_ready(load_and_check(path, now=NOW), NOW)
    backups = list(tmp_path.glob("*.csv.bak"))
    assert [backup.read_bytes() for backup in backups] == [original]
    assert repair_timestamp_bom(path) == 0
    assert list(tmp_path.glob("*.csv.bak")) == backups


def test_repair_does_not_mask_other_corruption(tmp_path):
    path = tmp_path / "candles.csv"
    corrupt = line(NOW - timedelta(minutes=1)).replace(b",1.10000", b"," + codecs.BOM_UTF8 + b"1.10000")
    original = codecs.BOM_UTF8 + HEADER + corrupt
    path.write_bytes(original)
    assert repair_timestamp_bom(path) == 0
    assert path.read_bytes() == original
    assert load_and_check(path, now=NOW)["status"] == "INVALID"
