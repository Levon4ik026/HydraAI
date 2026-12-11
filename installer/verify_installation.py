"""Run smoke checks on the installed sources and Windows runtime without sockets."""
import os
from pathlib import Path
from unittest.mock import patch
import socket
import sys

sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"


def no_network(*args, **kwargs):
    raise AssertionError("This installation check does not allow network access")


with patch.object(socket.socket, "connect", no_network):
    import main
    from main import QApplication, HydraWindow
    from hydra_demo.v7 import candidates, evaluate
    from datetime import datetime, timedelta, timezone
    import demo_execution_worker
    import guest_feed_reconnect
    import keyring
    import pocket_option
    import numpy
    import pandas
    import websockets

    assert len(candidates()) == len(demo_execution_worker.contract()) == 824
    assert (numpy.__version__, pandas.__version__, websockets.__version__) == ("2.1.3", "2.2.3", "16.0")
    assert main.DATA == guest_feed_reconnect.CSV_PATH
    assert Path(pocket_option.__file__).is_file() and Path(keyring.__file__).is_file()
    entry = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    bars = [dict(time=entry-timedelta(minutes=i), open=1.1, high=1.1002,
                 low=1.0998, close=1.1001+i/1e7) for i in range(299, 0, -1)]
    evaluate(bars, entry)
    app = QApplication([])
    with patch.object(HydraWindow, "check_ollama"):
        window = HydraWindow()
        assert window.connection_status == "STOPPED"
        assert not window.demo_autotrade_enabled
        window.close()
print("Offline installation checks passed.")
