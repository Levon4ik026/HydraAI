# Passive research capture
The existing guest feed already emits HYDRA_TICK lines for accepted live EURUSD quotes. This research-only reader does not open a second connection, change the observer, or submit orders. It does not collect rejected, backfilled or already-saved-minute rows. It retains repeated prices and timestamps; these may be real events or retransmissions. Do not treat this stream as complete exchange ticks or order book data.
 
For an existing UTF-8 stdout log:
```powershell
python research/tick_capture.py --input PATH_TO_EXISTING_LOG --output observer_data/eurusd_research_ticks.csv
```
For a feed already being launched through a terminal pipeline, forward its stdout to this script using stdin, with --output as above. Do not start a second feed alongside the desktop observer. Do not capture credentials; the reader persists only validated tick fields. Receipt time from log import is import time. Use one writer per CSV and retain original source logs. No live capture is performed by CI.
