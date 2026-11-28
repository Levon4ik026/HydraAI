import math
from datetime import timedelta


MINIMUM_HISTORY = 200

EMA_FAST = 8
EMA_MIDDLE = 21
EMA_SLOW = 50

RSI_PERIOD = 14

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9


def ema_series(values, period):
    """EMA с начальным значением SMA."""

    if period < 1:
        raise ValueError("EMA period должен быть положительным.")

    result = [None] * len(values)

    if len(values) < period:
        return result

    seed = sum(values[:period]) / period
    result[period - 1] = seed

    multiplier = 2.0 / (period + 1)

    previous = seed

    for index in range(period, len(values)):
        previous = (
            values[index] * multiplier
            + previous * (1.0 - multiplier)
        )

        result[index] = previous

    return result


def rsi_series(closes, period=RSI_PERIOD):
    """RSI по методу сглаживания Wilder."""

    result = [None] * len(closes)

    if period < 1 or len(closes) <= period:
        return result

    gains = []
    losses = []

    for previous, current in zip(closes[:-1], closes[1:]):
        change = current - previous
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    def calculate_value(avg_gain, avg_loss):
        if avg_loss == 0:
            return 50.0 if avg_gain == 0 else 100.0

        relative_strength = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + relative_strength))

    result[period] = calculate_value(
        average_gain,
        average_loss,
    )

    for index in range(period + 1, len(closes)):
        change_index = index - 1

        average_gain = (
            average_gain * (period - 1)
            + gains[change_index]
        ) / period

        average_loss = (
            average_loss * (period - 1)
            + losses[change_index]
        ) / period

        result[index] = calculate_value(
            average_gain,
            average_loss,
        )

    return result


def macd_series(
    closes,
    fast=MACD_FAST,
    slow=MACD_SLOW,
    signal=MACD_SIGNAL,
):
    """MACD line, signal line и histogram."""

    if fast >= slow:
        raise ValueError("MACD fast должен быть меньше slow.")

    fast_ema = ema_series(closes, fast)
    slow_ema = ema_series(closes, slow)

    macd_line = [None] * len(closes)
    valid_macd = []
    valid_indices = []

    for index in range(len(closes)):
        if fast_ema[index] is None or slow_ema[index] is None:
            continue

        value = fast_ema[index] - slow_ema[index]

        macd_line[index] = value
        valid_macd.append(value)
        valid_indices.append(index)

    compact_signal = ema_series(valid_macd, signal)

    signal_line = [None] * len(closes)
    histogram = [None] * len(closes)

    for compact_index, original_index in enumerate(valid_indices):
        value = compact_signal[compact_index]

        if value is not None:
            signal_line[original_index] = value
            histogram[original_index] = (
                macd_line[original_index] - value
            )

    return {
        "macd": macd_line,
        "signal": signal_line,
        "histogram": histogram,
    }


def validate_candles(candles):
    """Проверяет OHLC и минутную непрерывность."""

    if not candles:
        return False, "Нет свечей."

    previous_time = None

    for index, candle in enumerate(candles):
        required = ("time", "open", "high", "low", "close")

        if not all(field in candle for field in required):
            return False, f"Свеча {index}: отсутствует поле."

        timestamp = candle["time"]

        if previous_time is not None:
            if timestamp - previous_time != timedelta(minutes=1):
                return False, (
                    f"Нарушена минутная непрерывность "
                    f"между свечами {index - 1} и {index}."
                )

        previous_time = timestamp

        try:
            prices = [
                float(candle[field])
                for field in ("open", "high", "low", "close")
            ]
        except (TypeError, ValueError, OverflowError):
            return False, f"Свеча {index}: ошибка цены."

        if not all(math.isfinite(price) and price > 0 for price in prices):
            return False, f"Свеча {index}: некорректная цена."

        open_price, high, low, close = prices

        if high < low or high < max(open_price, close):
            return False, f"Свеча {index}: неправильный high."

        if low > min(open_price, close):
            return False, f"Свеча {index}: неправильный low."

    return True, "OK"


def calculate_indicators(candles):
    """Рассчитывает последние EMA, RSI и MACD."""

    valid, message = validate_candles(candles)

    if not valid:
        return {
            "ready": False,
            "status": "INVALID_DATA",
            "reason": message,
            "candles_used": len(candles),
            "required_candles": MINIMUM_HISTORY,
        }

    count = len(candles)

    if count < MINIMUM_HISTORY:
        return {
            "ready": False,
            "status": "INSUFFICIENT_HISTORY",
            "reason": "Недостаточно непрерывных свечей для прогрева.",
            "candles_used": count,
            "required_candles": MINIMUM_HISTORY,
            "candles_missing": MINIMUM_HISTORY - count,
        }

    closes = [float(candle["close"]) for candle in candles]

    ema8 = ema_series(closes, EMA_FAST)
    ema21 = ema_series(closes, EMA_MIDDLE)
    ema50 = ema_series(closes, EMA_SLOW)

    rsi = rsi_series(closes, RSI_PERIOD)

    macd = macd_series(closes)

    last = count - 1

    values = {
        "ema8": ema8[last],
        "ema21": ema21[last],
        "ema50": ema50[last],
        "rsi14": rsi[last],
        "macd": macd["macd"][last],
        "macd_signal": macd["signal"][last],
        "macd_histogram": macd["histogram"][last],
    }

    if any(value is None or not math.isfinite(value)
           for value in values.values()):
        return {
            "ready": False,
            "status": "CALCULATION_NOT_READY",
            "reason": "Индикаторы ещё не прошли прогрев.",
            "candles_used": count,
            "required_candles": MINIMUM_HISTORY,
        }

    return {
        "ready": True,
        "status": "OK",
        "reason": None,
        "candles_used": count,
        "required_candles": MINIMUM_HISTORY,
        "latest_candle_utc": candles[-1]["time"].isoformat(),
        "values": values,
    }
