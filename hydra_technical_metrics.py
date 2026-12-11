
import statistics
import sys
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from hydra_data_quality import load_and_check as load_live_archive
from hydra_demo.offline_quality import load_and_check as load_verified_archive
from hydra_indicators import calculate_indicators


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent.parent
else:
    BASE_DIR = Path(__file__).resolve().parent
live_archive = os.getenv("HYDRA_V7_ANALYSIS_ARCHIVE")
CSV_FILE = (Path(live_archive) if live_archive
            else BASE_DIR / "observer_data" / "verified" / "eurusd_verified_candles.csv")
load_and_check = load_live_archive if live_archive else load_verified_archive

PIP = Decimal("0.0001")
WINDOW = 200


def fmt(value, digits=5):
    return "нет данных" if value is None else f"{value:.{digits}f}"


def find_gaps(candles):
    """Находит разрывы между соседними свечами выбранного участка."""

    gaps = []

    for previous, current in zip(candles[:-1], candles[1:]):
        delta = current["time"] - previous["time"]

        if delta != timedelta(minutes=1):
            missing = max(
                0,
                int(delta.total_seconds() // 60) - 1,
            )

            gaps.append({
                "from": previous["time"],
                "to": current["time"],
                "missing_minutes": missing,
            })

    return gaps


def change_over_minutes(candles, minutes):
    """
    Сравнивает close последней свечи с close свечи
    ровно на заданное количество минут раньше.
    """

    if len(candles) < 2:
        return None

    last = candles[-1]
    target_time = last["time"] - timedelta(minutes=minutes)

    reference = next(
        (
            candle for candle in candles
            if candle["time"] == target_time
        ),
        None,
    )

    if reference is None or reference["close"] == 0:
        return None

    return (
        last["close"] / reference["close"] - 1
    ) * 100


def main(result=None):
    if result is None:
        result = load_and_check(CSV_FILE)

    status = result["status"]
    report = result["report"]
    candles = result["candles"]

    print("\n========== HYDRA: ТЕХНИЧЕСКИЙ РАСЧЁТ ==========")
    print(f"Пара: EUR/USD")
    print(f"Статус качества данных: {status}")
    print(f"Всего строк CSV: {report['rows_total']}")
    print(f"Некорректных строк: {report['rows_invalid']}")
    print(f"Повторных временных меток: {report['duplicates']}")
    print(f"Разрывов во всей истории: {len(report['gaps'])}")

    if report["errors"]:
        print("\nОШИБКИ:")
        for error in report["errors"]:
            print("-", error)

        print("================================================")
        return 3

    if not candles:
        print("\nНет корректных свечей.")
        print("================================================")
        return 3

    print(f"Последняя свеча UTC: {candles[-1]['time'].isoformat()}")
    print(f"Возраст последней свечи: "
          f"{report['latest_age_seconds']:.1f} секунд")

    if status != "FRESH":
        print("\nТЕКУЩИЙ АНАЛИЗ ЗАБЛОКИРОВАН.")
        print("Причина: данные устарели.")
        print("Исторические данные не выдаются за текущие.")
        print("================================================")
        return 2

    recent = candles[-WINDOW:]

    if len(recent) < WINDOW:
        print("\nНедостаточно свечей для рабочего окна.")
        print(f"Доступно: {len(recent)}, требуется: {WINDOW}.")
        print("================================================")
        return 4

    gaps = find_gaps(recent)

    print(f"\nСвечей в рабочем окне: {len(recent)}")
    print(f"Разрывов в последних {WINDOW} свечах: {len(gaps)}")

    if gaps:
        print("\nТЕКУЩИЙ АНАЛИЗ ЗАБЛОКИРОВАН.")
        print("Причина: обнаружены разрывы в рабочем окне.")

        for gap in gaps[:10]:
            print(
                f"  {gap['from'].isoformat()} -> "
                f"{gap['to'].isoformat()}: "
                f"пропущено минут: {gap['missing_minutes']}"
            )

        print("Старые исторические разрывы не являются причиной блокировки.")
        print("================================================")
        return 4

    # ????????? ??????????? ??????? ???? ????????? ???????.
    contiguous = [candles[-1]]

    for previous in reversed(candles[:-1]):
        delta = contiguous[-1]["time"] - previous["time"]

        if delta != timedelta(minutes=1):
            break

        contiguous.append(previous)

    contiguous.reverse()
    contiguous = contiguous[-WINDOW:]

    # Расчёт индикаторов только на непрерывных свечах.
    indicator_result = calculate_indicators(contiguous)

    print("\n--- ТЕХНИЧЕСКИЕ ИНДИКАТОРЫ ---")
    print(f"Непрерывных свечей для индикаторов: {len(contiguous)}")
    print(f"Статус индикаторов: {indicator_result['status']}")

    if indicator_result["ready"]:
        values = indicator_result["values"]

        print(f"EMA 8: {values['ema8']:.8f}")
        print(f"EMA 21: {values['ema21']:.8f}")
        print(f"EMA 50: {values['ema50']:.8f}")
        print(f"RSI 14: {values['rsi14']:.4f}")
        print(f"MACD: {values['macd']:.8f}")
        print(f"MACD Signal: {values['macd_signal']:.8f}")
        print(f"MACD Histogram: {values['macd_histogram']:.8f}")
        print(f"Время последней свечи: {indicator_result['latest_candle_utc']}")
    else:
        print(f"Причина: {indicator_result['reason']}")
        print(
            f"Свечей доступно: {indicator_result['candles_used']}; "
            f"требуется: {indicator_result['required_candles']}"
        )

    last = recent[-1]

    print(f"Последняя цена закрытия: {last['close']:.5f}")

    print("\n--- ИЗМЕНЕНИЕ ЦЕНЫ ---")

    changes_by_interval = {}

    for minutes in (5, 15, 30):
        value = change_over_minutes(recent, minutes)
        changes_by_interval[minutes] = value

        print(
            f"За {minutes} минут: "
            f"{fmt(value, 5)}%"
        )

    net_change = (
        (last["close"] / recent[0]["open"] - 1) * 100
        if recent[0]["open"] != 0
        else None
    )

    print(
        "От открытия первой выбранной свечи до последнего close: "
        f"{fmt(net_change, 5)}%"
    )

    up = sum(
        1 for previous, current in zip(recent[:-1], recent[1:])
        if current["close"] > previous["close"]
    )

    down = sum(
        1 for previous, current in zip(recent[:-1], recent[1:])
        if current["close"] < previous["close"]
    )

    unchanged = len(recent) - 1 - up - down

    print(f"Рост закрытия между соседними строками: {up}")
    print(f"Снижение закрытия между соседними строками: {down}")
    print(f"Без изменения: {unchanged}")

    print("\n--- ВОЛАТИЛЬНОСТЬ ---")

    ranges = [
        (candle["high"] - candle["low"]) / PIP
        for candle in recent
    ]

    print(
        f"Средний диапазон high-low: "
        f"{statistics.mean(ranges):.3f} пункта(ов) pip"
    )

    print(f"Максимальный диапазон свечи: {max(ranges):.3f} pip")
    print(f"Минимальный диапазон свечи: {min(ranges):.3f} pip")

    changes = [
        (current["close"] / previous["close"] - 1) * 100
        for previous, current in zip(recent[:-1], recent[1:])
        if previous["close"] != 0
    ]

    if len(changes) >= 2:
        print(
            "Стандартное отклонение изменений close-to-close: "
            f"{statistics.stdev(changes):.6f} процентного пункта"
        )
    else:
        print("Стандартное отклонение: недостаточно данных")

    print("\n--- ДИАПАЗОН ---")
    print(f"Максимум high: {max(c['high'] for c in recent):.5f}")
    print(f"Минимум low: {min(c['low'] for c in recent):.5f}")

    print("\n--- КАЧЕСТВО ДАННЫХ ---")
    print(f"Некорректных строк пропущено: {report['rows_invalid']}")
    print(f"Повторных временных меток удалено: {report['duplicates']}")
    print(f"Временных разрывов более 1.5 минут: {len(report['gaps'])}")
    print(f"Разрывов в рабочем окне: {len(gaps)}")

    if report["gaps"]:
        print(
            "ВНИМАНИЕ: в общей истории есть старые временные разрывы. "
            "Рабочее окно проверено отдельно."
        )
    else:
        print("В общей истории временных разрывов не обнаружено.")

    print("Рабочее окно непрерывно.")
    print("Статус: FRESH.")
    print("================================================")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"Ошибка технического расчёта: {error!r}")
        sys.exit(1)
