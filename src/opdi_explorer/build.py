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
    "aircraft_types", "operators", "airborne_time_by_type",
    "type_counts", "go_arounds_by_airport", "lineup_to_roll",
    "taxi_out_by_airport", "surface_time_by_kind", "toc_altitude",
    "level_off_by_level", "holding_stats", "holdings_by_destination",
    "pms_leg_vs_direct", "fir_boundaries", "track_limits",
    "holdings_by_destination_hour", "level_share_in_descent",
    "runway_airports",
)

#: The answers asked once for the whole release, not per day.
RELEASE_WIDE = ("days_trend", "airport_names")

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


def _save_track(root: Path, when: dt.date, row, log: Callable) -> None:
    """Fetch and save the track of the flight in *row*, unless it is saved
    already or there is no track store."""
    fid = str(row["flight_id"])
    if not config.TRACKS or cache._track_path(root, when, fid).exists():
        return
    try:
        cache.save_track(root, when, fid, tracks.thin(tracks.fetch(
            row["icao24"], row["first_seen"], row["last_seen"])))
    except tracks.TrackUnavailable as reason:
        log(f"  no track for {fid}: {reason}")


def _example_ids(root: Path, when: dt.date) -> set:
    """The day's example flight, as a set: empty when it has none saved."""
    try:
        frame = cache.load(root, "example_flight", (when,), {}).frame
    except cache.Missing:
        return set()
    return {str(f) for f in frame["flight_id"]}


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
        _save_track(root, when, example.iloc[0], log)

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
            _save_track(root, when, row, log)
    _prune(root, when)
    return saved


def _shown_ids(root: Path, when: dt.date) -> set:
    """The flights the app can open on *when*: the showcase and the example."""
    ids = _example_ids(root, when)
    for category in data.SHOWCASE:
        try:
            frame = cache.load(root, "showcase", (when, category), {}).frame
        except cache.Missing:
            continue
        ids |= {str(f) for f in frame["flight_id"]}
    return ids


def _prune(root: Path, when: dt.date) -> None:
    """Remove the events and tracks of flights the app no longer opens."""
    keep = _shown_ids(root, when)
    for (fid,) in cache.saved(root, when, "flight_events"):
        if fid not in keep:
            cache.forget(root, "flight_events", (when, fid), {})
    wanted = {cache._track_path(root, when, fid) for fid in keep}
    for path in (Path(root) / f"{when:%Y-%m-%d}" / "tracks").glob("*.parquet"):
        if path not in wanted:
            path.unlink()


#: Answers `refresh` can ask again. Not those other answers are asked from
#: (the event types of the day, the airports a picker offers): refreshing
#: one of them would leave the answers built on the old one.
REFRESHABLE = ((set(PER_DAY) - {"type_counts", "runway_airports"})
               | {"where", "by_hour", "sample_row"} | set(RELEASE_WIDE))


def refresh(out: Path, names, log: Callable = print) -> dict:
    """Ask the *names* answers again, for every day of the cache at *out*,
    leaving the rest as they are; returns the new manifest.

    For when a query changed and the whole cache need not be rebuilt. Done
    on a copy (`<out>.tmp`) that is swapped in at the end, like `run`. A new
    example flight comes with its events and track, and the old one's go.
    """
    names = list(names)
    unknown = sorted(set(names) - REFRESHABLE)
    if unknown:
        raise ValueError(f"cannot refresh {unknown}; can refresh "
                         f"{sorted(REFRESHABLE)}")
    out = Path(out)
    manifest = cache.manifest(out)
    if not manifest:
        raise RuntimeError(f"No cache at {out} to refresh.")
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(out, tmp)
    try:
        for name in [n for n in names if n in RELEASE_WIDE]:
            cache.save(tmp, name, (), {}, _retry(getattr(data, name), log))
            log(f"{name} asked again")
        names = [n for n in names if n not in RELEASE_WIDE]
        days = [dt.date.fromisoformat(d) for d in manifest["days"]]
        for when in days if names else []:
            started = time.time()

            def ask(name, *args):
                result = _retry(
                    lambda: getattr(data, name)(when, *args), log)
                cache.save(tmp, name, (when,) + args, {}, result)
                return result

            types = [str(t) for t in cache.load(
                tmp, "type_counts", (when,), {}).frame["type"]]
            for name in names:
                if name in PER_DAY:
                    ask(name)
                else:
                    for t in types:
                        ask(name, t)
            if "example_flight" in names:
                example = cache.load(tmp, "example_flight", (when,), {}).frame
                if not example.empty:
                    ask("flight_events", str(example.iloc[0]["flight_id"]))
                    _save_track(tmp, when, example.iloc[0], log)
                _prune(tmp, when)
            log(f"{when}: {', '.join(names)} asked again, "
                f"{time.time() - started:.0f} s")
        manifest["answers"] = sum(
            len(json.loads(f.read_text())) for f in tmp.glob("*/sql.json"))
        manifest["tracks"] = sum(1 for _ in tmp.rglob("tracks/*.parquet"))
        manifest["refreshed_at"] = dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds")
        cache.write_manifest(tmp, manifest)
    except BaseException:
        log(f"The refresh stopped; {out} is as it was.")
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    shutil.rmtree(out)
    tmp.rename(out)
    log(f"Total: {manifest['answers']} answers, {manifest['tracks']} tracks, "
        f"{_size(out) / 1e6:.1f} MB in {out}")
    return manifest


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
        for name in RELEASE_WIDE:
            cache.save(tmp, name, (), {}, _retry(getattr(data, name), log))
        answers = len(RELEASE_WIDE)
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
