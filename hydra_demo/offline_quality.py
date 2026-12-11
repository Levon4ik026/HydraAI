
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from hydra_demo.market_calendar import is_weekend_closed


MAX_CANDLE_AGE_MINUTES = 3
EXPECTED_INTERVAL_MINUTES = 1
FUTURE_TOLERANCE_SECONDS = 60


def parse_candle(row):
    """Проверяет одну свечу и приводит время к UTC."""

    try:
        timestamp = datetime.fromisoformat(
            row["datetime_utc"].strip()
        )

        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return None

        timestamp = timestamp.astimezone(timezone.utc)

        # M1 candles must start at an exact UTC minute.
        if timestamp.second != 0 or timestamp.microsecond != 0:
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


def load_and_check(csv_path, now=None):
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
        "gaps": [],
        "expected_closed_minutes": 0,
        "missing_open_minutes": 0,
        "calendar_closed_candles": 0,
        "calendar_closed_moving": 0,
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

    if path.name.lower() in {
        "eurusd_recovery_preview.csv",
        "eurusd_utc_hypothesis.csv",
    }:
        report["errors"].append(
            "Experimental archive is not approved for trading."
        )
        return result("INVALID", [])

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

    except (OSError, csv.Error) as error:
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

    report["conflicting_duplicates"] = []

    for candle in valid_candles:
        stamp = candle["time"]
        previous = unique.get(stamp)

        if previous is not None and previous != candle:
            report["conflicting_duplicates"].append(
                stamp.isoformat()
            )

        unique[stamp] = candle

    if report["conflicting_duplicates"]:
        report["errors"].append(
            "Conflicting OHLC values for identical timestamps."
        )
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

    # Reject unresolved candle revisions.
    report["revision_conflicts"] = []
    if path.name.lower() == "eurusd_guest_candles.csv":
        revision_path = path.with_name("candle_revision_log.csv")
    else:
        revision_path = path.with_name(
            path.stem + "_revision_log.csv"
        )

    # The isolated archive must have its own audit journal.
    if path.name.lower() == "eurusd_verified_candles.csv":
        if not revision_path.is_file():
            report["errors"].append("Required revision journal missing.")
            return result("INVALID", [])
        boundary = now.replace(second=0, microsecond=0)
        if any(c["time"] >= boundary for c in candles):
            report["errors"].append("Unfinished or future M1 candle.")
            return result("INVALID", [])

    if revision_path.exists():
        try:
            conflicts = set()

            with revision_path.open(
                encoding="utf-8-sig", newline=""
            ) as revision_file:
                reader = csv.DictReader(revision_file)

                required = {
                    "datetime_utc", "field",
                    "old_value", "server_value"
                }

                if not required.issubset(reader.fieldnames or []):
                    raise ValueError("Invalid revision log header")

                for row in reader:
                    stamp = datetime.fromisoformat(row["datetime_utc"])

                    if stamp.utcoffset() is None:
                        raise ValueError("Missing timezone")
                    if stamp.second or stamp.microsecond:
                        raise ValueError("Unaligned revision timestamp")
                    if row["field"] not in {"open", "high", "low", "close"}:
                        raise ValueError("Invalid revision field")

                    stamp = stamp.astimezone(timezone.utc)
                    old = Decimal(row["old_value"])
                    new = Decimal(row["server_value"])

                    if not old.is_finite() or not new.is_finite() or old <= 0 or new <= 0:
                        raise ValueError("Invalid revision price")

                    if old != new:
                        conflicts.add(stamp)

            affected = sorted(
                c["time"] for c in candles
                if c["time"] in conflicts
            )

            report["revision_conflicts"] = [
                stamp.isoformat() for stamp in affected
            ]

            if affected:
                report["errors"].append(
                    f"Unresolved candle conflicts: {len(affected)}"
                )
                return result("INVALID", [])

        except (OSError, ValueError, TypeError, KeyError,
                ArithmeticError, csv.Error) as error:
            report["errors"].append(
                f"Revision log validation failed: {error}"
            )
            return result("INVALID", [])

    # Calendar diagnostics only.
    for candle in candles:
        if is_weekend_closed(candle["time"]):
            report["calendar_closed_candles"] += 1

            prices = {
                candle[k]
                for k in ("open", "high", "low", "close")
            }

            if len(prices) > 1:
                report["calendar_closed_moving"] += 1

    if report["calendar_closed_moving"]:
        report["warnings"].append(
            "Moving candles during expected market closure."
        )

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

            closed_minutes = sum(
                is_weekend_closed(
                    previous["time"] + timedelta(minutes=i)
                )
                for i in range(1, missing + 1)
            )

            open_minutes = missing - closed_minutes

            report["expected_closed_minutes"] += closed_minutes
            report["missing_open_minutes"] += open_minutes

            report["gaps"].append({
                "from": previous["time"].isoformat(),
                "to": current["time"].isoformat(),
                "missing_minutes": missing,
                "expected_closed_minutes": closed_minutes,
                "missing_open_minutes": open_minutes,
                "kind": (
                    "EXPECTED_CLOSURE"
                    if open_minutes == 0
                    else "MISSING_MARKET_DATA"
                    if closed_minutes == 0
                    else "MIXED"
                ),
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
