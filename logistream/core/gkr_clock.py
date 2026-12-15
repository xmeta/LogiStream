"""#87: synthetic UTC valid instant -> date-only GKR query. No clock or tzdb."""
from datetime import date, datetime, timedelta, timezone

from logistream.core.gkr import Context, Query, _zone_offset_minutes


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
        zone = timezone(timedelta(minutes=_zone_offset_minutes(context.tz)))
        valid_day = valid_utc.astimezone(zone).date()
    except OverflowError as exc:
        raise ValueError("local day outside supported date range") from exc
    return Query(entity, attribute, valid_day, known_through, context)
