from datetime import datetime, time
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")


def is_weekend_closed(stamp: datetime) -> bool:
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")

    local = stamp.astimezone(NY)
    day = local.weekday()
    clock = local.time()

    return (
        day == 5
        or (day == 4 and clock >= time(17, 0))
        or (day == 6 and clock < time(17, 0))
    )
