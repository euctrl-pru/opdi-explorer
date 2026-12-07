"""One flight's track, from OpenSky's raw state vectors.

The published files hold a flight's events, not the path between them. The
path is in OpenSky's state-vector store: one folder per hour
(`hour=<unix hour>/`), every aircraft in the world in it, one row a second.
Reading one aircraft out of one hour is quick, so a flight's track is fetched
when the flight is opened -- the hours from first seen to last seen, that
aircraft only.

These are the **raw** samples: not thinned to five seconds, not cleaned, not
split into tracks. They are what the pipeline started from, drawn so the
events can be seen against the flight that produced them.
"""

import calendar
import datetime as dt
import math
from typing import Callable, List, Optional

import numpy as np
import pandas as pd

from opdi_explorer import config, read
from opdi_explorer.units import M_TO_FT, MS_TO_FT_MIN, MS_TO_KT

#: A flight longer than this gets no track. Each hour is a separate read of
#: an ~850 MB file, about two seconds; past twenty the wait stops being worth
#: the picture, and a "flight" that long is usually a track that never closed.
MAX_HOURS = 20

#: How many points a drawn track keeps. A long-haul at one sample a second is
#: tens of thousands of points, which a browser map draws slowly and no eye
#: can tell from four thousand.
MAX_POINTS = 4000

COLUMNS = ["event_time", "lat", "lon", "altitude_ft", "speed_kt",
           "roc_ft_min", "on_ground"]


class TrackUnavailable(Exception):
    """The track could not be read. `str()` is a line for the user."""


def _unix(when) -> float:
    """Seconds since the epoch for a UTC time given without a zone."""
    ts = pd.Timestamp(when)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return calendar.timegm(ts.timetuple()) + ts.microsecond / 1e6


def hours(first_seen, last_seen) -> List[int]:
    """The unix hours a window touches, both ends included."""
    start = int(_unix(first_seen)) // 3600 * 3600
    end = int(_unix(last_seen)) // 3600 * 3600
    return list(range(start, end + 1, 3600))


def _hour_source(hour: int) -> str:
    return f"{config.TRACKS.rstrip('/')}/hour={hour}/*.parquet"


def fetch(icao24: str, first_seen, last_seen,
          progress: Optional[Callable[[int, int], None]] = None
          ) -> pd.DataFrame:
    """The samples of *icao24* between the two times, in aviation units.

    All the hours are read in one query first: DuckDB then works on several
    hour files at once, which is what makes a long flight bearable. That
    query fails as a whole if a single hour's folder is missing, so on
    failure the hours are read one by one and the missing ones skipped --
    slower, and `progress(done, total)` says how far it has got.
    """
    if not config.TRACKS:
        raise TrackUnavailable(
            "The track store is not configured (OPDI_TRACKS is empty), so "
            "there is no track to draw.")
    lo, hi = math.floor(_unix(first_seen)), math.ceil(_unix(last_seen))
    if hi - lo > MAX_HOURS * 3600:
        raise TrackUnavailable(
            f"This flight lasts {(hi - lo) / 3600:.0f} hours. Tracks are read "
            f"for flights of up to {MAX_HOURS} hours.")
    address = str(icao24).strip().lower().replace("'", "")
    wanted = hours(first_seen, last_seen)

    def read_hours(some: List[int]) -> pd.DataFrame:
        sources = ", ".join(f"'{_hour_source(h)}'" for h in some)
        return read.query(f"""
            SELECT time, lat, lon, baroAltitude, velocity, vertRate, onGround
            FROM read_parquet([{sources}])
            WHERE icao24 = '{address}'
              AND time BETWEEN {lo} AND {hi}
            """)

    frames, unreadable = [], 0
    try:
        frames.append(read_hours(wanted))
        if progress is not None:
            progress(len(wanted), len(wanted))
    except Exception:  # noqa: BLE001
        for i, hour in enumerate(wanted, start=1):
            try:
                frames.append(read_hours([hour]))
            except Exception:  # noqa: BLE001
                # No folder for that hour, or it could not be read: a gap in
                # the store, not a reason to draw nothing.
                unreadable += 1
            if progress is not None:
                progress(i, len(wanted))
    if unreadable == len(wanted):
        raise TrackUnavailable(
            "There are no state vectors to read for the hours of this flight "
            "(the store has no folder for them, or it could not be reached).")
    raw = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not raw.empty:
        # Rows without a position are dropped here, not in the query. Adding
        # `lat IS NOT NULL AND lon IS NOT NULL` to the WHERE made one hour
        # take 7 s or more instead of under one: the aircraft filter is what
        # lets DuckDB skip most of an 850 MB file, and the extra conditions
        # got in its way.
        raw = raw.dropna(subset=["lat", "lon"])
    if raw.empty:
        raise TrackUnavailable(
            "There are no state vectors for this aircraft in the hours of "
            "this flight.")
    raw = raw.sort_values("time").drop_duplicates("time")
    return pd.DataFrame({
        "event_time": pd.to_datetime(raw["time"], unit="s"),
        "lat": raw["lat"].astype(float),
        "lon": raw["lon"].astype(float),
        "altitude_ft": raw["baroAltitude"].astype(float) * M_TO_FT,
        "speed_kt": raw["velocity"].astype(float) * MS_TO_KT,
        "roc_ft_min": raw["vertRate"].astype(float) * MS_TO_FT_MIN,
        "on_ground": raw["onGround"].astype("boolean"),
    }, columns=COLUMNS).reset_index(drop=True)


def thin(frame: pd.DataFrame, max_points: int = MAX_POINTS) -> pd.DataFrame:
    """Every k-th row, always keeping the first and the last."""
    if len(frame) <= max_points:
        return frame
    step = math.ceil(len(frame) / max_points)
    kept = frame.iloc[::step]
    if kept.index[-1] != frame.index[-1]:
        kept = pd.concat([kept, frame.iloc[[-1]]])
    return kept


#: Reports compared with each other to find a glitch: the report and three
#: either side. Up to three glitched reports in a row stand out from them.
GLITCH_WINDOW = 7

#: How far a report may be from the median position of its window, in NM,
#: before it is taken for a glitch. Along a straight path or a turn the
#: median moves with the aircraft, so a real report is well within it.
MAX_OFF_TRACK_NM = 2.0

#: How far a report's altitude may be from the median altitude of its
#: window, in feet. A climb or descent moves the median along with it.
MAX_OFF_ALTITUDE_FT = 1000.0


def clean(frame: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
    """The track without its glitches, for drawing.

    OpenSky's raw reports have the odd sudden jump: a position tens of miles
    off for a report or two, an altitude thousands of feet off. And while no
    new position arrives, the last one is repeated; only the first is kept.
    Each report
    is compared with the median of the reports around it. One too far from
    that median position is dropped; one too far from that median altitude
    keeps its position and loses its altitude. A rough filter: it removes
    spikes, not the slower drift of a poor receiver.
    """
    if frame is None or len(frame) < 3:
        return frame
    out = frame.sort_values("event_time")
    # A position repeated report after report is the last one received,
    # held until a new one came: drawn once, the line runs straight on to
    # the next real report instead of stepping.
    held = ((out["lat"] == out["lat"].shift())
            & (out["lon"] == out["lon"].shift()))
    out = out[~held]

    def median(column):
        return out[column].rolling(GLITCH_WINDOW, center=True,
                                   min_periods=1).median()

    # Longitudes run on across the date line (179.9, 180.1, ...), or the
    # median of reports either side of it would land half a world away.
    out = out.assign(_lon=np.degrees(np.unwrap(np.radians(
        out["lon"].astype(float).to_numpy()))))
    lat, lon = median("lat"), median("_lon")
    dlat = (out["lat"] - lat) * 60
    dlon = (out["_lon"] - lon) * 60 * np.cos(np.radians(out["lat"]))
    off_track = np.hypot(dlat, dlon) > MAX_OFF_TRACK_NM
    out = out[~off_track.fillna(False)].drop(columns="_lon")

    alt = median("altitude_ft")
    off_alt = (out["altitude_ft"] - alt).abs() > MAX_OFF_ALTITUDE_FT
    if off_alt.any():
        out = out.copy()
        out.loc[off_alt, "altitude_ft"] = np.nan
    return out


#: A stretch longer than this without a report is a gap in the track: over
#: the ocean, out of reach of any receiver, it can last hours.
GAP_S = 120


def hold_altitude(frame: Optional[pd.DataFrame],
                  events: Optional[pd.DataFrame] = None
                  ) -> Optional[pd.DataFrame]:
    """The track with its altitude held across gaps, for drawing.

    Drawn as is, a gap in the track is one straight line from the last report
    to the next: a slow climb or descent over hours that never happened. The
    aircraft is taken to stay at the last altitude given until a new one is
    given: by the next report, or by an event in the gap that has an altitude
    (a level-off, a FIR crossing). Points are added on the straight line
    between the reports, so the path drawn is unchanged; they are marked
    `held`, so that thinning can keep them.
    """
    if frame is None or len(frame) < 2:
        return frame
    out = frame.sort_values("event_time").reset_index(drop=True)
    times = pd.to_datetime(out["event_time"])
    alt = out["altitude_ft"].astype(float)
    step = pd.Timedelta(seconds=1)
    added = []
    for i in np.flatnonzero(times.diff().dt.total_seconds().to_numpy() > GAP_S):
        start, end = times.iloc[i - 1], times.iloc[i]
        level = alt.iloc[:i].dropna()
        if level.empty:
            continue
        level = float(level.iloc[-1])
        changes = []
        if events is not None and len(events):
            e = events.dropna(subset=["altitude_ft"])
            e = e[(pd.to_datetime(e["event_time"]) > start + step)
                  & (pd.to_datetime(e["event_time"]) < end - step)]
            for when, value in sorted(zip(pd.to_datetime(e["event_time"]),
                                          e["altitude_ft"].astype(float))):
                changes.append((when - step, level))
                changes.append((when, value))
                level = value
        changes.append((end - step, level))
        added += changes
    if not added:
        return out.assign(held=out["held"].fillna(False).astype(bool)
                          if "held" in out else False)
    extra = pd.DataFrame({"event_time": [w for w, _ in added],
                          "altitude_ft": [a for _, a in added], "held": True})
    base = (times - times.iloc[0]).dt.total_seconds().to_numpy()
    at = (extra["event_time"] - times.iloc[0]).dt.total_seconds().to_numpy()
    for column in out.columns:
        if column in ("event_time", "altitude_ft", "held"):
            continue
        if column == "lon":
            extra[column] = np.interp(at, base, np.unwrap(
                np.radians(out[column].astype(float))))
            extra[column] = (np.degrees(extra[column]) + 180) % 360 - 180
        elif pd.api.types.is_numeric_dtype(out[column]) \
                and not pd.api.types.is_bool_dtype(out[column]):
            extra[column] = np.interp(at, base, out[column].astype(float))
        else:
            extra[column] = out[column].iloc[
                np.searchsorted(base, at, side="right") - 1].to_numpy()
    out = out.assign(held=out["held"].fillna(False).astype(bool)
                     if "held" in out else False)
    return (pd.concat([out, extra], ignore_index=True)
            .sort_values("event_time", kind="stable").reset_index(drop=True))


#: Longest stretch without a report while taxiing, in seconds, for a track
#: to show the taxi well.
DEMO_GROUND_GAP_S = 90

#: How far before off block the track must start, and after in block end.
DEMO_EDGE_S = 60

#: Longest stretch without a report in the air, for a track that crosses no
#: ocean.
DEMO_AIR_GAP_S = 120

#: Fastest believable climb or descent over half a minute, in ft/min: past
#: it, what is left after cleaning is a glitch.
DEMO_MAX_RATE_FT_MIN = 7000


def _span(t: pd.Series, start, end) -> pd.Series:
    return t[(t >= start) & (t <= end)]


def longest_air_gap_s(frame: Optional[pd.DataFrame], flight) -> float:
    """The longest stretch without a report between take-off and landing."""
    if frame is None or frame.empty:
        return float("inf")
    t = pd.to_datetime(frame["event_time"]).sort_values()
    air = pd.concat([pd.Series([pd.Timestamp(flight["atot"])]),
                     _span(t, flight["atot"], flight["aldt"]),
                     pd.Series([pd.Timestamp(flight["aldt"])])])
    return float(air.diff().dt.total_seconds().max())


def longest_ground_gap_s(frame: Optional[pd.DataFrame], flight) -> float:
    """The longest stretch without a report while taxiing out or in,
    counting from off block to the first report and from the last to in
    block."""
    if frame is None or frame.empty:
        return float("inf")
    t = pd.to_datetime(frame["event_time"]).sort_values()
    worst = 0.0
    for start, end in ((flight["aobt"], flight["atot"]),
                       (flight["aldt"], flight["aibt"])):
        start, end = pd.Timestamp(start), pd.Timestamp(end)
        seen = pd.concat([pd.Series([start]), _span(t, start, end),
                          pd.Series([end])])
        worst = max(worst, float(seen.diff().dt.total_seconds().max()))
    return worst


def demo_problems(frame: Optional[pd.DataFrame], flight,
                  max_air_gap_s: Optional[float] = DEMO_AIR_GAP_S,
                  max_ground_gap_s: float = DEMO_GROUND_GAP_S) -> List[str]:
    """What keeps *frame*, the track of *flight*, from making a good demo:
    an empty list when nothing does.

    A good demo track covers the taxi out from before off block and the taxi
    in up to in block with no gap over *max_ground_gap_s*, has no gap in the
    air longer than
    *max_air_gap_s* (`None`: any, for a flight across an ocean), and no
    altitude glitch left after `clean`.
    """
    if frame is None or frame.empty:
        return ["no track"]
    track = clean(frame)
    t = pd.to_datetime(track["event_time"]).sort_values().reset_index(drop=True)
    edge = pd.Timedelta(seconds=DEMO_EDGE_S)
    problems = []
    for name, start, end in (("taxi-out", flight["aobt"], flight["atot"]),
                             ("taxi-in", flight["aldt"], flight["aibt"])):
        start, end = pd.Timestamp(start), pd.Timestamp(end)
        seen = _span(t, start - edge, end + edge)
        if seen.empty:
            problems.append(f"{name}: no reports")
            continue
        if name == "taxi-out" and seen.iloc[0] > start + edge:
            problems.append(f"taxi-out: track starts "
                            f"{(seen.iloc[0] - start).total_seconds() / 60:.0f}"
                            " min after off block")
        if name == "taxi-in" and seen.iloc[-1] < end - edge:
            problems.append(f"taxi-in: track ends "
                            f"{(end - seen.iloc[-1]).total_seconds() / 60:.0f}"
                            " min before in block")
        gap = seen.diff().dt.total_seconds().max()
        if gap > max_ground_gap_s:
            problems.append(f"{name}: a gap of {gap:.0f} s")
    gap = longest_air_gap_s(track, flight)
    if max_air_gap_s is not None and gap > max_air_gap_s:
        problems.append(f"a gap of {gap / 60:.0f} min in the air")
    air = track[(track["event_time"] > flight["atot"])
                & (track["event_time"] < flight["aldt"])].dropna(
                    subset=["altitude_ft"])
    if len(air) > 2:
        s = (pd.to_datetime(air["event_time"]) - pd.Timestamp(flight["atot"])
             ).dt.total_seconds().to_numpy()
        a = air["altitude_ft"].astype(float).to_numpy()
        later = np.interp(s + 30, s, a)
        fits = s + 30 <= s[-1]
        rate = np.abs(later - a)[fits] * 2 if fits.any() else np.array([0.0])
        if rate.max() > DEMO_MAX_RATE_FT_MIN:
            problems.append(f"altitude changes by {rate.max():,.0f} ft/min")
    return problems
