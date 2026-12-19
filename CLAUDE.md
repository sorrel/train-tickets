# CLAUDE.md

## Project Overview

A Python CLI tool for looking up UK train advance ticket prices on a commuter route the user configures (morning peak).

**Main purpose:** Query a train pricing API and present journey options and fares clearly in the terminal. Given any date, find that week's cheapest advance fares on the configured travel days.

Two directions are supported. The **morning** (home → London) is the default. The **evening** return (London → home) is opt-in via `--evening` on `search` and `refresh-price-data`. `view` always shows both directions when data exists for a day. A `Direction` (`core/directions.py`) bundles each direction's route, time window, and record keys; the evening route is simply the morning's stations swapped.

## Running Commands

```bash
uv run python tickets.py <command>

# Examples
uv run python tickets.py status
uv run python tickets.py search 2026-08-15            # one week (morning), saved as it goes
uv run python tickets.py search 2026-08-15 --evening  # the evening return for that week
uv run python tickets.py view                          # browse saved fares by week (both directions)
uv run python tickets.py refresh-price-data            # slow bulk walk, all future weeks (morning)
uv run python tickets.py refresh-price-data --evening  # the same bulk walk for the evening return
```

## Architecture

```
tickets.py                  CLI entry point — registers all commands
core/
  config.py                 Load config.local.json → JourneyConfig dataclass
  dates.py                  Week calculation (Mon–Sun for a given date)
  directions.py             Direction (morning/evening): route, window, record keys
  fares.py                  Parse raw API responses into fare summaries
  client.py                 TrainClient — all HTTP requests, token caching
  lookup.py                 lookup_day — one day's trains for one direction (network)
  gather.py                 gather_week — look up, persist, horizon (shared by search/refresh)
  output.py                 warn() — warnings on a clean line, even mid progress bar
  storage.py                Read/write local JSON price record
commands/
  setup.py                  ColouredGroup and status command
  search.py                 search command (renders gather_week's results)
  view.py                   view command (browse saved fares, cheap markers, horizon note)
  refresh.py                refresh-price-data command (slow bulk walk over future weeks)
config.example.json         Committed generic template (copy to config.local.json)
config.local.json           Personal route config — gitignored, never committed
tests/                      all HTTP mocked, no live API calls
```

`search` and `refresh-price-data` share `gather_week` (in core/gather.py) for the
actual lookup/persist/horizon work — refresh is just a careful loop around it,
not a second copy of the gathering logic.

## API

- **Journey plan:** `POST https://api.southeasternrailway.co.uk/jp/journey-plan` — returns a list of journeys. Envelope: `{result, links}`. Cheapest fare per journey: `result.outward[i].fares.cheapest.totalPrice` (pence).
- **Journey detail:** `GET {API_BASE}{journey_ref}` — returns times for one journey. Envelope: `{result, links}`. Times: `result.origin.time.scheduledTime` and `result.destination.time.scheduledTime` (ISO format).
- **Auth:** single header `x-access-token`. The value is a public token scraped from the booking-page HTML (`"apiAccessToken":"..."` regex). Cached in memory; dropped and re-scraped on 401/403. The token-page URL uses a date ~30 days ahead so it never goes stale.
- **Advance vs Anytime:** prices are in pence. A journey with more than one single fare has an Advance fare below the £24.90 Anytime ceiling; a journey with a single lone fare is Anytime-only. Detection: `is_advance = len(fares["singles"]) > 1`. (Mornings are peak so off-peak fares never apply.)
- **Evening direction & London Bridge:** querying `London Terminals → home` makes the planner resolve the boarding point to **London Bridge** — the journey detail's *origin* is already London Bridge, so its `scheduledTime` is the London Bridge departure. This is exactly the time we want (all the trains call there), so the evening reuses the same `plan_day → journey_detail → parse_times` pipeline with **no calling-points fetch** and the same per-day request budget as the morning. The evening time window (`evening_window_start`/`evening_window_end`, default 17:45–19:15) therefore applies at London Bridge.

## Politeness

**Critical — read before adding any API calls.**

This is a free public endpoint for ordinary customers; we are not owed extra service. **Never burst.**

- The client sleeps between every API call (`request_pause_seconds` from config).
- The token is cached in memory and reused across calls.
- **Transient 5xx and transport faults get exactly one retry** (`_RETRY_STATUSES` and `_RETRY_EXCEPTIONS` in `client.py`), spaced by the same per-call pause — SouthEastern's backend sometimes returns a 500 "InternalError", or a reply that takes over the 30 s read timeout, and the next try then succeeds. One retry only; never loop on a failing server. A genuine failure (5xx after the retry, or a transport fault) raises `TrainApiError`, which `lookup_day` turns into a "left this day unchanged" result so a server hiccup never wipes saved data or masquerades as an empty window. A day where any train's detail fetch fails is treated the same way: saving it without that train would overwrite the saved record and could log a false price change.
- Budget: a full week lookup is roughly 27 spaced requests (3 days × (1 plan + ~8 detail fetches)). The plan carries no departure times, so we must fetch the detail of every journey it returns to sort by departure. Every journey in the window is then kept — the detail calls have already been paid for, so trimming would save nothing and would hide later trains in the window that may be cheaper than the early ones. `view` decides how many to display (`_TRAINS_PER_DAY`). A window returns only a handful of journeys, so this stays modest — but it is one detail call per journey, not per displayed train.
- `refresh-price-data` walks every future week until one has no trains. Trains are listed about five months ahead (~23 weeks), though Advance fares run out much sooner, so a full run is several hundred requests. The progress bar estimates its length from the saved booking horizon. This is acceptable *only because* it is deliberately slow: the per-call pause still applies, **and** a randomised pause (`refresh_pause_min_seconds`–`refresh_pause_max_seconds`) sits between each week. It is the opposite of a burst. Keep it that way — do not parallelise it or shorten the pauses to "speed it up".
- Never run load-style request floods, even during development or testing.
- Tests mock all HTTP and never hit the live API.
- Run them with `uv run python -m pytest`. `pytest` lives in
  `[dependency-groups]`, which `uv sync` installs by default — don't move it
  back to an optional extra, or that command breaks with a misleading
  "No module named pytest".
- While developing, run the quick core, `uv run pytest -m "not slow"`. A test
  taking a second or more carries `@pytest.mark.slow`; run the full suite before
  a pull request (CI and `uvup-all.sh` always do).

## Style Rules

- **Always British English** in code, comments, output, and documentation
- **Small files** — keep modules focused; split when a file grows beyond ~150 lines
- **Reuse helpers** — add shared logic to `core/` rather than duplicating across commands
- **No third-party scraping libraries** — use `requests` directly

## Git Workflow

Always work on a feature branch — `main` is protected and requires a PR to merge.

```bash
git checkout -b feature/description
# ... make changes, commit ...
gh pr create
```

Squash merge only. Branch is deleted automatically after merge.

## Dependencies

- `click>=8.0.0` — CLI framework
- `requests>=2.28.0` — HTTP client
