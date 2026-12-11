"""Local CSV storage. One writer; no network or order execution."""
import csv
import os
import re
import tempfile
from pathlib import Path


# Older a+ UTF-8-SIG writers could emit a BOM after reading the CSV.
# Only repair BOMs that prefix the timestamp in a closed candle row.
_EMBEDDED_TIMESTAMP_BOM = re.compile(
    rb"(?m)^\xef\xbb\xbf(?=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2}),)"
)


def repair_timestamp_bom(path):
    try:
        original = path.read_bytes()
    except FileNotFoundError:
        return 0
    repaired, count = _EMBEDDED_TIMESTAMP_BOM.subn(b"", original)
    if not count:
        return 0

    # Keep the original and publish the repaired file as a single replacement.
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=path.parent, prefix=path.stem + "-before-bom-repair-",
        suffix=".csv.bak", delete=False,
    ) as backup:
        backup.write(original)
        backup.flush()
        os.fsync(backup.fileno())

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=path.stem + "-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(repaired)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return count


REVISION_FIELDS = ("datetime_utc", "field", "old_value", "server_value", "confirmed_value")


def revision_log_path(archive_path):
    path = Path(archive_path)
    name = "candle_revision_log.csv" if path.name == "eurusd_guest_candles.csv" else path.stem + "_revision_log.csv"
    return path.with_name(name)


def record_revisions(archive_path, changes, confirmed):
    """Keep prior values and publish which server values the CSV must match."""
    path = revision_log_path(archive_path)
    if not changes and (not confirmed or not path.is_file()):
        return
    records = []
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not set(REVISION_FIELDS[:-1]).issubset(reader.fieldnames or []):
                raise ValueError("Invalid candle revision log header")
            records = [
                {field: row.get(field, "") for field in REVISION_FIELDS}
                for row in reader
            ]
    changed = bool(changes)
    records.extend(changes)
    if confirmed:
        from datetime import datetime, timezone

        for row in records:
            stamp = datetime.fromisoformat(row["datetime_utc"])
            if stamp.utcoffset() is None:
                raise ValueError("Revision timestamp lacks timezone")
            bar = confirmed.get(stamp.astimezone(timezone.utc))
            if bar is not None and row.get("confirmed_value") != bar[row["field"]]:
                row["confirmed_value"] = bar[row["field"]]
                changed = True
    if not changed:
        return

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=path.stem + "-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=REVISION_FIELDS)
            writer.writeheader()
            writer.writerows(records)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class CandleArchive:
    """Keep the CSV writer interface while replacing full snapshots atomically.

    The destination is closed before replacement for Windows compatibility.
    A failed replacement leaves the previous snapshot intact.
    Concurrent writers are not supported.
    """
    fields = ("datetime_utc", "open", "high", "low", "close")

    def __init__(self, path):
        self.path = Path(path)
        self.name = str(self.path)
        self._file = None

    def _open(self):
        self._file = self.path.open("a+", encoding="utf-8-sig", newline="")

    def __enter__(self):
        self._open()
        return self

    def __exit__(self, *exc):
        if self._file is not None:
            self._file.close()

    def write(self, text):
        # Reset the UTF-8-SIG encoder at the real end of the file after
        # reading from offset zero, where it would otherwise emit a BOM.
        self._file.seek(0, os.SEEK_END)
        return self._file.write(text)

    def flush(self):
        self._file.flush()

    def seek(self, offset):
        return self._file.seek(offset)

    def __iter__(self):
        return iter(self._file)

    def replace_rows(self, rows):
        self.flush()
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8-sig", newline="",
                dir=self.path.parent, prefix=self.path.name + ".",
                suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                writer = csv.DictWriter(stream, fieldnames=self.fields)
                writer.writeheader()
                writer.writerows(rows)
                stream.flush()
                os.fsync(stream.fileno())
            self._file.close()
            try:
                os.replace(temporary, self.path)
            finally:
                self._open()
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
