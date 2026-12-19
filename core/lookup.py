"""Look up one day's trains for one direction (the network side of a search)."""

import datetime as dt

from core.client import TrainClient, TrainApiError
from core.config import JourneyConfig
from core.directions import Direction, morning_direction
from core.fares import parse_plan, build_options, TrainOption
from core.output import warn


def lookup_day(client: TrainClient, cfg: JourneyConfig, date: dt.date,
               direction: Direction | None = None) -> list[TrainOption] | None:
    """Fetch every TrainOption in the window for one date and direction (network).

    The journey-plan response carries no departure times — only journey refs and
    fares — so we fetch the detail (which has the times) for every journey it
    returns and sort by departure. We keep the lot: the detail calls have already
    been made by then, so trimming would cost nothing and only hide trains later
    in the window that might be cheaper than the early ones. A window returns
    only a handful of journeys. For the evening the plan's origin resolves to
    London Bridge, so the detail times are already the London Bridge departures.

    Returns the window's options in departure order, `[]` when the window is
    genuinely empty (or beyond the booking horizon), or `None` when the lookup
    failed (server error) or any train's detail could not be fetched — so the
    caller can leave that day's saved data untouched rather than overwriting it
    with an incomplete or empty day.
    """
    direction = direction or morning_direction(cfg)
    start = f"{date.isoformat()}T{direction.window_start}:00"
    end = f"{date.isoformat()}T{direction.window_end}:00"
    try:
        plan = client.plan_day(direction.origin_nlc, direction.destination_nlc, start, end)
    except TrainApiError as e:
        warn(f"  lookup failed ({e}); leaving {date.isoformat()} unchanged")
        return None
    if not plan:
        return []
    skipped = []

    def fetch_detail(ref):
        detail = client.journey_detail(ref)
        if detail is None:
            skipped.append(ref)
        return detail

    options = build_options(parse_plan(plan), fetch_detail=fetch_detail)
    if skipped:
        # A partial day would overwrite a saved record that still had the
        # skipped train, and could log a false price change. Leave it alone.
        warn(f"  {len(skipped)} train(s) skipped; leaving {date.isoformat()} unchanged")
        return None
    return options
