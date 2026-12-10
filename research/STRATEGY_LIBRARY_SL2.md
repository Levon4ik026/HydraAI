# SL2 frozen first batch
Source concepts: see strategy_library_sl1.json. Checked source pages for FX fixing timing (Journal of Finance DOI 10.1111/jofi.13306), local session effect (SNB WP 2011-04), round levels (NY Fed SR125 and SR150), Connors RSI2 (StockCharts ChartSchool), and Supertrend (TradingView support 43000634738). Code specifies adaptations rather than attributing exact entries to these sources. No current/past profitability claim.
- Fixed expiry set: 5, 15, 30, 60 minutes; no indicator parameter sweep. Short horizons for M5 events, longer horizons for follow-through and session effects. Test all four as diagnostics; nominate one using training only.
- Research splits: first half training, third quarter validation, fourth quarter historical control; previously reused archive, not independent evidence.
- Original sample and WR gates preserved; additional positive 2-pip EV required.
- Do not use any of the results to enable orders. Other concepts remain deferred until formal specification. Prior V8/V15 references unchanged.
