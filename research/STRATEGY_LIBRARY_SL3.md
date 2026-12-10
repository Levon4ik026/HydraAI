# SL3 frozen specification
- FX12: CCI Correction (https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/cci-correction): M30 persistent bias at ±100, M5 correction beyond opposing 100, zero recross.
- FX13: Moving Momentum (https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/moving-momentum): SMA20/150, stochastic 14/3 correction, MACD 12/26/9 histogram zero crossing.
- FX18: Stochastic Pop and Drop (https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/stochastic-pop-and-drop): Stoch70/3 bias, ADX14<20, Stoch14/3 cross 80/20; OHLC-only approximation without volume.
- FX27: Gartley (https://harmonictrader.com/harmonic-patterns/gartley-pattern/): fixed ratios, 0.05 absolute tolerance for B/D, confirmed D pivot; partial approximation.
- FX30: Alexander filter family (https://www.sciencedirect.com/science/article/pii/S1042443110000661): 0.1% intraday threshold, direction switch relative to running extreme. Threshold is a Hydra adaptation, not claimed sourced optimum.
- Other geometry: chart-pattern concepts from SL1; exact numeric rules are Hydra implementations frozen in code. All use M5, 3-bar pivot confirmation; no future pivots at entry. FX28 deferred: missing gap provenance.
- Same 5/15/30/60 expiries and historical gates as SL2. No new quote data, no production changes.
