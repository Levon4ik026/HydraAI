$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if ($env:OS -ne 'Windows_NT') { throw 'Сборка HydraAI DEMO выполняется только на Windows.' }
$py = Get-Command py -ErrorAction SilentlyContinue
if (!$py) { throw 'Не найден Python Launcher. Установи Python 3.13 x64 с py launcher.' }
& py -3.13 --version
if ($LASTEXITCODE -ne 0) { throw 'Нужен Python 3.13 x64: pocket-option 0.4.0 требует Python >=3.13.' }

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (Test-Path $python) {
    $venvVersion = & $python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($venvVersion.Trim() -ne '3.13') {
        Remove-Item '.venv' -Recurse -Force
    }
}
if (!(Test-Path $python)) {
    & py -3.13 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать .venv.' }
}
& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Не удалось обновить pip.' }
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить зависимости.' }

& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Тесты не прошли. EXE не собираются.' }
& $python -m py_compile main.py demo_execution_worker.py guest_feed_reconnect.py verify_demo_order.py check_demo_payout.py hydra_demo\adaptive.py hydra_demo\engine.py hydra_demo\runtime.py hydra_demo\pocket_option_demo.py
if ($LASTEXITCODE -ne 0) { throw 'Ошибка компиляции Python.' }

Remove-Item 'dist\HydraAI' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item 'dist\HydraObserver' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item 'dist\HydraDemoExecution' -Recurse -Force -ErrorAction SilentlyContinue

& $python -m PyInstaller --noconfirm --clean --onedir --windowed --name HydraAI --distpath dist --workpath build\gui --collect-all tzdata main.py
if ($LASTEXITCODE -ne 0) { throw 'Сборка HydraAI.exe завершилась ошибкой.' }
& $python -m PyInstaller --noconfirm --clean --onedir --console --name HydraObserver --distpath dist --workpath build\observer --collect-all websockets guest_feed_reconnect.py
if ($LASTEXITCODE -ne 0) { throw 'Сборка HydraObserver.exe завершилась ошибкой.' }
& $python -m PyInstaller --noconfirm --clean HydraDemoExecution.spec
if ($LASTEXITCODE -ne 0) { throw 'Сборка HydraDemoExecution.exe завершилась ошибкой.' }

$required = @(
  'dist\HydraAI\HydraAI.exe',
  'dist\HydraObserver\HydraObserver.exe',
  'dist\HydraDemoExecution\HydraDemoExecution.exe'
)
foreach ($file in $required) { if (!(Test-Path $file)) { throw "Не найден ожидаемый EXE: $file" } }
New-Item -ItemType Directory -Path 'dist\observer_data' -Force | Out-Null
Write-Host ''
Write-Host 'BUILD_OK: GUI, Observer и DEMO Worker собраны.' -ForegroundColor Green
Write-Host 'Путь сборки: ' (Resolve-Path 'dist')
Write-Host 'ВНИМАНИЕ: сборка не доказывает успешное подключение/открытие ордера. Сначала запусти check_demo_payout.py, затем verify_demo_order.py и проверь одну закрытую DEMO-сделку.' -ForegroundColor Yellow
