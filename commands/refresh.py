"""refresh-price-data — walk forward week by week, gathering fares until none remain.

Deliberately slow and careful: a randomised pause between weeks keeps us a
polite ordinary customer over a long run. Data is saved as each day is fetched,
so `view` in another terminal shows progress while this is still going. The long
command name is intentional — this is a once-in-a-while bulk job, not a habit.
"""

import datetime as dt
import random
import time

import click

from core.config import load_config, CONFIG_FILE
from core.client import TrainClient
from core.dates import travel_dates
from core.directions import morning_direction, evening_direction
from core.storage import load_record, META_KEY
from core.gather import gather_week

# Used only when no booking horizon has been saved yet. Trains (mostly Anytime
# fares; Advance ones run out sooner) are listed about five months ahead.
DEFAULT_ESTIMATED_WEEKS = 24


def estimated_weeks(record: dict, start: dt.date) -> int:
    """How many weeks the progress bar expects the run to walk (pure).

    Counts from `start` to the saved booking horizon (the earliest date known to
    have no trains), including the empty week that ends the run. It is only an
    estimate — the run stops when a week returns no trains, however many weeks
    that takes — so a missing or already-past horizon falls back to the default.
    """
    horizon = (record.get(META_KEY) or {}).get("no_trains_from")
    if horizon:
        days = (dt.date.fromisoformat(horizon) - start).days
        if days > 0:
            return days // 7 + 1
    return DEFAULT_ESTIMATED_WEEKS


@click.command("refresh-price-data")
@click.option("--evening", "evening", is_flag=True,
              help="Walk the evening return (London → home) instead of the morning.")
def refresh_price_data_command(evening: bool):
    """Refresh fares for every week from tomorrow until no trains are returned.

    Slow by design — set it going and check back later (or watch `view` in
    another terminal). A randomised pause spaces out each week's requests.
    Morning by default; pass --evening for the evening return direction.
    """
    cfg = load_config(CONFIG_FILE)
    direction = evening_direction(cfg) if evening else morning_direction(cfg)
    client = TrainClient(pause_seconds=cfg.request_pause_seconds)

    start = dt.date.today() + dt.timedelta(days=1)
    click.echo(f"{direction.origin_name} → {direction.destination_name}")
    click.echo(f"Refreshing from {start.isoformat()} onwards, "
               f"week by week, until no trains are returned.\n")

    week_date = start
    weeks_done = 0
    stopped_on_error = False
    estimate = estimated_weeks(load_record(cfg.storage_path), start)
    with click.progressbar(length=estimate, label="Refreshing prices",
                           item_show_func=lambda s: s or "") as bar:
        while True:
            now = dt.datetime.now().replace(microsecond=0).isoformat()
            existing = load_record(cfg.storage_path)
            # Only days from tomorrow onwards (the first week may be partly past).
            week_days = travel_dates(week_date.isoformat(), cfg.travel_days)
            dates = [d for d in week_days if d >= start]
            label = f"week of {week_date.isoformat()}"

            if not dates:
                week_date += dt.timedelta(days=7)
                continue

            outcome = gather_week(client, cfg, dates, now, existing, direction)

            # Advance the bar by a week, but hold short of full until we stop,
            # so a finished run reads as 100% rather than overflowing the guess.
            step = 1 if weeks_done < estimate - 1 else 0
            bar.update(step, current_item=label)
            weeks_done += 1

            if not outcome.found:
                # An empty week normally means we have reached the booking
                # horizon. But if the emptiness came from a lookup failure, we
                # cannot trust it — stop (rather than hammer a poorly server) and
                # say so, so the user knows to re-run rather than assuming we are
                # genuinely done.
                stopped_on_error = outcome.failed
                bar.update(estimate - bar.pos, current_item="done")
                break

            # Randomised, polite pause between weeks — never a burst. Skipped
            # when the week was entirely served from today's cache (no requests
            # were made, so there is nothing to space out).
            if outcome.fetched:
                time.sleep(random.uniform(cfg.refresh_pause_min_seconds,
                                          cfg.refresh_pause_max_seconds))
            week_date += dt.timedelta(days=7)

    if stopped_on_error:
        click.echo(f"\nStopped after {weeks_done} week(s) because a lookup failed "
                   f"(server or network error), not because we reached the booking horizon. "
                   f"Some weeks may be incomplete — re-run later to fill them in.")
    else:
        click.echo(f"\nDone. Walked {weeks_done} week(s) from {start.isoformat()}; "
                   f"stopped when no trains were returned.")
