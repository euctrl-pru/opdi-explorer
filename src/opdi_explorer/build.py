"""Save every answer the app shows, so the app never reads the release.

Run by `scripts/build_cache.py`, on a machine that has the release's key.
For each published day it asks `data` exactly what the steps ask, with the
arguments the steps pass. Some arguments come from earlier answers -- the
airports a picker offers, the event types of the day -- so the calls run in
order, each fed by the ones before.
"""

import datetime as dt
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, List

from opdi_explorer import cache, config, data, release, tracks

#: Showcase flights kept per day, over all categories together.
MAX_SHOWCASE_FLIGHTS = 25

#: Flights fetched per category before they are spread across categories.
SHOWCASE_PER_CATEGORY = 3

#: The answers every day has, asked with the day alone.
PER_DAY = (
    "day_numbers", "example_flight", "sample_flight_list",
    "airports_by_departures", "busiest_routes", "flights_by_hour",
    "aircraft_types", "operators", "airport_sources", "airborne_time_by_type",
    "type_counts", "go_arounds_by_airport", "lineup_to_roll",
    "taxi_out_by_airport", "surface_time_by_kind", "toc_altitude",
    "level_off_by_level", "holding_stats", "holdings_by_destination",
    "pms_leg_vs_direct", "fir_boundaries", "track_limits",
    "holdings_by_destination_hour", "level_share_in_descent",
    "runway_airports",
)

#: The ring whose arrival bearings the Distance rings chart draws.
RING = "xing-40nm"

#: The answers asked once per event type of the day.
PER_TYPE = ("sample_row", "where", "by_hour", "top_airports_for")


def _spread(found: Dict[str, List[dict]], limit: int) -> Dict[str, List[dict]]:
    """Up to *limit* flights, the best of each category first, then the
    second best of each, and so on.

    A flight that belongs to several categories stays in each -- a long haul
    that also crossed many airspaces is an example of both -- but counts
    once towards *limit*.
    """
    kept = {c: [] for c in found}
    seen = set()
    rank = 0
    while any(rank < len(r) for r in found.values()):
        for category, rows in found.items():
            if rank >= len(rows):
                continue
            row = rows[rank]
            if row["flight_id"] in seen:
                kept[category].append(row)
            elif len(seen) < limit:
                seen.add(row["flight_id"])
                kept[category].append(row)
        rank += 1
    return kept


def day(root: Path, when: dt.date, log: Callable) -> int:
    """Save one day's answers under *root*; returns how many."""
    saved = 0

    def ask(name, *args, **kwargs):
        nonlocal saved
        result = getattr(data, name)(when, *args, **kwargs)
        cache.save(root, name, (when,) + args, kwargs, result)
        saved += 1
        return result

    answers = {name: ask(name) for name in PER_DAY}

    types = [str(t) for t in answers["type_counts"].frame["type"]]
    ask("sample_events")
    ask("sample_events", measured=True)
    for t in types:
        ask("sample_events", type_=t)
        for name in PER_TYPE:
            ask(name, t)

    # The Distance rings chart always shows the 40 NM ring, whichever ring
    # was chosen, so its airports are asked for even on a day without it.
    rings = (ask("top_airports_for", RING) if RING not in types
             else cache.load(root, "top_airports_for", (when, RING), {}))
    for airport in rings.frame["airport"]:
        ask("arrival_bearings", str(airport))

    for airport in answers["runway_airports"].frame["airport"]:
        ask("runway_use", str(airport))

    example = answers["example_flight"].frame
    if not example.empty:
        ask("flight_events", str(example.iloc[0]["flight_id"]))

    results = {c: data.showcase(when, c, n=SHOWCASE_PER_CATEGORY)
               for c in data.SHOWCASE}
    kept = _spread({c: r.frame.to_dict("records") for c, r in results.items()},
                   MAX_SHOWCASE_FLIGHTS)
    for category, rows in kept.items():
        frame = results[category].frame
        ids = [r["flight_id"] for r in rows]
        frame = frame[frame["flight_id"].isin(ids)].reset_index(drop=True)
        cache.save(root, "showcase", (when, category), {},
                   data.Result(frame, results[category].sql))
        saved += 1
        for row in rows:
            fid = str(row["flight_id"])
            ask("flight_events", fid)
            if config.TRACKS:
                try:
                    cache.save_track(root, when, fid, tracks.thin(tracks.fetch(
                        row["icao24"], row["first_seen"], row["last_seen"])))
                except tracks.TrackUnavailable as reason:
                    log(f"  no track for {fid}: {reason}")
    return saved


def _size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def run(out: Path, log: Callable = print) -> dict:
    """Rebuild the cache at *out* from the release; returns the manifest.

    Built beside *out* and swapped in at the end, so a failed build leaves
    the old cache as it was, and a rebuild leaves no day the release no
    longer lists.
    """
    out = Path(out)
    days = release.days()
    if not days:
        raise RuntimeError(release.catalogue_error()
                           or "The release lists no published days.")
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        cache.save(tmp, "days_trend", (), {}, data.days_trend())
        answers = 1
        for when in days:
            started = time.time()
            n = day(tmp, when, log)
            answers += n
            log(f"{when}: {n} answers, "
                f"{_size(tmp / f'{when:%Y-%m-%d}') / 1e6:.1f} MB, "
                f"{time.time() - started:.0f} s")
        catalogue = release.catalogue()
        manifest = {
            "built_at": dt.datetime.now(dt.timezone.utc).isoformat(
                timespec="seconds"),
            "release_version": (str(catalogue["release"].iloc[0])
                                if "release" in catalogue else None),
            "days": [f"{d:%Y-%m-%d}" for d in days],
            "from_day": (f"{config.FROM_DAY:%Y-%m-%d}"
                         if config.FROM_DAY else None),
            "answers": answers,
            "tracks": sum(1 for _ in tmp.rglob("tracks/*.parquet")),
            "has_airports": bool(data.has_airports()),
        }
        cache.write_manifest(tmp, manifest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    log(f"Total: {answers} answers, {manifest['tracks']} tracks, "
        f"{_size(out) / 1e6:.1f} MB in {out}")
    return manifest
