$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path $python)) { throw 'Сначала выполни BUILD_DEMO_WINDOWS.ps1.' }

Write-Host 'Шаг 1/2: read-only preflight. Сделки не открываются.' -ForegroundColor Cyan
& $python .\check_demo_payout.py
if ($LASTEXITCODE -ne 0) { throw 'Preflight не пройден. Проверочная сделка НЕ запускается.' }

Write-Host ''
Write-Host 'Шаг 2/2: одна ручная проверочная DEMO-сделка EURUSD, ставка 1, экспирация 5 минут.' -ForegroundColor Yellow
Write-Host 'Скрипт запросит направление CALL/PUT и отдельное подтверждение YES.' -ForegroundColor Yellow
& $python .\verify_demo_order.py
if ($LASTEXITCODE -ne 0) { throw 'Проверочная сделка не подтверждена. Автоисполнение остаётся заблокированным.' }

$marker = Join-Path $PSScriptRoot 'observer_data\demo_order_adapter_verified.json'
$distData = Join-Path $PSScriptRoot 'dist\observer_data'
if (!(Test-Path $marker)) { throw 'Не создан файл подтверждения закрытой DEMO-сделки.' }
New-Item -ItemType Directory -Path $distData -Force | Out-Null
Copy-Item $marker (Join-Path $distData 'demo_order_adapter_verified.json') -Force
Write-Host ''
Write-Host 'DEMO_VERIFICATION_OK. Маркер скопирован в dist\observer_data.' -ForegroundColor Green
Write-Host 'Теперь запускай dist\HydraAI\HydraAI.exe. Автоисполнение всё равно требует отдельного подтверждения в GUI.' -ForegroundColor Green
