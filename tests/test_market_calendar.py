from datetime import datetime, timezone, timedelta
import pytest

from hydra_demo.market_calendar import is_weekend_closed


@pytest.mark.parametrize("stamp,expected", [
    ("2026-11-27T21:59:00+00:00", False),
    ("2026-11-27T22:00:00+00:00", True),
    ("2026-11-28T12:00:00+00:00", True),
    ("2026-11-29T21:59:00+00:00", True),
    ("2026-11-29T22:00:00+00:00", False),
    ("2026-11-30T12:00:00+00:00", False),
    ("2026-07-10T20:59:00+00:00", False),
    ("2026-07-10T21:00:00+00:00", True),
    ("2026-07-12T20:59:00+00:00", True),
    ("2026-07-12T21:00:00+00:00", False),
])
def test_market_weekend(stamp, expected):
    assert is_weekend_closed(
        datetime.fromisoformat(stamp)
    ) == expected


def test_timezone_independence():
    utc = datetime(
        2026, 11, 28, 12, tzinfo=timezone.utc
    )

    for offset in (1, 2, 3):
        local = utc.astimezone(
            timezone(timedelta(hours=offset))
        )
        assert is_weekend_closed(local)


def test_naive_timestamp_rejected():
    with pytest.raises(ValueError):
        is_weekend_closed(datetime(2026, 11, 28))
