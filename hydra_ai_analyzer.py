
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error

from datetime import datetime, timezone, timedelta
from pathlib import Path

from hydra_data_quality import load_and_check


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent.parent
else:
    BASE_DIR = Path(__file__).resolve().parent
CSV_FILE = BASE_DIR / "observer_data" / "eurusd_guest_candles.csv"
LOG_FILE = BASE_DIR / "observer_data" / "ai_analysis_log.txt"

MODEL = "qwen2.5:7b"
OLLAMA_URL = "http://localhost:11434/api/generate"

TECHNICAL_SCRIPT = BASE_DIR / "hydra_technical_metrics.py"
TECHNICAL_EXE = BASE_DIR / "HydraTechnicalMetrics" / "HydraTechnicalMetrics.exe"

WINDOW = 200


def find_data_gaps(candles):
    """Проверяет непрерывность переданного рабочего окна."""

    gaps = []

    for previous, current in zip(candles[:-1], candles[1:]):
        delta = current["time"] - previous["time"]

        if delta != timedelta(minutes=1):
            missing = max(
                0,
                int(delta.total_seconds() // 60) - 1,
            )

            gaps.append(
                f"{previous['time'].isoformat()} -> "
                f"{current['time'].isoformat()}: "
                f"пропущено минут: {missing}"
            )

    return gaps


def prepare_candles(candles):
    """Преобразует проверенные свечи в JSON-совместимый формат."""

    prepared = []

    for candle in candles:
        prepared.append({
            "datetime_utc": candle["time"].isoformat(),
            "open": str(candle["open"]),
            "high": str(candle["high"]),
            "low": str(candle["low"]),
            "close": str(candle["close"]),
        })

    return prepared


def get_technical_metrics():
    """????????? ??????????? ?????? ? ???????? ?? ???????."""

    frozen = getattr(sys, "frozen", False)

    if frozen:
        if not TECHNICAL_EXE.exists():
            raise RuntimeError(
                f"Technical EXE not found: {TECHNICAL_EXE}"
            )
        command = [str(TECHNICAL_EXE)]
        output_encoding = "cp1251"
    else:
        command = [sys.executable, str(TECHNICAL_SCRIPT)]
        output_encoding = "utf-8"

    result = subprocess.run(
        command,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=False,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=60,
    )

    stdout = result.stdout.decode(
        output_encoding, errors="replace"
    )
    stderr = result.stderr.decode(
        output_encoding, errors="replace"
    )

    if result.returncode != 0:
        details = (stdout + "\\n" + stderr).strip()
        raise RuntimeError(
            f"Technical module returned code {result.returncode}.\\n"
            + details[-4000:]
        )

    report = stdout.strip()

    if not report:
        raise RuntimeError("Technical module returned an empty report.")

    return report


def build_prompt(technical_report, candles, gaps):
    """Формирует запрос к Qwen на основе проверенных данных."""

    data_status = (
        "\n".join(f"- {gap}" for gap in gaps)
        if gaps
        else "В последних 200 свечах временных разрывов нет."
    )

    return f"""
Ты — аналитический помощник Hydra AI Trader. Отвечай по-русски.

СТРОГИЕ ПРАВИЛА:

1. Единственный источник числовых технических показателей —
   блок «ТЕХНИЧЕСКИЙ ОТЧЁТ PYTHON».
2. Не пересчитывай проценты, пипсы, средние, стандартное отклонение,
   количество свечей или диапазоны.
3. Не меняй местами интервалы 5, 15 и 30 минут.
4. Не придумывай причины движения, новости, уровни поддержки
   или сопротивления.
5. Разделяй подтверждённые факты и осторожную интерпретацию.
6. Не давай торговых сигналов и рекомендаций открыть или закрыть сделку.
7. Не обещай прибыль.
8. Не классифицируй волатильность словами «низкая» или «высокая»
   без заданного числового порога.
9. Не утверждай, что построил или просмотрел график.
10. Если данных недостаточно, прямо сообщи об этом.

ФОРМАТ ОТВЕТА:

- Факты Python: кратко перечисли динамику, волатильность
  и качество данных.
- Наблюдение по последним свечам: осторожно опиши последовательность OHLC.
- Ограничения: укажи, чего данные не позволяют заключить.

ТЕХНИЧЕСКИЙ ОТЧЁТ PYTHON:
{technical_report}

ПРОВЕРКА ВРЕМЕНИ ПОСЛЕДНИХ 200 СВЕЧЕЙ:
{data_status}

ПОСЛЕДНИЕ СВЕЧИ OHLC:
{json.dumps(candles[-WINDOW:], ensure_ascii=False)}
""".strip()


def extract_python_changes(report):
    """Извлекает рассчитанные Python изменения за интервалы."""

    changes = {}

    patterns = (
        r"Изменение за {n} интервалов:\s*([+-]?\d+(?:\.\d+)?)%",
        r"За {n} минут:\s*([+-]?\d+(?:\.\d+)?)%",
    )

    for minutes in (5, 15, 30):
        for pattern in patterns:
            match = re.search(
                pattern.format(n=minutes),
                report,
                flags=re.IGNORECASE,
            )

            if match:
                changes[minutes] = float(match.group(1))
                break

    return changes


def build_authoritative_summary(report):
    """Собирает факты из отчёта Python без самостоятельного пересчёта."""

    changes = extract_python_changes(report)

    lines = [
        "ПОДТВЕРЖДЁННЫЕ ФАКТЫ (РАССЧИТАНО PYTHON):"
    ]

    for minutes in (5, 15, 30):
        if minutes not in changes:
            lines.append(
                f"- Изменение за {minutes} минут: не рассчитано."
            )
            continue

        value = changes[minutes]

        direction = (
            "рост" if value > 0
            else "снижение" if value < 0
            else "без изменения"
        )

        lines.append(
            f"- За {minutes} минут: {value:+.5f}% ({direction})."
        )

    labels = (
        "Средний high-low диапазон:",
        "Средний диапазон high-low:",
        "Максимальный диапазон свечи:",
        "Минимальный диапазон свечи:",
        "Стандартное отклонение close-to-close:",
        "Стандартное отклонение изменений close-to-close:",
        "Свечей в расчёте:",
        "Последняя свеча UTC:",
        "Последняя цена закрытия:",
        "Рост закрытия между соседними строками:",
        "Снижение закрытия между соседними строками:",
        "Без изменения:",
        "Некорректных строк пропущено:",
        "Повторных временных меток удалено:",
        "Временных разрывов более 1.5 минут:",
    )

    for line in report.splitlines():
        stripped = line.strip()

        if any(stripped.startswith(label) for label in labels):
            lines.append("- " + stripped)

    return "\n".join(lines), changes


def validate_ai_direction(answer, changes):
    """
    Проверяет только явные утверждения о направлении,
    привязанные к конкретному временному интервалу.
    """

    text = answer.lower().replace("ё", "е")
    contradictions = []

    for minutes, value in sorted(changes.items()):
        interval_pattern = (
            rf"(?:за последние\s+)?{minutes}\s+минут"
            rf"(?:а|ы)?"
        )

        direction_patterns = (
            (
                "снижение",
                r"(?:снижение|падение|снизилась|упала|"
                r"движется вниз|идет вниз)",
            ),
            (
                "рост",
                r"(?:рост|повышение|выросла|повысилась|"
                r"движется вверх|идет вверх)",
            ),
        )

        for direction, pattern in direction_patterns:
            for match in re.finditer(pattern, text):
                start = max(0, match.start() - 100)
                context = text[start:match.end()]

                if not re.search(interval_pattern, context):
                    continue

                if re.search(
                    r"(?:не наблюдается|не подтверждается|"
                    r"нельзя утверждать|нет оснований)",
                    context,
                ):
                    continue

                if value > 0 and direction == "снижение":
                    contradictions.append(
                        f"Qwen описывает снижение за {minutes} минут, "
                        "но Python рассчитал рост."
                    )
                    break

                if value < 0 and direction == "рост":
                    contradictions.append(
                        f"Qwen описывает рост за {minutes} минут, "
                        "но Python рассчитал снижение."
                    )
                    break

    return list(dict.fromkeys(contradictions))


def main():
    print("\n========== HYDRA AI ANALYZER ==========")
    print("Проверяю качество рыночных данных...")

    if not CSV_FILE.exists():
        print(f"CSV не найден: {CSV_FILE}")
        return 3

    # 1. Общая проверка качества данных.
    result = load_and_check(CSV_FILE)

    status = result["status"]
    report = result["report"]
    candles = result["candles"]

    print(f"Статус данных: {status}")
    print(f"Всего строк: {report['rows_total']}")
    print(f"Некорректных строк: {report['rows_invalid']}")
    print(f"Дубликатов: {report['duplicates']}")
    print(f"Разрывов во всей истории: {len(report['gaps'])}")

    if report["errors"]:
        print("\nОбнаружены ошибки данных:")

        for error in report["errors"]:
            print("-", error)

        print("Qwen не запускается.")
        return 3

    if status != "FRESH":
        print("\nАНАЛИЗ ЗАБЛОКИРОВАН.")
        print("Причина: данные не имеют статуса FRESH.")
        print("Ollama и Qwen не запускаются.")
        return 2

    # 2. Проверка рабочего окна.
    if len(candles) < WINDOW:
        print("\nАНАЛИЗ ЗАБЛОКИРОВАН.")
        print(f"Недостаточно свечей: {len(candles)} из {WINDOW}.")
        return 4

    recent = candles[-WINDOW:]
    gaps = find_data_gaps(recent)

    if gaps:
        print("\nАНАЛИЗ ЗАБЛОКИРОВАН.")
        print("Причина: разрывы в последних 200 свечах.")

        for gap in gaps[:10]:
            print("-", gap)

        print("Ollama и Qwen не запускаются.")
        return 4

    print("Последние 200 свечей непрерывны.")
    print("Проверка качества пройдена.")

    # 3. Подготовка только проверенных свечей.
    prepared_candles = prepare_candles(recent)

    # 4. Технический скрипт проверяет данные повторно.
    technical_report = get_technical_metrics()

    print("\n--- ТЕХНИЧЕСКИЙ РАСЧЁТ PYTHON ---\n")
    print(technical_report)

    authoritative_summary, python_changes = (
        build_authoritative_summary(technical_report)
    )

    # 5. Подготовка запроса.
    prompt = build_prompt(
        technical_report,
        prepared_candles,
        gaps,
    )

    prompt += """

ДОПОЛНИТЕЛЬНОЕ ОГРАНИЧЕНИЕ:
- Не пересчитывай технические показатели.
- Не переиначивай числа и интервалы из отчёта Python.
- Не выдавай интерпретацию за подтверждённый факт.
- Если структуру свечей нельзя уверенно описать, скажи об этом.
"""

    payload = json.dumps({
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.1,
        },
    }).encode("utf-8")

    request = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    # 6. Только теперь обращаемся к Ollama.
    print("\nОтправляю проверенные данные в локальную модель...")

    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.loads(response.read().decode("utf-8"))

    answer = result.get("response", "").strip()

    if not answer:
        raise RuntimeError("Qwen вернула пустой ответ.")

    timestamp = datetime.now(timezone.utc).isoformat()
    last_candle_time = prepared_candles[-1]["datetime_utc"]

    contradictions = validate_ai_direction(
        answer,
        python_changes,
    )

    # 7. Сохранение результата.
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    with LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(f"\n{'=' * 70}\n")
        file.write(f"Время анализа UTC: {timestamp}\n")
        file.write(f"Модель: {MODEL}\n")
        file.write(f"Последняя свеча: {last_candle_time}\n")
        file.write("\n--- ФАКТЫ PYTHON ---\n")
        file.write(authoritative_summary + "\n")
        file.write("\n--- ПРОВЕРКА QWEN ---\n")

        if contradictions:
            file.write(
                "НЕСОГЛАСОВАННОСТЬ: "
                + " | ".join(contradictions)
                + "\n"
            )
        else:
            file.write(
                "Явное противоречие направления не обнаружено.\n"
            )

        file.write(answer + "\n")

    print("\n--- ПОДТВЕРЖДЁННЫЕ ФАКТЫ: PYTHON ---\n")
    print(authoritative_summary)

    print("\n--- ДОПОЛНИТЕЛЬНОЕ НАБЛЮДЕНИЕ QWEN ---\n")

    if contradictions:
        print("СТАТУС: ОБНАРУЖЕНЫ ВОЗМОЖНЫЕ ПРОТИВОРЕЧИЯ.")

        for item in contradictions:
            print("-", item)
    else:
        print(
            "Автоматическая проверка явных противоречий "
            "не выявила."
        )

    print(answer)
    print(f"\nРезультат сохранён в: {LOG_FILE}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())

    except urllib.error.URLError as error:
        print("\nНе удалось подключиться к Ollama.")
        print("Проверь, запущена ли Ollama.")
        print(error)
        sys.exit(1)

    except Exception as error:
        print(f"\nОшибка анализа: {error!r}")
        sys.exit(1)
