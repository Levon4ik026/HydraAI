import sys
from pathlib import Path
from datetime import timedelta, timezone, datetime
from statistics import mean

from hydra_data_quality import load_and_check
from hydra_indicators import calculate_indicators, ema_series, macd_series


BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "observer_data" / "eurusd_guest_candles.csv"

TIMEFRAME_SECONDS = 60
EXPIRY_MINUTES = 1
PAYOUT = 0.92

ADX_PERIOD = 14
ATR_PERIOD = 14
ADX_MINIMUM = 18.0

MINIMUM_SCORE = 5
MINIMUM_SCORE_DIFFERENCE = 3


def contiguous_suffix(candles):
    if not candles:
        return []

    result = [candles[-1]]

    for candle in reversed(candles[:-1]):
        if result[-1]["time"] - candle["time"] != timedelta(minutes=1):
            break
        result.append(candle)

    result.reverse()
    return result


def calculate_adx_atr(candles, period=14):
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    closes = [float(c["close"]) for c in candles]

    if len(candles) < period * 2 + 1:
        raise ValueError("Недостаточно свечей для ADX/ATR.")

    tr = [0.0] * len(candles)
    plus_dm = [0.0] * len(candles)
    minus_dm = [0.0] * len(candles)

    for i in range(1, len(candles)):
        tr[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )

        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]

        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0

    atr = mean(tr[1:period + 1])
    smoothed_plus = sum(plus_dm[1:period + 1]) / period
    smoothed_minus = sum(minus_dm[1:period + 1]) / period

    dx_values = []
    last_plus_di = 0.0
    last_minus_di = 0.0

    for i in range(period, len(candles)):
        if i > period:
            atr = (atr * (period - 1) + tr[i]) / period
            smoothed_plus = (
                smoothed_plus * (period - 1) + plus_dm[i]
            ) / period
            smoothed_minus = (
                smoothed_minus * (period - 1) + minus_dm[i]
            ) / period

        if atr <= 0:
            plus_di = minus_di = 0.0
        else:
            plus_di = 100.0 * smoothed_plus / atr
            minus_di = 100.0 * smoothed_minus / atr

        denominator = plus_di + minus_di
        dx = (
            100.0 * abs(plus_di - minus_di) / denominator
            if denominator > 0 else 0.0
        )

        dx_values.append(dx)
        last_plus_di = plus_di
        last_minus_di = minus_di

    if len(dx_values) < period:
        raise ValueError("Недостаточно значений для ADX.")

    adx = mean(dx_values[:period])

    for value in dx_values[period:]:
        adx = (adx * (period - 1) + value) / period

    return {
        "adx": adx,
        "atr": atr,
        "plus_di": last_plus_di,
        "minus_di": last_minus_di,
    }


def analyze_candles(candles, payout=PAYOUT):
    if not 0 < payout <= 1:
        raise ValueError("Выплата должна быть от 0 до 1.")

    candles = contiguous_suffix(candles)

    if len(candles) < 200:
        return {
            "signal": "WAIT",
            "reason": f"Нужно минимум 200 непрерывных свечей. Сейчас: {len(candles)}.",
        }

    indicators = calculate_indicators(candles)

    if not indicators["ready"]:
        return {
            "signal": "WAIT",
            "reason": indicators.get("reason", "Индикаторы не готовы."),
        }

    closes = [float(c["close"]) for c in candles]
    latest = candles[-1]

    ema8_series = ema_series(closes, 8)
    ema21_series = ema_series(closes, 21)
    macd = macd_series(closes)
    extra = calculate_adx_atr(candles, ADX_PERIOD)

    last = len(candles) - 1
    previous = last - 1

    values = indicators["values"]
    rsi = values["rsi14"]
    ema8 = values["ema8"]
    ema21 = values["ema21"]
    ema50 = values["ema50"]

    histogram = macd["histogram"]
    hist_now = histogram[last]
    hist_previous = histogram[previous]

    bullish = 0
    bearish = 0
    reasons = []

    # 1. Расположение EMA.
    if ema8 > ema21 > ema50:
        bullish += 2
        reasons.append("EMA: восходящее расположение")
    elif ema8 < ema21 < ema50:
        bearish += 2
        reasons.append("EMA: нисходящее расположение")

    # 2. Краткосрочное направление EMA.
    if ema8 > ema21:
        bullish += 1
    elif ema8 < ema21:
        bearish += 1

    # 3. Наклон EMA21 за пять минут.
    if ema21_series[last] > ema21_series[last - 5]:
        bullish += 1
    elif ema21_series[last] < ema21_series[last - 5]:
        bearish += 1

    # 4. MACD.
    if hist_now > 0:
        bullish += 1
    elif hist_now < 0:
        bearish += 1

    if hist_now > hist_previous:
        bullish += 1
    elif hist_now < hist_previous:
        bearish += 1

    # 5. RSI.
    if 52 <= rsi <= 68:
        bullish += 1
    elif 32 <= rsi <= 48:
        bearish += 1

    # 6. ADX и направленные индикаторы.
    if extra["adx"] >= ADX_MINIMUM:
        if extra["plus_di"] > extra["minus_di"]:
            bullish += 1
            reasons.append("ADX: подтверждение покупателей")
        elif extra["minus_di"] > extra["plus_di"]:
            bearish += 1
            reasons.append("ADX: подтверждение продавцов")

    # 7. Направление последней закрытой свечи.
    if latest["close"] > latest["open"]:
        bullish += 1
    elif latest["close"] < latest["open"]:
        bearish += 1

    # Защита от входа после чрезмерно большой свечи.
    candle_range = float(latest["high"] - latest["low"])

    if extra["atr"] <= 0:
        return {"signal": "WAIT", "reason": "Некорректный ATR."}

    if candle_range > extra["atr"] * 2.5:
        return {
            "signal": "WAIT",
            "reason": "Последняя свеча слишком большая относительно ATR.",
            "bullish_score": bullish,
            "bearish_score": bearish,
        }

    signal = "WAIT"
    reason = "Недостаточно согласованных факторов."

    if (
        bullish >= MINIMUM_SCORE
        and bullish - bearish >= MINIMUM_SCORE_DIFFERENCE
        and rsi < 72
    ):
        signal = "CALL"
        reason = "Преобладают бычьи факторы."

    elif (
        bearish >= MINIMUM_SCORE
        and bearish - bullish >= MINIMUM_SCORE_DIFFERENCE
        and rsi > 28
    ):
        signal = "PUT"
        reason = "Преобладают медвежьи факторы."

    return {
        "signal": signal,
        "reason": reason,
        "bullish_score": bullish,
        "bearish_score": bearish,
        "rsi14": rsi,
        "ema8": ema8,
        "ema21": ema21,
        "ema50": ema50,
        "macd": values["macd"],
        "macd_signal": values["macd_signal"],
        "macd_histogram": hist_now,
        "adx14": extra["adx"],
        "plus_di": extra["plus_di"],
        "minus_di": extra["minus_di"],
        "atr14": extra["atr"],
        "last_close": float(latest["close"]),
        "candle_time_utc": latest["time"].isoformat(),
        "expiry_minutes": EXPIRY_MINUTES,
        "payout": payout,
        "breakeven_winrate": 100.0 / (1.0 + payout),
        "candles_used": len(candles),
    }


def main():
    print("=" * 58)
    print("HYDRA AI — STRATEGY CORE v0.1")
    print("EUR/USD | M1 | EXPIRY 1 MINUTE")
    print("=" * 58)

    quality = load_and_check(DATA_FILE)

    if quality["status"] != "FRESH":
        print("SIGNAL: WAIT")
        print("Причина: данные не имеют статуса FRESH.")
        print("Статус:", quality["status"])
        return 2

    candles = contiguous_suffix(quality["candles"])

    if not candles:
        print("SIGNAL: WAIT")
        print("Причина: свечи отсутствуют.")
        return 2

    result = analyze_candles(candles)

    print("\nРЕЗУЛЬТАТ АНАЛИЗА")
    print("-" * 40)

    print("СИГНАЛ:", result["signal"])
    print("Причина:", result["reason"])

    for key, label in (
        ("bullish_score", "Бычьи баллы"),
        ("bearish_score", "Медвежьи баллы"),
        ("rsi14", "RSI 14"),
        ("ema8", "EMA 8"),
        ("ema21", "EMA 21"),
        ("ema50", "EMA 50"),
        ("macd", "MACD"),
        ("macd_signal", "MACD Signal"),
        ("macd_histogram", "MACD Histogram"),
        ("adx14", "ADX 14"),
        ("plus_di", "+DI"),
        ("minus_di", "-DI"),
        ("atr14", "ATR 14"),
        ("last_close", "Последняя цена"),
        ("candles_used", "Непрерывных свечей"),
    ):
        if key in result:
            print(f"{label}: {result[key]:.8f}" if isinstance(result[key], float)
                  else f"{label}: {result[key]}")

    print("Время последней свечи UTC:", result.get("candle_time_utc"))
    print("Экспирация:", EXPIRY_MINUTES, "минута")
    print("Выплата в расчёте:", PAYOUT * 100, "%")
    print(
        "Безубыточная доля побед:",
        f"{result.get('breakeven_winrate', 100 / (1 + PAYOUT)):.2f}%"
    )

    print("\nВАЖНО: баллы не являются вероятностью выигрыша.")
    print("Версия экспериментальная. При сигнале WAIT сделку не открывать.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
