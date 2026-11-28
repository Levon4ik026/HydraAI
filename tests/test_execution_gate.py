import unittest
from datetime import datetime, timedelta, timezone
from demo_execution_worker import market_rejection, signal_rejection, CANDIDATE_CONTRACT

class ExecutionGateTests(unittest.TestCase):
    def test_candidate_contracts_match_five_strategies(self):
        self.assertEqual(CANDIDATE_CONTRACT, {
            "CAND-001": ("PUT", 5), "CAND-008": ("CALL", 30),
            "CAND-010": ("PUT", 60), "CAND-012": ("PUT", 5),
            "CAND-014": ("CALL", 30),
        })

    def test_closed_market_is_blocked(self):
        self.assertIn("MARKET_CLOSED", market_rejection({"status":"MARKET_CLOSED","symbol":"EURUSD","active":False,"is_otc":False,"payout_ratio":.92,"timeframes_seconds":[300],"metadata_age_seconds":1,"positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1},5))
    def test_payout_below_92_is_blocked(self):
        self.assertIn("LOW_PAYOUT", market_rejection({"status":"LOW_PAYOUT","symbol":"EURUSD","active":True,"is_otc":False,"payout_ratio":.50,"timeframes_seconds":[300],"metadata_age_seconds":1,"positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1},5))
    def test_otc_is_blocked(self):
        self.assertIn("OTC", market_rejection({"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":True,"payout_ratio":.95,"timeframes_seconds":[300],"metadata_age_seconds":1,"positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1},5))
    def test_unavailable_expiry_is_blocked(self):
        self.assertIn("not offered", market_rejection({"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,"payout_ratio":.95,"timeframes_seconds":[60,120,180,300],"metadata_age_seconds":1,"positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1},30))
    def test_worker_does_not_assume_zero_open_positions(self):
        from pathlib import Path
        source=(Path(__file__).resolve().parents[1]/"demo_execution_worker.py").read_text(encoding="utf-8")
        self.assertNotIn("open_positions=0", source)
        self.assertIn("int(snapshot[\"open_positions\"])", source)
        self.assertIn("expected_price=entry_price", source)

    def test_missing_open_position_snapshot_is_blocked(self):
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":.95,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "quote_price":1.1,"quote_age_seconds":1}
        self.assertIn("open-position snapshot", market_rejection(snap,5))

    def test_existing_open_position_is_blocked(self):
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":.95,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "positions_verified":True,"open_positions":1,"quote_price":1.1,"quote_age_seconds":1}
        self.assertIn("1 open position", market_rejection(snap,5))

    def test_missing_broker_quote_is_blocked(self):
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":.95,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "positions_verified":True,"open_positions":0}
        self.assertIn("broker EURUSD quote", market_rejection(snap,5))

    def test_stale_broker_quote_is_blocked(self):
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":.95,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":8}
        self.assertIn("quote is stale", market_rejection(snap,5))

    def test_stale_live_tick_is_blocked(self):
        now=datetime.now(timezone.utc)
        self.assertIn("stale", signal_rejection({"tick_time":(now-timedelta(seconds=10)).isoformat(),"entry_time":now.isoformat()},now))

    def test_worker_does_not_require_first_trade_verification(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / "demo_execution_worker.py").read_text(encoding="utf-8")
        self.assertNotIn("verification_rejection", source)
        self.assertNotIn("adapter_verification_ok", source)
        self.assertNotIn("demo_order_adapter_verified.json", source)

    def test_low_payout_blocked_without_demo_test_mode(self):
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":.84,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1}
        self.assertIn("below 92%", market_rejection(snap,5))

    def test_low_payout_allowed_only_with_demo_test_mode(self):
        import os
        from unittest.mock import patch
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":.84,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1}
        with patch.dict(os.environ,{"HYDRA_DEMO_TEST_MODE":"1"}):
            self.assertIsNone(market_rejection(snap,5))

    def test_invalid_payout_never_allowed_in_demo_test_mode(self):
        import os
        from unittest.mock import patch
        snap={"status":"ACTIVE","symbol":"EURUSD","active":True,"is_otc":False,
              "payout_ratio":1.2,"timeframes_seconds":[300],"metadata_age_seconds":1,
              "positions_verified":True,"open_positions":0,"quote_price":1.1,"quote_age_seconds":1}
        with patch.dict(os.environ,{"HYDRA_DEMO_TEST_MODE":"1"}):
            self.assertIn("invalid", market_rejection(snap,5))

if __name__ == "__main__": unittest.main()
