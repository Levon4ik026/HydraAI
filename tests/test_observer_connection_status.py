import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from main import HydraWindow


class ObserverStatusTests(unittest.TestCase):
    def test_disconnect_and_retry_keep_interface_waiting(self):
        window = SimpleNamespace(
            observer=Mock(),
            observer_stdout_buffer="",
            connection_status="CONNECTED",
            live_price=1.1,
            live_candle={"open": 1.1},
            last_quality={"status": "FRESH"},
            last_adaptive_result={"selected_candidate": "fixture"},
            adaptive_status=Mock(),
            signal=Mock(),
            connection=Mock(),
            log=Mock(),
            refresh_data=Mock(),
            handle_live_tick=Mock(),
            _adaptive_session_started=True,
        )

        def status_line(status):
            return "HYDRA_STATUS|" + json.dumps({"status": status}) + "\n"

        window.observer.readAllStandardOutput.return_value = (
            status_line("DISCONNECTED") + status_line("CONNECTING")
        ).encode()
        HydraWindow.read_observer(window)

        self.assertEqual(window.connection_status, "CONNECTING")
        self.assertIsNone(window.last_quality)
        self.assertIsNone(window.last_adaptive_result)
        self.assertIsNone(window.live_price)
        self.assertIsNone(window.live_candle)
        self.assertEqual(window.adaptive_status.set.call_args.args[0], "WAIT")

        # A buffered tick cannot repopulate live state while history is pending.
        HydraWindow.handle_live_tick(window, {"price": 1.1})
        self.assertIsNone(window.live_price)

        window.observer.readAllStandardOutput.return_value = status_line("CONNECTED").encode()
        HydraWindow.read_observer(window)
        self.assertEqual(window.connection_status, "CONNECTED")
        self.assertEqual(window.refresh_data.call_count, 3)
