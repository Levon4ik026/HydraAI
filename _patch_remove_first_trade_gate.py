from pathlib import Path
from datetime import datetime
import re
import shutil
import sys

root = Path.cwd()

files = {
    "main": root / "main.py",
    "worker": root / "demo_execution_worker.py",
    "engine": root / "hydra_demo" / "engine.py",
    "tests": root / "tests" / "test_engine.py",
}

for name, path in files.items():
    if not path.is_file():
        raise SystemExit(f"ОШИБКА: файл не найден: {path}")

data = {name: path.read_text(encoding="utf-8") for name, path in files.items()}
updated = dict(data)

# 1. GUI: удаляем обязательное подтверждение первой сделки.
updated["main"], n = re.subn(
    r'(?ms)^        verification_path = BASE.*?^            return\n(?=        if self\.connection_status)',
    '',
    updated["main"]
)
assert n == 1, f"main.py: ожидался 1 блок проверки первой сделки, найдено {n}"

# 2. Worker: удаляем функции проверки файла о первой сделке.
updated["worker"], n = re.subn(
    r'(?ms)^def verification_rejection\(.*?(?=^def market_rejection\()',
    '',
    updated["worker"]
)
assert n == 1, f"worker: ожидался 1 блок verification-функций, найдено {n}"

# 3. Worker: убираем зависимость шлюза от предварительной сделки.
updated["worker"], n = re.subn(
    r'(?m)^    gate = DemoExecutionGate\(account_mode="DEMO", instrument="EURUSD", otc=False,\n'
    r'                             broker_adapter_verified=adapter_verification_ok\(\), explicit_live_authorization=False\)',
    '    gate = DemoExecutionGate(account_mode="DEMO", instrument="EURUSD", otc=False, explicit_live_authorization=False)',
    updated["worker"]
)
assert n == 1, f"worker: ожидалась 1 инициализация gate, найдено {n}"

# 4. Worker: убираем блокировку запуска по файлу подтверждения.
updated["worker"], n = re.subn(
    r'(?ms)^    if not adapter_verification_ok\(\):\n'
    r'        emit\("BLOCKED".*?\n'
    r'        return 5\n',
    '',
    updated["worker"]
)
assert n == 1, f"worker: ожидался 1 startup verification gate, найдено {n}"

# 5. Engine: убираем параметр и проверку предварительной сделки.
updated["engine"], n1 = re.subn(
    r'broker_adapter_verified=False,',
    '',
    updated["engine"]
)
updated["engine"], n2 = re.subn(
    r';\s*self\.broker_adapter_verified=broker_adapter_verified',
    '',
    updated["engine"]
)
updated["engine"], n3 = re.subn(
    r'(?m)^\s*if not self\.broker_adapter_verified:return False,.*\n',
    '',
    updated["engine"]
)
assert (n1, n2, n3) == (1, 1, 1), f"engine: неожиданные количества замен: {(n1, n2, n3)}"

# 6. Tests: теперь DEMO без первой сделки должен проходить остальные проверки.
old_test = (
    '    def test_execution_fails_closed_by_default(self):\n'
    '        gate=DemoExecutionGate(); ok,reason=gate.can_submit(feed_ok=True,payout=.95,open_positions=0,daily_loss_units=0); self.assertFalse(ok); self.assertIn("not verified",reason)\n'
)
new_test = (
    '    def test_execution_allowed_without_prior_trade_verification(self):\n'
    '        gate=DemoExecutionGate()\n'
    '        ok,reason=gate.can_submit(feed_ok=True,payout=.95,open_positions=0,daily_loss_units=0)\n'
    '        self.assertTrue(ok, reason)\n'
)
assert updated["tests"].count(old_test) == 1, "test_engine.py: старый тест не найден ровно один раз"
updated["tests"] = updated["tests"].replace(old_test, new_test)

# Убираем устаревший аргумент из остальных тестов.
updated["tests"], n = re.subn(r'\s*broker_adapter_verified=True,?', '', updated["tests"])
assert n >= 4, f"test_engine.py: ожидались устаревшие аргументы в тестах, найдено {n}"

# Проверяем всё до записи: никаких скрытых ссылок на старый механизм.
for name in ("main", "worker", "engine", "tests"):
    if "broker_adapter_verified" in updated[name]:
        raise SystemExit(f"ОШИБКА: в {name} осталась ссылка broker_adapter_verified")
if "adapter_verification_ok" in updated["worker"] or "verification_rejection" in updated["worker"]:
    raise SystemExit("ОШИБКА: в worker остались функции предварительной верификации")
if "demo_order_adapter_verified.json" in updated["main"] or "demo_order_adapter_verified.json" in updated["worker"]:
    raise SystemExit("ОШИБКА: осталась зависимость от файла первой сделки")

# Сначала резервные копии всех файлов, затем запись изменений.
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backups = []
for name, path in files.items():
    backup = path.with_name(path.name + ".before_remove_first_trade_" + stamp + ".bak")
    shutil.copy2(path, backup)
    backups.append(backup)

for name, path in files.items():
    path.write_text(updated[name], encoding="utf-8", newline="\n")

print("PATCH_APPLIED")
print("Резервные копии:")
for p in backups:
    print(p)
print("Изменены: main.py, demo_execution_worker.py, hydra_demo/engine.py, tests/test_engine.py")
