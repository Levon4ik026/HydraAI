# HydraAI DEMO — интеграционный статус

См. `DEMO_RELEASE_STATUS_RU.md` для полного перечня исправлений и обязательных Windows-проверок.

В текущем исходном пакете интегрированы адаптивный монитор, пять кандидатов, DEMO worker и Pocket Option adapter. Автоматические заявки возможны только при явном разрешении пользователя в GUI и после проверочной закрытой DEMO-сделки.

Текущие проверки: 43 unit-теста пройдены; Python compile check пройден. Windows EXE и брокерская сделка в этой среде не проверялись. До прохождения `BUILD_DEMO_WINDOWS.ps1`, `check_demo_payout.py` и `verify_demo_order.py` выпуск не считается завершённым.

Жёсткие ограничения: DEMO EURUSD only, no OTC, no REAL, no martingale, stake=1, max one open position, daily loss stop=3 units, payout floor=92%.
