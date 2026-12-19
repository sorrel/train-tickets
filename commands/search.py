"""Search command — the trains in the window per travel day, in time order.

The gathering itself (lookup, persistence, horizon) lives in core/gather.py,
shared with refresh-price-data; this module renders it.
"""

import datetime as dt

import click

from core.config import load_config, CONFIG_FILE
from core.client import TrainClient
from core.dates import travel_dates, WEEKDAY_FULL
from core.directions import morning_direction, evening_direction
from core.fares import TrainOption, shows_railcard, RAILCARD_LABEL
from core.gather import gather_week
from core.storage import load_record


def format_day(heading: str, options: list[TrainOption], evening: bool = False) -> str:
    """Render one day's trains as a text block (pure — easy to test).

    For the evening direction, a fare dearer than the £14.10 Network Railcard
    single is shown as the railcard instead (you'd buy that on the day). The
    arrival is omitted when blank — a same-day cached reprint has no stored time.
    """
    lines = [click.style(heading, fg="cyan", bold=True)]
    if options is None:
        lines.append(click.style(
            "  (lookup failed — server or network error; this day was left unchanged, "
            "try again later)",
            fg="yellow"))
        return "\n".join(lines)
    if not options:
        lines.append("  (no trains found in the window)")
        return "\n".join(lines)
    for o in options:
        when = f"{o.depart} → {o.arrive}" if o.arrive else o.depart
        if shows_railcard(o.price_pence, evening):
            lines.append(f"  {when}   {RAILCARD_LABEL}")
        else:
            kind = "Advance" if o.is_advance else "Anytime"
            price = f"£{o.price_pence / 100:.2f}"
            lines.append(f"  {when}   {price:>8}   {kind}")
    return "\n".join(lines)


@click.command("search")
@click.argument("week_date")
@click.option("--days", help="Comma-separated day names, e.g. Tue,Wed,Thu")
@click.option("--evening", "evening", is_flag=True,
              help="Look up the evening return (London → home) instead of the morning.")
def search_command(week_date: str, days: str | None, evening: bool):
    """Show the cheapest trains for the week containing WEEK_DATE and save results.

    By default this is the morning trains to London; pass --evening for the
    evening return (London Terminals → home, timed at London Bridge).
    """
    cfg = load_config(CONFIG_FILE)
    direction = evening_direction(cfg) if evening else morning_direction(cfg)
    day_names = [d.strip() for d in days.split(",")] if days else cfg.travel_days
    client = TrainClient(pause_seconds=cfg.request_pause_seconds)
    now = dt.datetime.now().replace(microsecond=0).isoformat()
    existing = load_record(cfg.storage_path)

    click.echo(f"{direction.origin_name} → {direction.destination_name}, "
               f"{direction.window_start}–{direction.window_end}\n")
    try:
        dates = travel_dates(week_date, day_names)
    except ValueError as e:
        raise click.BadParameter(str(e))

    def show(date, options):
        heading = f"{WEEKDAY_FULL[date.weekday()]} {date.isoformat()}"
        click.echo(format_day(heading, options, direction.is_evening))
        click.echo()

    gather_week(client, cfg, dates, now, existing, direction, on_day=show)
