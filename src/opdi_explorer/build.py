"""Save every answer the app shows, so the app never reads the release.

Run by `scripts/build_cache.py`, on a machine that has the release's key.
For each published day it asks `data` exactly what the steps ask, with the
arguments the steps pass. Some arguments come from earlier answers -- the
airports a picker offers, the event types of the day -- so the calls run in
order, each fed by the ones before.
"""

import datetime as dt
import json
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, List

import duckdb

from opdi_explorer import cache, config, data, release, tracks

#: Seconds to wait before each new try of a read that failed on the network.
#: A build of every day with tracks takes hours; one dropped connection or
#: failed name lookup must not end it.
RETRY_WAITS = (10, 30, 90)
_sleep = time.sleep

#: Written in a day's folder once the day is complete; `--resume` skips it.
_DONE = ".done"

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


def _retry(read: Callable, log: Callable):
    """`read()`, tried again after each wait in `RETRY_WAITS` when it fails
    on the network."""
    for wait in RETRY_WAITS + (None,):
        try:
            return read()
        except duckdb.IOException as error:
            if wait is None:
                raise
            log(f"  read failed ({str(error).splitlines()[0][:120]}); "
                f"trying again in {wait} s")
            _sleep(wait)


def day(root: Path, when: dt.date, log: Callable) -> int:
    """Save one day's answers under *root*; returns how many."""
    saved = 0

    def ask(name, *args, **kwargs):
        nonlocal saved
        result = _retry(lambda: getattr(data, name)(when, *args, **kwargs),
                        log)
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

    saved += pick_flights(root, when, log)
    return saved


def pick_flights(root: Path, when: dt.date, log: Callable) -> int:
    """Pick the day's showcase flights and save each one's events and track.

    Events and tracks already saved under *root* are kept, not read again,
    and the tracks of flights no longer picked are removed. Returns how many
    answers were saved.
    """
    saved = 0

    def ask(name, *args, **kwargs):
        result = _retry(lambda: getattr(data, name)(when, *args, **kwargs),
                        log)
        cache.save(root, name, (when,) + args, kwargs, result)
        return result

    results = {c: _retry(lambda c=c: data.showcase(
        when, c, n=SHOWCASE_PER_CATEGORY), log) for c in data.SHOWCASE}
    kept = _spread({c: r.frame.to_dict("records") for c, r in results.items()},
                   MAX_SHOWCASE_FLIGHTS)
    done = set()
    for category, rows in kept.items():
        frame = results[category].frame
        ids = [r["flight_id"] for r in rows]
        frame = frame[frame["flight_id"].isin(ids)].reset_index(drop=True)
        cache.save(root, "showcase", (when, category), {},
                   data.Result(frame, results[category].sql))
        saved += 1
        for row in rows:
            fid = str(row["flight_id"])
            if fid in done:          # also in an earlier category
                continue
            done.add(fid)
            try:
                cache.load(root, "flight_events", (when, fid), {})
            except cache.Missing:
                ask("flight_events", fid)
                saved += 1
            if config.TRACKS and not cache._track_path(root, when,
                                                       fid).exists():
                try:
                    cache.save_track(root, when, fid, tracks.thin(tracks.fetch(
                        row["icao24"], row["first_seen"], row["last_seen"])))
                except tracks.TrackUnavailable as reason:
                    log(f"  no track for {fid}: {reason}")
    wanted = {cache._track_path(root, when, fid) for fid in done}
    for path in (Path(root) / f"{when:%Y-%m-%d}" / "tracks").glob("*.parquet"):
        if path not in wanted:
            path.unlink()
    return saved


def _size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def run(out: Path, log: Callable = print, resume: bool = False,
        reselect: bool = False) -> dict:
    """Rebuild the cache at *out* from the release; returns the manifest.

    Built beside *out* (in `<out>.tmp`) and swapped in at the end, so a
    failed build leaves the old cache as it was, and a rebuild leaves no day
    the release no longer lists. A failed build keeps `<out>.tmp`: with
    *resume*, the days it finished are kept and the rest are built; with
    *reselect* as well, a kept day's showcase flights are picked again under
    the current rule, and only that part of the day is redone.
    """
    out = Path(out)
    catalogue = release.catalogue()
    days = list(catalogue["day"])
    if not days:
        raise RuntimeError(release.catalogue_error()
                           or "The release lists no published days.")
    tmp = out.with_name(out.name + ".tmp")
    if not resume:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        cache.save(tmp, "days_trend", (), {}, _retry(data.days_trend, log))
        answers = 1
        for when in days:
            folder = tmp / f"{when:%Y-%m-%d}"
            if (folder / _DONE).exists():
                if reselect:
                    pick_flights(tmp, when, log)
                n = len(json.loads((folder / "sql.json").read_text()))
                answers += n
                log(f"{when}: kept from the earlier build ({n} answers"
                    f"{', flights picked again' if reselect else ''})")
                continue
            shutil.rmtree(folder, ignore_errors=True)   # a half-built day
            started = time.time()
            n = day(tmp, when, log)
            (folder / _DONE).touch()
            answers += n
            log(f"{when}: {n} answers, {_size(folder) / 1e6:.1f} MB, "
                f"{time.time() - started:.0f} s")
        manifest = {
            "built_at": dt.datetime.now(dt.timezone.utc).isoformat(
                timespec="seconds"),
            "release_version": (str(catalogue["release"].iloc[0])
                                if "release" in catalogue else None),
            "days": [f"{d:%Y-%m-%d}" for d in days],
            "from_day": (f"{config.FROM_DAY:%Y-%m-%d}"
                         if config.FROM_DAY else None),
            "to_day": (f"{config.TO_DAY:%Y-%m-%d}"
                       if config.TO_DAY else None),
            "answers": answers,
            "tracks": sum(1 for _ in tmp.rglob("tracks/*.parquet")),
            "has_airports": bool(data.has_airports()),
        }
        cache.write_manifest(tmp, manifest)
    except BaseException:
        log(f"The build stopped. Finished days are kept in {tmp}; run again "
            "with --resume to build only the rest.")
        raise
    for marker in tmp.glob(f"*/{_DONE}"):
        marker.unlink()
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    log(f"Total: {answers} answers, {manifest['tracks']} tracks, "
        f"{_size(out) / 1e6:.1f} MB in {out}")
    return manifest
