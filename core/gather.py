"""Gather a week of fares: look up, persist and update the booking horizon.

Shared by `search` and `refresh-price-data`. Results are saved after every
lookup. When the cheapest price changes from the previous lookup the old price
is appended to price_history on that day's record.
"""

import datetime as dt
from typing import Callable, NamedTuple

from core.client import TrainClient
from core.config import JourneyConfig
from core.directions import Direction, morning_direction, other_trains_key
from core.fares import TrainOption, options_from_record
from core.lookup import lookup_day
from core.storage import (
    save_day, clear_day_direction, write_meta, updated_horizon, META_KEY,
)


class WeekOutcome(NamedTuple):
    """What a week's gathering did. `found` — any date had trains (cached or
    fresh). `fetched` — at least one date actually hit the network (a fully
    cached week is False, so refresh can skip its between-week pause). `failed` —
    at least one date's lookup hit a server/transport error, so an empty week may
    be incomplete rather than genuinely beyond the booking horizon."""
    found: bool
    fetched: bool
    failed: bool = False


def day_payload(options: list[TrainOption], checked_at: str,
                previous: dict | None = None,
                direction: Direction | None = None) -> dict:
    """Build the JSON-serialisable record for one day's direction.

    `direction` selects which record keys are written (morning uses the original
    keys; evening uses parallel "evening_*" keys). The other direction's data in
    `previous` is carried through untouched, so a single day record holds both.

    If previous data exists and this direction's cheapest price has changed, the
    old price is appended to that direction's history so the movement shows later.
    """
    if direction is None:
        trains_key, history_key, checked_key = "trains", "price_history", "checked_at"
    else:
        trains_key, history_key, checked_key = (
            direction.trains_key, direction.history_key, direction.checked_key)

    trains = [
        {"depart": o.depart, "price_pence": o.price_pence, "is_advance": o.is_advance}
        for o in options
    ]

    history = list(previous.get(history_key, [])) if previous else []

    if previous and options:
        prev_trains = previous.get(trains_key, [])
        if prev_trains:
            prev_cheapest = min(prev_trains, key=lambda t: t["price_pence"])["price_pence"]
            new_cheapest = min(options, key=lambda o: o.price_pence).price_pence
            if prev_cheapest != new_cheapest:
                history.append({
                    "checked_at": previous[checked_key],
                    "cheapest_pence": prev_cheapest,
                })

    # Start from the existing day so the opposite direction's keys are preserved.
    payload: dict = dict(previous) if previous else {}
    payload[checked_key] = checked_at
    payload[trains_key] = trains
    if history:
        payload[history_key] = history
    else:
        payload.pop(history_key, None)
    return payload


def _checked_today(prev: dict | None, direction: Direction, today: str) -> bool:
    """True if `prev` already holds this direction's trains, checked today.

    Only train-days are guarded: a no-train day clears its check marker, so it
    is never seen as "already done" and may still be re-checked.
    """
    if not prev or not prev.get(direction.trains_key):
        return False
    return (prev.get(direction.checked_key) or "")[:10] == today


def gather_week(client: TrainClient, cfg: JourneyConfig, dates: list[dt.date],
                now: str, existing: dict, direction: Direction | None = None,
                on_day: Callable[[dt.date, list[TrainOption] | None], None] | None = None
                ) -> WeekOutcome:
    """Look up, persist, and update the horizon for each date in a week.

    Operates on one `direction` (morning by default). Days with trains are
    saved under that direction's keys; days with none have only that direction
    cleared (the other direction's data is preserved) and feed the shared
    booking-horizon marker.

    A date whose trains were already fetched today (for this direction) is reused
    from the record without a network call — we never fetch the same thing twice
    in a day — and still reported to `on_day`. `on_day(date, options)` is called
    after each date, letting callers stream output or drive a progress bar.

    Returns a WeekOutcome(found, fetched). Shared by `search` and
    `refresh-price-data`.
    """
    direction = direction or morning_direction(cfg)
    today = now[:10]
    train_dates: list[str] = []
    no_train_dates: list[str] = []
    fetched = False
    failed = False
    for date in dates:
        ds = date.isoformat()
        prev = existing.get(ds)
        if _checked_today(prev, direction, today):
            # Already gathered today — reprint the saved trains, no network.
            options = options_from_record(prev[direction.trains_key])
            train_dates.append(ds)
        else:
            fetched = True
            options = lookup_day(client, cfg, date, direction)
            if options is None:
                # Lookup failed — leave any saved data alone and keep this day out
                # of the horizon calculation (its emptiness is unreliable).
                failed = True
            elif options:
                save_day(cfg.storage_path, ds,
                         day_payload(options, now, prev, direction))
                train_dates.append(ds)
            else:
                clear_day_direction(cfg.storage_path, ds, direction,
                                    other_trains_key(direction))
                no_train_dates.append(ds)
        if on_day is not None:
            on_day(date, options)

    meta = updated_horizon(existing.get(META_KEY), train_dates, no_train_dates, now)
    write_meta(cfg.storage_path, meta)
    return WeekOutcome(found=bool(train_dates), fetched=fetched, failed=failed)
