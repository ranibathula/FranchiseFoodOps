"""Local time for outlets.

Order timestamps are stored in UTC, but things like "weekend offer", "lunch happy hour" and "is this table
booking in the past" depend on the clock where the restaurant is. Set FRANCHISE_TZ (default Asia/Kolkata)
to change it. If the timezone database is missing, India Standard Time (+05:30) is used.
"""
import os
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(os.getenv('FRANCHISE_TZ', 'Asia/Kolkata'))
except Exception:  # unknown zone or no tzdata installed
    TZ = timezone(timedelta(hours=5, minutes=30))


def now_local():
    return datetime.now(TZ)


def to_local(iso):
    """Convert a stored UTC ISO timestamp to the outlet's local datetime."""
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ)
