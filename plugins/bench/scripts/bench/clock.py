"""Time for bench retro: the current time (SDD_BENCH_NOW overrides it), ISO 8601 parsing and UTC output."""
import datetime as dt
import os
import re

NOW_ENV = "SDD_BENCH_NOW"
_DATE_TIME = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})", re.ASCII)


def parse_datetime(text):
    """Return an aware datetime for an ISO 8601 date-time with seconds and an offset, else None."""
    if not isinstance(text, str):
        return None
    match = _DATE_TIME.fullmatch(text)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in match.groups()[:6])
    offset = match.group(7)
    if offset == "Z":
        tz = dt.timezone.utc
    else:
        sign = -1 if offset[0] == "-" else 1
        hours, minutes = int(offset[1:3]), int(offset[4:6])
        if hours > 23 or minutes > 59:
            return None
        tz = dt.timezone(sign * dt.timedelta(hours=hours, minutes=minutes))
    try:
        return dt.datetime(year, month, day, hour, minute, second, tzinfo=tz)
    except ValueError:
        return None


def now():
    """The current UTC time, or the SDD_BENCH_NOW date-time when that variable is set."""
    override = os.environ.get(NOW_ENV)
    if override is None:
        return dt.datetime.now(dt.timezone.utc)
    parsed = parse_datetime(override)
    if parsed is None:
        raise ValueError(f"{NOW_ENV}: must be an ISO 8601 date-time with seconds and an offset: "
                         f"{override}")
    return parsed


def format_utc(value):
    """Write an aware datetime as YYYY-MM-DDTHH:MM:SSZ in UTC."""
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
