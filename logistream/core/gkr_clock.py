"""#87: synthetic UTC valid instant -> date-only GKR query. No clock or tzdb."""
from datetime import date, datetime, timedelta, timezone
import re

from logistream.core.gkr import Context, Query


def _fixed_zone(label):
    if label == "UTC":
        return timezone.utc
    match = re.fullmatch(r"UTC([+-])([0-9]{2}):([0-9]{2})", label)
    if not match:
        raise ValueError("explicit UTC or fixed UTC offset required")
    sign, hours, minutes = match.groups()
    magnitude = int(hours) * 60 + int(minutes)
    if int(minutes) >= 60 or magnitude > 14 * 60 or label == "UTC-00:00":
        raise ValueError("unsupported fixed offset")
    return timezone(timedelta(minutes=-magnitude if sign == "-" else magnitude))


def query_at_utc_v1(entity: str, attribute: str, *, valid_utc: datetime,
                    known_through: date, context: Context) -> Query:
    """Convert only valid time. The caller supplies an inclusive local knowledge day.

    Reject unsupported clocks before evaluation. No inference of sub-day knowledge
    from records that only identify a day. Context labels remain exact.
    """
    if type(context) is not Context:
        raise ValueError("explicit context required")
    if type(valid_utc) is not datetime or valid_utc.tzinfo is not timezone.utc or valid_utc.fold:
        raise ValueError("expected an unambiguous datetime with timezone.utc")
    try:
        valid_day = valid_utc.astimezone(_fixed_zone(context.tz)).date()
    except OverflowError as exc:
        raise ValueError("local day outside supported date range") from exc
    return Query(entity, attribute, valid_day, known_through, context)
