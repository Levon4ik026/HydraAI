"""Publish the collector's current recovery session to the execution worker."""
import json
import os
from pathlib import Path


def marker_path():
    value = os.getenv("HYDRA_V7_FEED_MARKER")
    return Path(value) if value else None


def publish_feed_status(message):
    path = marker_path()
    if path is not None:
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(message), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            # Remove any previous READY token before reporting a failed write.
            path.unlink(missing_ok=True)
            raise
        finally:
            tmp.unlink(missing_ok=True)


def ready_session():
    path = marker_path()
    if path is None:
        return None
    try:
        message = json.loads(path.read_text(encoding="utf-8"))
        if message["status"] == "CONNECTED":
            return message["time"]
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return None
