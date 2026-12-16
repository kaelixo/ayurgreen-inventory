"""Business-day helpers in the shop's time zone (settings.TIMEZONE, default Asia/Kolkata).

Use local_today() instead of date.today(), which follows the server's own clock
(often UTC in containers) and would change day 5.5 hours late in India.
"""
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache

from app.core.config import settings


@lru_cache(maxsize=1)
def business_tz() -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(settings.TIMEZONE)
    except Exception:
        # No tz database available (for example Windows without tzdata): India has no DST.
        return timezone(timedelta(hours=5, minutes=30), "IST")


def local_now() -> datetime:
    return datetime.now(business_tz())


def local_today() -> date:
    return local_now().date()
