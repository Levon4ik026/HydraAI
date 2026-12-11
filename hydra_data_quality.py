
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from hydra_demo.candle_archive import revision_log_path


MAX_CANDLE_AGE_MINUTES = 3
EXPECTED_INTERVAL_MINUTES = 1
FUTURE_TOLERANCE_SECONDS = 60
LIVE_CONTEXT_MINUTES = 299


def parse_candle(row):
    """Проверяет одну свечу и приводит время к UTC."""

    try:
        timestamp = datetime.fromisoformat(
            row["datetime_utc"].strip()
        )

        if timestamp.tzinfo is None:
            return None

        timestamp = timestamp.astimezone(timezone.utc)
        if timestamp.second or timestamp.microsecond:
            return None

        prices = {}

        for field in ("open", "high", "low", "close"):
            value = Decimal(row[field].strip())

            if not value.is_finite() or value <= 0:
                return None

            prices[field] = value

        if prices["high"] < prices["low"]:
            return None

        if prices["high"] < max(
            prices["open"], prices["close"]
        ):
            return None

        if prices["low"] > min(
            prices["open"], prices["close"]
        ):
            return None

        return {
            "time": timestamp,
            **prices,
        }

    except (
        ValueError,
        TypeError,
        KeyError,
        InvalidOperation,
        AttributeError,
    ):
        return None


def load_and_check(csv_path, now=None, *, revision_window=None):
    """
    Загружает и проверяет историю свечей.

    Статусы:
        FRESH   — данные свежие и корректные.
        STALE   — данные корректные, но устаревшие.
        INVALID — обнаружены некорректные данные.

    Пропуски и дубликаты отражаются в отчёте.
    Исходный CSV не изменяется.
    """

    path = Path(csv_path)

    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        raise ValueError(
            "Параметр now должен содержать часовой пояс."
        )
    else:
        now = now.astimezone(timezone.utc)

    report = {
        "rows_total": 0,
        "rows_invalid": 0,
        "duplicates": 0,
        "conflicting_duplicates": 0,
        "revision_conflict_minutes": 0,
        "older_revision_conflict_minutes": 0,
        "gaps": [],
        "latest_age_seconds": None,
        "latest_candle_utc": None,
        "warnings": [],
        "errors": [],
    }

    def result(status, candles):
        return {
            "status": status,
            "candles": candles,
            "report": report,
        }

    if not path.exists():
        report["errors"].append("CSV-файл не найден.")
        return result("INVALID", [])

    valid_candles = []

    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as file:

            reader = csv.DictReader(file)

            required = {
                "datetime_utc",
                "open",
                "high",
                "low",
                "close",
            }

            if not required.issubset(
                set(reader.fieldnames or [])
            ):
                report["errors"].append(
                    "В CSV отсутствуют необходимые столбцы."
                )
                return result("INVALID", [])

            for row in reader:
                report["rows_total"] += 1

                candle = parse_candle(row)

                if candle is None:
                    report["rows_invalid"] += 1
                else:
                    valid_candles.append(candle)

    except (OSError, UnicodeError, csv.Error) as error:
        report["errors"].append(
            f"Ошибка чтения CSV: {error}"
        )
        return result("INVALID", [])

    # Некорректные строки блокируют анализ.
    if report["rows_invalid"]:
        report["errors"].append(
            "Обнаружены некорректные строки CSV."
        )

        return result("INVALID", [])

    if not valid_candles:
        report["errors"].append(
            "Нет корректных свечей."
        )

        return result("INVALID", [])

    # Сортировка по времени.
    valid_candles.sort(
        key=lambda candle: candle["time"]
    )

    # Удаление повторов без изменения исходного CSV.
    unique = {}

    for candle in valid_candles:
        stamp = candle["time"]
        previous = unique.get(stamp)
        if previous is not None and previous != candle:
            report["conflicting_duplicates"] += 1
        unique[stamp] = candle

    if report["conflicting_duplicates"]:
        report["errors"].append("Conflicting OHLC for the same UTC minute.")
        return result("INVALID", [])

    candles = sorted(
        unique.values(),
        key=lambda candle: candle["time"],
    )

    report["duplicates"] = (
        len(valid_candles) - len(candles)
    )

    if report["duplicates"]:
        report["warnings"].append(
            "Обнаружены повторные временные отметки."
        )

    # The legacy collector retains original OHLC and records conflicting
    # server revisions separately. Never silently trust those minutes.
    revision_path = revision_log_path(path)
    try:
        if revision_path.exists():
            conflicts = set()
            oldest_required = (now.replace(second=0, microsecond=0) - timedelta(minutes=revision_window)
                               if revision_window is not None else None)
            with revision_path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                required = {"datetime_utc", "field", "old_value", "server_value"}
                if not required.issubset(reader.fieldnames or []):
                    raise ValueError("Invalid revision log header")
                for row in reader:
                    stamp = datetime.fromisoformat(row["datetime_utc"])
                    if stamp.tzinfo is None or stamp.utcoffset() is None:
                        raise ValueError("Revision timestamp lacks timezone")
                    stamp = stamp.astimezone(timezone.utc)
                    if stamp.second or stamp.microsecond or row["field"] not in {"open", "high", "low", "close"}:
                        raise ValueError("Invalid revision log record")
                    old, new = Decimal(row["old_value"]), Decimal(row["server_value"])
                    if not all(v.is_finite() and v > 0 for v in (old, new)):
                        raise ValueError("Invalid revision price")
                    confirmed = row.get("confirmed_value") or None
                    if confirmed:
                        confirmed = Decimal(confirmed)
                        if not confirmed.is_finite() or confirmed <= 0:
                            raise ValueError("Invalid confirmed revision price")
                    if old != new and stamp in unique:
                        if confirmed is None or unique[stamp][row["field"]] != confirmed:
                            conflicts.add(stamp)
            active = {stamp for stamp in conflicts if oldest_required is None or stamp >= oldest_required}
            report["revision_conflict_minutes"] = len(active)
            report["older_revision_conflict_minutes"] = len(conflicts) - len(active)
            if active:
                report["errors"].append("Unresolved OHLC revisions in this candle archive.")
                return result("INVALID", [])
    except (OSError, UnicodeError, csv.Error, KeyError, TypeError, ValueError, InvalidOperation, OverflowError) as error:
        report["errors"].append(f"Cannot validate candle revision log: {error}")
        return result("INVALID", [])

    latest_time = candles[-1]["time"]

    report["latest_candle_utc"] = (
        latest_time.isoformat()
    )

    age = now - latest_time

    report["latest_age_seconds"] = (
        age.total_seconds()
    )

    if age.total_seconds() < -FUTURE_TOLERANCE_SECONDS:
        report["errors"].append(
            "Последняя свеча датирована будущим временем."
        )

        return result("INVALID", candles)

    # Проверка минутных интервалов.
    for previous, current in zip(
        candles[:-1],
        candles[1:],
    ):
        delta = current["time"] - previous["time"]

        if delta > timedelta(
            minutes=EXPECTED_INTERVAL_MINUTES
        ):
            missing = max(
                0,
                int(delta.total_seconds() // 60)
                - EXPECTED_INTERVAL_MINUTES,
            )

            report["gaps"].append({
                "from": previous["time"].isoformat(),
                "to": current["time"].isoformat(),
                "missing_minutes": missing,
            })

    if report["gaps"]:
        report["warnings"].append(
            "Обнаружены пропущенные минутные интервалы."
        )

    if age > timedelta(
        minutes=MAX_CANDLE_AGE_MINUTES
    ):
        report["warnings"].append(
            "Последняя свеча устарела."
        )

        return result("STALE", candles)

    return result("FRESH", candles)


def completed_window_ready(quality, now, *, minimum=275):
    """Fail closed unless the latest completed M1 window is current and continuous.

    This is a data-quality check, not authorization or proof of source identity.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        return False
    if not quality or quality.get("status") != "FRESH" or minimum < 1:
        return False
    candles = quality.get("candles", [])
    if len(candles) < minimum:
        return False
    boundary = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
    expected = boundary - timedelta(minutes=minimum)
    try:
        for candle in candles[-minimum:]:
            stamp = candle["time"]
            if stamp.tzinfo is None or stamp.utcoffset() is None or stamp != expected:
                return False
            expected += timedelta(minutes=1)
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
        return False
    return True
