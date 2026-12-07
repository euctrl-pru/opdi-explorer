"""Every question explorer asks of the published files.

Each function returns a `Result`: the frame, and the SQL that produced it. The
SQL is part of what explorer teaches -- a chart with the query under it shows a
newcomer how to get the same answer from the files themselves -- so the text
shown is the query that ran, with only the file locations shortened to the
paths a downloaded copy would have.

One day at a time. The published files are a few hundred megabytes a day and
every question here reads only the columns it needs, so nothing is loaded
whole and nothing is cached on disk.
"""

import datetime as dt
import re
from dataclasses import dataclass
from typing import Dict, Optional

import pandas as pd

from opdi_explorer import config, read, release


@dataclass
class Result:
    """A frame and the query that produced it."""
    frame: pd.DataFrame
    sql: str


#: Whether the release has an airports table, per release. Asked once: the
#: answer does not change while the app runs.
_airports: Dict[str, bool] = {}

#: The name the release's airports table is kept under on the connection,
#: once it has been read (see `has_airports`).
_AIRPORTS_TABLE = "explorer_airports"


def forget() -> None:
    """Drop what was learned about the release (for tests that swap it)."""
    _airports.clear()


def _release_root() -> str:
    return config.RELEASE.rstrip("/").replace("s3a://", "s3://")


def _sources(day: Optional[dt.date]):
    """`(real, shown)` text for each `{placeholder}` a query may name."""
    # The airports table is read once and kept (see `has_airports`); the
    # query as shown still names the file it came from.
    real = {"airports": _AIRPORTS_TABLE}
    shown = {"airports": "read_parquet('oa_airports/*.parquet')"}
    if day is not None:
        for kind in ("flight_list", "flight_events"):
            real[kind] = f"read_parquet('{release.day_file(kind, day)}')"
            shown[kind] = f"read_parquet('{kind}/{kind}_{day:%Y%m%d}.parquet')"
    return real, shown


def _literal(value) -> str:
    """*value* as a SQL literal."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(_literal(v) for v in value)
    return "'" + str(value).replace("'", "''") + "'"


def run(template: str, day: Optional[dt.date] = None, **params) -> Result:
    """Run *template* and return its frame with the query as shown.

    `{flight_list}`, `{flight_events}` and `{airports}` name the files;
    `{name}` names a parameter, written into the query as a literal. Plain
    replacement, not `str.format`: the queries contain JSON patterns such as
    `'{%'`, which a format string would choke on.
    """
    real, shown = _sources(day)
    literals = {name: _literal(value) for name, value in params.items()}

    def fill(sources: Dict[str, str]) -> str:
        # One pass over the template. Filling the placeholders one after
        # another would re-read text already written in: a call sign typed
        # as `{flight_list}` became a file name inside a string literal.
        known = {**sources, **literals}
        return _PLACEHOLDER.sub(
            lambda m: known.get(m.group(1), m.group(0)), _tidy(template))

    return Result(read.query(fill(real)), fill(shown))


_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _tidy(sql: str) -> str:
    """Strip the indentation a triple-quoted query carries."""
    lines = [ln for ln in sql.strip("\n").splitlines()]
    pad = min((len(ln) - len(ln.lstrip()) for ln in lines if ln.strip()),
              default=0)
    return "\n".join(ln[pad:] for ln in lines).strip()


def has_airports() -> bool:
    """Whether the release carries `oa_airports` (names and positions).

    Reads the table once and keeps it on the connection. It is small -- one
    row per airport in the world -- and reading it from the store cost four
    to five seconds every time a query joined it, three times on one step.
    Kept per release and per connection, so another release, or a fresh
    connection, reads its own.
    """
    key = _release_root()
    if _airports.get(key) and not read.query(
            "SELECT 1 FROM duckdb_tables() "
            f"WHERE table_name = '{_AIRPORTS_TABLE}'").empty:
        return True     # read for this release, and still on this connection
    try:
        read.query(f"""
            CREATE OR REPLACE TEMP TABLE {_AIRPORTS_TABLE} AS
            SELECT *
            FROM read_parquet('{key}/oa_airports/*.parquet')""")
    except Exception:  # noqa: BLE001
        # Not remembered. "No" from one failed read may be a network blip,
        # and remembering it would take the maps away until a restart.
        return False
    _airports.clear()
    _airports[key] = True
    return True


def J(name: str) -> str:
    """SQL reading field *name* out of `info`.

    `info` is JSON text, an empty text on events with no details, and -- in
    principle -- anything at all. Only valid JSON is parsed: an unreadable
    `info` means "no details", never a failed query.

    Queries that group on such a field read it in a CTE first and group on
    the plain column. Filtering a `GROUP BY ALL` on the field in `HAVING`
    pulled `info` itself into the grouping, and two crossings of the same
    boundary came back as two rows of one.
    """
    # `TRY_CAST` turns text that is not JSON into NULL. A `CASE WHEN
    # json_valid(info)` guard around the parse is not enough: DuckDB 1.4
    # parses before it tests the CASE, and fails on an empty text.
    return f"json_extract_string(TRY_CAST(info AS JSON), '$.{name}')"


def json_field(name: str) -> str:
    return J(name)


# ===========================================================================
# 1 -- the day, and the flight list
# ===========================================================================

def day_numbers(day) -> Result:
    return run("""
        SELECT (SELECT count(*) FROM {flight_list}) AS flights,
               (SELECT count(*) FROM {flight_events}) AS events,
               (SELECT count(DISTINCT a) FROM (
                    SELECT adep AS a FROM {flight_list}
                    UNION ALL SELECT ades FROM {flight_list})
                 WHERE a IS NOT NULL) AS airports,
               (SELECT count(DISTINCT icao24) FROM {flight_list}) AS aircraft,
               (SELECT count(DISTINCT type) FROM {flight_events}) AS event_types
        """, day)


def days_trend() -> Result:
    """Flights and events per published day, from the catalogue."""
    cat = release.catalogue()
    cols = [c for c in ("day", "flights", "events") if c in cat.columns]
    return Result(
        cat[cols].copy(),
        "SELECT day, flights, events\n"
        "FROM read_parquet('catalogue.parquet')\nORDER BY day")


#: The events that mark a flight's milestones, each expected once: off
#: block, take-off, landing and in block.
_MILESTONES = ("AOBT", "ATOT", "ALDT", "AIBT")

#: De-icing happens between leaving the stand and taking off; a de-icing
#: pad "entered" on the stand is a stand drawn over a pad on the map.
_DEICING = ("entry-deicing_pad", "exit-deicing_pad")

#: Seconds on a de-icing pad that make a stop there; fewer is taxiing across.
_MIN_DEICING_S = 120

#: Events of the approach, which come before the landing.
_BEFORE_LANDING = ("xing-runway-threshold", "go-around")

#: Seconds an event milestone may differ from the flight list's own time.
_MILESTONE_SLACK_S = 60


#: Candidates for the day's example the query returns, best first. The build
#: keeps the first whose track makes a good demo (`tracks.demo_problems`).
EXAMPLE_CANDIDATES = 10

#: Believable taxi times for the example, in minutes.
EXAMPLE_TAXI_OUT_MIN = (4, 40)
EXAMPLE_TAXI_IN_MIN = (2, 30)

#: Parking positions passed at each end, at most: more is an aircraft drawn
#: across its neighbours' stands.
EXAMPLE_MAX_STANDS = 2

#: Event types of a holding pattern and of a point merge leg: an example
#: with them shows more of what the events table holds.
_HOLDING = ("holding-start", "holding-end")
_POINT_MERGE = ("pms-leg-entry", "pms-leg-exit", "pms-merge-point")


#: Days whose example is chosen by hand, kept whatever the rules say: the
#: flight's `flight_id`, by day.
PINNED_EXAMPLES = {
    dt.date(2026, 8, 1): "8428a1f7093c4f10_1785566664",   # SWR36K LSZH-LPPT
    dt.date(2026, 8, 2): "3a9db23e596ba365_1785630169",   # JST511 YSSY-YMML
}


#: Regions outside Europe and North America, by the start of their airports'
#: ICAO codes.
REGIONS = {
    "Middle East": ("O",),
    "East Asia": ("R", "Z", "VH", "VM"),
    "South and Southeast Asia": ("VA", "VC", "VD", "VE", "VG", "VI", "VL",
                                 "VN", "VO", "VQ", "VR", "VT", "VV", "VY",
                                 "W"),
    "Oceania": ("Y", "N", "A"),
    "Africa": ("D", "F", "G", "H"),
    "South America": ("S",),
}

#: Days whose example flies to, from or within a region of `REGIONS`, for a
#: tour that goes round the world, and whether it leaves its continent. Few
#: flights there are seen from stand to stand -- ground coverage is thin --
#: so these are the regions and days that have one: on 2 and 20 August none
#: leaves its continent, and those days break the alternation of
#: `intercontinental`.
EXAMPLE_REGIONS = {
    dt.date(2026, 8, 2): ("Oceania", False),
    dt.date(2026, 8, 4): ("East Asia", True),
    dt.date(2026, 8, 6): ("East Asia", True),
    dt.date(2026, 8, 10): ("South America", True),
    dt.date(2026, 8, 14): ("East Asia", True),
    dt.date(2026, 8, 16): ("East Asia", True),
    dt.date(2026, 8, 19): ("Oceania", False),
    dt.date(2026, 8, 20): ("East Asia", False),
    dt.date(2026, 8, 27): ("Oceania", False),
    dt.date(2026, 8, 31): ("East Asia", False),
}


def in_region(code: str, region: str) -> str:
    """SQL for whether airport *code* (a column) lies in *region*."""
    return "(" + " OR ".join(
        f"left({code}, {len(p)}) = '{p}'" for p in REGIONS[region]) + ")"


def continent(code: str) -> str:
    """SQL for the continent of airport *code* (a column), from the region
    its ICAO code starts with: E and L Europe; K, C, P, M and T North America
    with Central America and the Caribbean; S South America; D, F, G and H
    Africa; A, N and Y Oceania; the rest Asia, but for Russia west of the
    Urals and its western neighbours (UK, UM, UG, UB, UL, UU, UR), which are
    Europe. OurAirports' own `continent` column is not used: it puts Rhodes
    in Asia and reads North America ("NA") as missing."""
    return f"""CASE
            WHEN left({code}, 1) IN ('E', 'L', 'B') THEN 'Europe'
            WHEN left({code}, 2) IN ('UK', 'UM', 'UG', 'UB', 'UL', 'UU', 'UR')
                THEN 'Europe'
            WHEN left({code}, 1) IN ('K', 'C', 'P', 'M', 'T')
                THEN 'North America'
            WHEN left({code}, 1) = 'S' THEN 'South America'
            WHEN left({code}, 1) IN ('D', 'F', 'G', 'H') THEN 'Africa'
            WHEN left({code}, 1) IN ('A', 'N', 'Y') THEN 'Oceania'
            ELSE 'Asia' END"""


def intercontinental(day) -> bool:
    """Whether *day*'s example flies between continents: every other day,
    the even ones, but for a day of `EXAMPLE_REGIONS`, which says."""
    if day in EXAMPLE_REGIONS:
        return EXAMPLE_REGIONS[day][1]
    return day.day % 2 == 0


def example_flight(day) -> Result:
    """The day's best example flights, best first (see `_example_flights`):
    on a day of `EXAMPLE_REGIONS` flying to, from or within its region, or,
    should the region have none that day, by the rules alone."""
    if day not in PINNED_EXAMPLES and day in EXAMPLE_REGIONS:
        found = _example_flights(day, EXAMPLE_REGIONS[day][0])
        if not found.frame.empty:
            return found
    return _example_flights(day)


def _example_flights(day, region: Optional[str] = None) -> Result:
    """The day's best example flights, best first: whole, and right on the
    ground.

    Each has every part of a flight: off block, taxiway events before the
    take-off, line-up, take-off roll, take-off, top of climb, top of descent,
    landing, runway exit, taxiway events after it, and in block.

    Of the flights whose four block and runway times are all known and in
    order inside the track -- first seen, off block, take-off, landing, in
    block, last seen, so a take-off is never the first sighting -- with each
    milestone an event found once, at the flight list's time, and the line-up,
    top of climb, top of descent and runway exit (where found) in their
    places, de-icing between off block and take-off, and the approach before
    the landing.

    On the ground: off block and in block each at a named stand; the apron
    left after off block and before the first taxiway, and entered after
    the last taxiway and before in block; taxiing that begins after off
    block; a believable taxi out and in; and no more than two parking
    positions passed at each end.

    On even days the flight is between continents, on odd days within one
    (see `continent`). Flights with a holding
    pattern or a point merge leg come first, then those with the most kinds
    of event, the fewest unnamed taxiways and the fewest parking positions.
    """
    pinned = PINNED_EXAMPLES.get(day)
    if pinned is not None:
        return run("""
        SELECT f.*, count(DISTINCT e.type) AS kinds, count(*) AS events
        FROM {flight_list} f
        JOIN {flight_events} e USING (flight_id)
        WHERE f.flight_id = {flight_id}
        GROUP BY ALL
        """, day, flight_id=pinned)

    def at(t: str, how: str = "min") -> str:
        return f"{how}(event_time) FILTER (WHERE type = '{t}')"

    def among(types, how: str = "min") -> str:
        listed = ", ".join(f"'{t}'" for t in types)
        return f"{how}(event_time) FILTER (WHERE type IN ({listed}))"

    def listed(types) -> str:
        return ", ".join(f"'{t}'" for t in types)

    def once(t: str) -> str:
        return f"count(*) FILTER (WHERE type = '{t}') = 1"

    def agrees(t: str, column: str) -> str:
        return (f"abs(date_diff('second', c.{t.lower()}, f.{column})) "
                f"<= {_MILESTONE_SLACK_S}")

    same = f"{continent('f.adep')} = {continent('f.ades')}"
    continent_rule = (f"AND NOT ({same})" if intercontinental(day)
                      else f"AND {same}")
    if region is not None:
        continent_rule += (f"\n              AND ({in_region('f.adep', region)}"
                           f" OR {in_region('f.ades', region)})")

    out_lo, out_hi = EXAMPLE_TAXI_OUT_MIN
    in_lo, in_hi = EXAMPLE_TAXI_IN_MIN
    return run(f"""
        WITH c AS (
            SELECT flight_id,
                   count(DISTINCT type) AS kinds, count(*) AS events,
                   {' AND '.join(once(t) for t in _MILESTONES)} AS once_each,
                   {once('top-of-climb')} AND {once('top-of-descent')}
                       AS one_top_each,
                   {at('entry-taxiway')} AS taxi_first,
                   {at('entry-taxiway', 'max')} AS taxi_last,
                   {at('AOBT')} AS aobt, {at('ATOT')} AS atot,
                   {at('ALDT')} AS aldt, {at('AIBT')} AS aibt,
                   max({J('stand')}) FILTER (WHERE type = 'AOBT') AS aobt_stand,
                   max({J('stand')}) FILTER (WHERE type = 'AIBT') AS aibt_stand,
                   {at('line-up', 'max')} AS line_up,
                   {at('take-off-roll', 'max')} AS roll,
                   {at('top-of-climb')} AS toc, {at('top-of-descent')} AS tod,
                   {at('runway-vacated')} AS vacated,
                   {among(_DEICING)} AS deiced_from,
                   {among(_DEICING, 'max')} AS deiced_to,
                   min(TRY_CAST(regexp_extract(
                           info, '"opdi_time_in_use_s":\\s*([0-9.]+)', 1)
                           AS DOUBLE))
                       FILTER (WHERE type IN ({listed(_DEICING)}))
                       AS deiced_s,
                   {among(_BEFORE_LANDING)} AS approach_from,
                   {among(_BEFORE_LANDING, 'max')} AS approach_to,
                   {among(_HOLDING)} AS holding_from,
                   {among(_HOLDING, 'max')} AS holding_to,
                   {among(_POINT_MERGE)} AS pms_from,
                   {among(_POINT_MERGE, 'max')} AS pms_to,
                   min(event_time) AS first_event,
                   max(event_time) AS last_event
            FROM {{flight_events}}
            GROUP BY flight_id
        ),
        whole AS (
            SELECT f.*, c.* EXCLUDE (flight_id, aobt, atot, aldt, aibt),
                   c.aobt AS ev_aobt, c.aldt AS ev_aldt
            FROM {{flight_list}} f
            JOIN c USING (flight_id)
            WHERE {_AIRLINE} AND f.typecode IS NOT NULL
              AND {_TIMED}
              AND f.first_seen < f.aobt AND f.aibt < f.last_seen
              AND c.once_each AND c.one_top_each
              AND {agrees('AOBT', 'aobt')} AND {agrees('ATOT', 'atot')}
              AND {agrees('ALDT', 'aldt')} AND {agrees('AIBT', 'aibt')}
              AND c.first_event >= f.first_seen AND c.last_event <= f.last_seen
              AND c.taxi_first < c.atot AND c.taxi_last > c.aldt
              AND c.line_up IS NOT NULL AND c.roll IS NOT NULL
              AND c.vacated IS NOT NULL
              AND coalesce(c.line_up < c.atot AND c.line_up > c.aobt, TRUE)
              AND coalesce(c.roll < c.atot AND c.roll > c.aobt, TRUE)
              AND coalesce(c.toc > c.atot AND c.toc < c.aldt, TRUE)
              AND coalesce(c.tod > c.atot AND c.tod < c.aldt, TRUE)
              AND coalesce(c.toc < c.tod, TRUE)
              AND coalesce(c.vacated > c.aldt AND c.vacated < c.aibt, TRUE)
              AND coalesce(c.deiced_from > c.aobt AND c.deiced_to < c.atot
                           AND c.deiced_s >= {_MIN_DEICING_S}, TRUE)
              AND coalesce(c.approach_from > c.atot
                           AND c.approach_to < c.aldt, TRUE)
              AND coalesce(c.holding_from > c.atot
                           AND c.holding_to < c.aldt, TRUE)
              AND coalesce(c.pms_from > c.atot AND c.pms_to < c.aldt, TRUE)
              AND date_diff('minute', f.first_seen, f.last_seen)
                  < {{max_hours}} * 60
              -- On the ground: at a stand at each end, a believable taxi.
              AND c.aobt_stand IS NOT NULL AND c.aibt_stand IS NOT NULL
              AND c.taxi_first >= c.aobt
              AND date_diff('second', f.aobt, f.atot)
                  BETWEEN {out_lo * 60} AND {out_hi * 60}
              AND date_diff('second', f.aldt, f.aibt)
                  BETWEEN {in_lo * 60} AND {in_hi * 60}
              {continent_rule}
        ),
        ground AS (
            -- What the flight did on the ground at each end, read against
            -- its own off block, take-off, landing and in block.
            SELECT e.flight_id,
                   min(e.event_time) FILTER (WHERE e.type = 'exit-apron'
                       AND e.event_time BETWEEN w.ev_aobt - INTERVAL 60 SECOND
                                            AND w.taxi_first)
                       AS apron_left,
                   max(e.event_time) FILTER (WHERE e.type = 'exit-taxiway'
                       AND e.event_time > w.ev_aldt) AS taxi_in_end,
                   max(e.event_time) FILTER (WHERE e.type = 'entry-apron'
                       AND e.event_time > w.ev_aldt) AS apron_entered,
                   count(DISTINCT {J('osm_ref')}) FILTER (
                       WHERE e.type LIKE '%parking_position'
                         AND e.event_time <= w.atot) AS stands_out,
                   count(DISTINCT {J('osm_ref')}) FILTER (
                       WHERE e.type LIKE '%parking_position'
                         AND e.event_time >= w.aldt) AS stands_in,
                   count(*) FILTER (WHERE e.type LIKE '%taxiway'
                       AND {J('osm_ref')} IS NULL) AS unnamed_taxiways
            FROM {{flight_events}} e
            JOIN whole w USING (flight_id)
            GROUP BY e.flight_id
        )
        SELECT w.* EXCLUDE (ev_aobt, ev_aldt)
        FROM whole w
        JOIN ground g USING (flight_id)
        WHERE g.apron_left IS NOT NULL
          AND g.apron_entered BETWEEN g.taxi_in_end - INTERVAL 60 SECOND
                                  AND w.aibt + INTERVAL 60 SECOND
          AND g.stands_out <= {EXAMPLE_MAX_STANDS}
          AND g.stands_in <= {EXAMPLE_MAX_STANDS}
        ORDER BY (w.holding_from IS NOT NULL)::INT
                     + (w.pms_from IS NOT NULL)::INT DESC,
                 w.kinds DESC, g.unnamed_taxiways,
                 g.stands_out + g.stands_in, w.events, w.flight_id
        LIMIT {EXAMPLE_CANDIDATES}
        """, day, max_hours=MAX_FLIGHT_HOURS)


def airport_names() -> Result:
    """Every airport's name, by its code: OurAirports' `ident` and `name`.

    Empty when the release has no airports table; the codes are then shown
    alone.
    """
    if not has_airports():
        return Result(pd.DataFrame({"airport": pd.Series(dtype="string"),
                                    "name": pd.Series(dtype="string")}), "")
    return run("""
        SELECT ident AS airport, name
        FROM {airports}
        WHERE ident IS NOT NULL AND name IS NOT NULL
        ORDER BY ident
        """)


def airports_by_departures(day) -> Result:
    counts = """
        WITH movements AS (
            SELECT adep AS airport, count(*) AS departures, 0 AS arrivals
            FROM {flight_list}
            WHERE movement_dep AND adep IS NOT NULL
            GROUP BY adep
            UNION ALL
            SELECT ades, 0, count(*)
            FROM {flight_list}
            WHERE movement_arr AND ades IS NOT NULL
            GROUP BY ades
        )"""
    if has_airports():
        return run(counts + """
        SELECT m.airport, any_value(a.name) AS name,
               any_value(a.latitude_deg) AS lat,
               any_value(a.longitude_deg) AS lon,
               sum(m.departures) AS departures, sum(m.arrivals) AS arrivals
        FROM movements m
        LEFT JOIN {airports} a ON a.ident = m.airport
        GROUP BY m.airport
        ORDER BY sum(m.departures) + sum(m.arrivals) DESC, m.airport
        """, day)
    return run(counts + """
        SELECT airport, CAST(NULL AS VARCHAR) AS name,
               CAST(NULL AS DOUBLE) AS lat, CAST(NULL AS DOUBLE) AS lon,
               sum(departures) AS departures, sum(arrivals) AS arrivals
        FROM movements
        GROUP BY airport
        ORDER BY sum(departures) + sum(arrivals) DESC, airport
        """, day)


def busiest_routes(day, n: int = 30) -> Result:
    pairs = """
        WITH routes AS (
            SELECT adep, ades, count(*) AS flights
            FROM {flight_list}
            WHERE adep IS NOT NULL AND ades IS NOT NULL AND adep <> ades
            GROUP BY adep, ades
            ORDER BY flights DESC, adep, ades
            LIMIT {n}
        )"""
    if has_airports():
        return run(pairs + """
        SELECT r.adep, r.ades, r.flights,
               a.latitude_deg AS adep_lat, a.longitude_deg AS adep_lon,
               b.latitude_deg AS ades_lat, b.longitude_deg AS ades_lon
        FROM routes r
        LEFT JOIN {airports} a ON a.ident = r.adep
        LEFT JOIN {airports} b ON b.ident = r.ades
        ORDER BY r.flights DESC, r.adep, r.ades
        """, day, n=n)
    return run(pairs + """
        SELECT adep, ades, flights,
               CAST(NULL AS DOUBLE) AS adep_lat, CAST(NULL AS DOUBLE) AS adep_lon,
               CAST(NULL AS DOUBLE) AS ades_lat, CAST(NULL AS DOUBLE) AS ades_lon
        FROM routes
        ORDER BY flights DESC, adep, ades
        """, day, n=n)


def flights_by_hour(day) -> Result:
    return run("""
        SELECT hour(first_seen) AS hour, count(*) AS flights
        FROM {flight_list}
        GROUP BY 1
        ORDER BY 1
        """, day)


def aircraft_types(day, n: int = 20) -> Result:
    return run("""
        SELECT typecode, count(*) AS flights
        FROM {flight_list}
        WHERE typecode IS NOT NULL
        GROUP BY typecode
        ORDER BY flights DESC, typecode
        LIMIT {n}
        """, day, n=n)


def operators(day, n: int = 20) -> Result:
    return run("""
        SELECT icao_operator AS operator, count(*) AS flights
        FROM {flight_list}
        WHERE icao_operator IS NOT NULL
        GROUP BY icao_operator
        ORDER BY flights DESC, operator
        LIMIT {n}
        """, day, n=n)


def airborne_time_by_type(day, n: int = 12) -> Result:
    """Take-off to landing, per aircraft type, as quartiles."""
    return run("""
        WITH t AS (
            SELECT typecode, date_diff('second', atot, aldt) / 60.0 AS minutes
            FROM {flight_list}
            WHERE atot IS NOT NULL AND aldt IS NOT NULL AND typecode IS NOT NULL
        )
        SELECT typecode, count(*) AS flights,
               quantile_cont(minutes, 0.10) AS p10,
               quantile_cont(minutes, 0.25) AS q1,
               quantile_cont(minutes, 0.50) AS median,
               quantile_cont(minutes, 0.75) AS q3,
               quantile_cont(minutes, 0.90) AS p90
        FROM t
        WHERE minutes BETWEEN 0 AND 1200
        GROUP BY typecode
        ORDER BY flights DESC, typecode
        LIMIT {n}
        """, day, n=n)


# ===========================================================================
# 2 -- flight events, one type at a time
# ===========================================================================

def type_counts(day) -> Result:
    return run("""
        SELECT type, count(*) AS events, count(DISTINCT flight_id) AS flights
        FROM {flight_events}
        GROUP BY type
        ORDER BY events DESC, type
        """, day)


def sample_row(day, type_: str) -> Result:
    """One whole row of *type_*, one with details where there is one."""
    return run("""
        SELECT *
        FROM {flight_events}
        WHERE type = {type}
        ORDER BY (info LIKE '{%') DESC, event_id
        LIMIT 1
        """, day, type=type_)


#: Events drawn per type on the "where it happens" map, and track ends on
#: the track-limits map. Each point carries its hover text, so more would
#: make the page slow to open without showing a different picture.
WHERE_SAMPLE = 5000
TRACK_LIMITS_SAMPLE = 10000


def where(day, type_: str, n: int = WHERE_SAMPLE) -> Result:
    """Where events of *type_* happen: a sample of their positions.

    Sampled from the events of that type, in a subquery. A `USING SAMPLE` on
    the scan itself samples the file *before* the filter: asked for 20,000
    taxiway entries out of six million events, it returned 1,714.
    """
    return run(f"""
        SELECT *
        FROM (
            SELECT latitude AS lat, longitude AS lon, {_HOVER}
            FROM {{flight_events}}
            WHERE type = {{type}}
              AND latitude IS NOT NULL AND longitude IS NOT NULL
        )
        USING SAMPLE reservoir({{n}} ROWS) REPEATABLE (42)
        """, day, type=type_, n=n)


def by_hour(day, type_: str) -> Result:
    return run("""
        SELECT hour(event_time) AS hour, count(*) AS events
        FROM {flight_events}
        WHERE type = {type}
        GROUP BY 1
        ORDER BY 1
        """, day, type=type_)


def top_airports_for(day, type_: str, n: int = 30) -> Result:
    """The airports with the most events of *type_*."""
    return run(f"""
        WITH e AS (
            SELECT coalesce({J('apt_icao')}, {J('osm_airport')}, ades, adep)
                       AS airport
            FROM {{flight_events}}
            WHERE type = {{type}}
        )
        SELECT airport, count(*) AS events
        FROM e
        WHERE airport IS NOT NULL
        GROUP BY airport
        ORDER BY events DESC, airport
        LIMIT {{n}}
        """, day, type=type_, n=n)


def runway_use(day, airport: str) -> Result:
    """Take-offs and landings per runway and hour at *airport*."""
    return run(f"""
        WITH e AS (
            SELECT hour(event_time) AS hour, {J('runway')} AS runway,
                   {J('apt_icao')} AS airport,
                   CASE type WHEN 'ATOT' THEN 'take-off' ELSE 'landing' END
                       AS kind
            FROM {{flight_events}}
            WHERE type IN ('ATOT', 'ALDT')
        )
        SELECT hour, runway, kind, count(*) AS movements
        FROM e
        WHERE airport = {{airport}} AND runway IS NOT NULL
        GROUP BY hour, runway, kind
        ORDER BY hour, runway, kind
        """, day, airport=airport)


def runway_airports(day, n: int = 30) -> Result:
    """The airports `runway_use` has something to show for.

    Counted the way `runway_use` filters -- a take-off or landing that names
    both the airport and the runway in `info` -- so an airport offered here
    is never one whose chart then comes up empty.
    """
    return run(f"""
        WITH e AS (
            SELECT {J('apt_icao')} AS airport, {J('runway')} AS runway
            FROM {{flight_events}}
            WHERE type IN ('ATOT', 'ALDT')
        )
        SELECT airport, count(*) AS movements
        FROM e
        WHERE airport IS NOT NULL AND runway IS NOT NULL
        GROUP BY airport
        ORDER BY movements DESC, airport
        LIMIT {{n}}
        """, day, n=n)


def go_arounds_by_airport(day, n: int = 25) -> Result:
    return run(f"""
        WITH e AS (
            SELECT coalesce({J('apt_icao')}, ades) AS airport, flight_id
            FROM {{flight_events}}
            WHERE type = 'go-around'
        )
        SELECT airport, count(*) AS go_arounds,
               count(DISTINCT flight_id) AS flights
        FROM e
        WHERE airport IS NOT NULL
        GROUP BY airport
        ORDER BY go_arounds DESC, airport
        LIMIT {{n}}
        """, day, n=n)


def lineup_to_roll(day) -> Result:
    """Seconds between lining up and starting the take-off run, binned."""
    return run("""
        WITH lined AS (
            SELECT flight_id, min(event_time) AS t
            FROM {flight_events} WHERE type = 'line-up' GROUP BY flight_id
        ), rolled AS (
            SELECT flight_id, min(event_time) AS t
            FROM {flight_events} WHERE type = 'take-off-roll' GROUP BY flight_id
        )
        SELECT floor(date_diff('second', lined.t, rolled.t) / 15) * 15
                   AS seconds,
               count(*) AS flights
        FROM lined JOIN rolled USING (flight_id)
        WHERE date_diff('second', lined.t, rolled.t) BETWEEN 0 AND 1800
        GROUP BY 1
        ORDER BY 1
        """, day)


def taxi_out_by_airport(day, n: int = 25, min_flights: int = 5) -> Result:
    """Off-block to take-off, per airport."""
    return run(f"""
        WITH taxi AS (
            SELECT coalesce({J('apt_icao')}, adep) AS airport,
                   date_diff('second', event_time,
                             TRY_CAST({J('take_off')} AS TIMESTAMP)) / 60.0
                       AS minutes
            FROM {{flight_events}}
            WHERE type = 'AOBT'
        )
        SELECT airport, count(*) AS flights,
               quantile_cont(minutes, 0.5) AS median_min,
               quantile_cont(minutes, 0.9) AS p90_min
        FROM taxi
        WHERE airport IS NOT NULL AND minutes BETWEEN 0 AND 120
        GROUP BY airport
        HAVING count(*) >= {{min_flights}}
        ORDER BY flights DESC, airport
        LIMIT {{n}}
        """, day, n=n, min_flights=min_flights)


def surface_time_by_kind(day) -> Result:
    """Time spent on each kind of airport area, as quartiles."""
    return run(f"""
        WITH used AS (
            SELECT {J('osm_aeroway')} AS kind,
                   TRY_CAST({J('opdi_time_in_use_s')} AS DOUBLE) AS seconds
            FROM {{flight_events}}
            WHERE type LIKE 'exit-%'
        )
        SELECT kind, count(*) AS events,
               quantile_cont(seconds, 0.25) AS q1,
               quantile_cont(seconds, 0.50) AS median,
               quantile_cont(seconds, 0.75) AS q3,
               quantile_cont(seconds, 0.90) AS p90
        FROM used
        WHERE kind IS NOT NULL AND seconds IS NOT NULL
        GROUP BY kind
        ORDER BY events DESC, kind
        """, day)


def toc_altitude(day) -> Result:
    """Altitude of the top of climb, in 1,000 ft bins."""
    return run("""
        SELECT floor(altitude_ft / 1000) * 1000 AS altitude_ft,
               count(*) AS flights
        FROM {flight_events}
        WHERE type = 'top-of-climb' AND altitude_ft IS NOT NULL
        GROUP BY 1
        ORDER BY 1
        """, day)


def level_off_by_level(day) -> Result:
    """Level-offs by phase and altitude: how many, and how long."""
    return run(f"""
        WITH lo AS (
            SELECT CASE type WHEN 'level-off-climb-end' THEN 'climb'
                             ELSE 'descent' END AS phase,
                   TRY_CAST({J('level_ft')} AS DOUBLE) AS level_ft,
                   TRY_CAST({J('duration_s')} AS DOUBLE) AS duration_s
            FROM {{flight_events}}
            WHERE type IN ('level-off-climb-end', 'level-off-descent-end')
        )
        SELECT phase, floor(level_ft / 1000) * 1000 AS level_ft,
               count(*) AS level_offs,
               quantile_cont(duration_s, 0.5) AS median_s
        FROM lo
        WHERE level_ft IS NOT NULL
        GROUP BY phase, floor(level_ft / 1000) * 1000
        ORDER BY phase, level_ft
        """, day)


def arrival_bearings(day, airport: str) -> Result:
    """From which direction arrivals cross 40 NM around *airport*."""
    return run(f"""
        WITH e AS (
            SELECT TRY_CAST({J('bearing')} AS DOUBLE) AS bearing,
                   {J('apt_icao')} AS airport, {J('direction')} AS direction
            FROM {{flight_events}}
            WHERE type = 'xing-40nm'
        )
        SELECT floor(bearing / 10) * 10 AS bearing, count(*) AS flights
        FROM e
        WHERE airport = {{airport}} AND direction = 'inbound'
          AND bearing IS NOT NULL
        GROUP BY floor(bearing / 10) * 10
        ORDER BY 1
        """, day, airport=airport)


#: The columns of an event row its hover needs (see `details.hover`): what
#: it is, when, how high and how far into the flight, what it measured, and
#: which flight it was.
EVENT_HOVER_COLUMNS = ("type", "event_time", "altitude_ft",
                       "distance_flown_nm", "time_passed_s", "info",
                       "flt_id", "adep", "ades")
_HOVER = ("type, event_time, altitude_ft, distance_flown_nm, time_passed_s, "
          "info, trim(flt_id) AS flt_id, adep, ades")


def holding_stats(day) -> Result:
    """Every holding of the day, with its measurements."""
    return run(f"""
        SELECT flight_id, ades AS airport,
               holding_duration_s AS duration_s, {_HOVER},
               holding_circuits AS circuits,
               holding_distance_nm AS distance_nm,
               {J('pattern')} AS pattern, {J('context')} AS context,
               latitude AS lat, longitude AS lon
        FROM {{flight_events}}
        WHERE type = 'holding-end'
        ORDER BY duration_s DESC, flight_id
        """, day)


def holdings_by_destination(day, n: int = 25) -> Result:
    """Holdings before landing, per destination.

    Only those whose `context` is `arrival`. Every holding has a destination
    on its row, but a hold far from it, or the orbits of a training flight
    that left and returned to one aerodrome, is not a hold before landing --
    and counted in, the training aerodromes lead the ranking.
    """
    return run(f"""
        WITH h AS (
            SELECT ades AS airport, flight_id, holding_duration_s AS seconds,
                   {J('context')} AS context
            FROM {{flight_events}}
            WHERE type = 'holding-end'
        )
        SELECT airport, count(*) AS holdings,
               count(DISTINCT flight_id) AS flights,
               sum(seconds) / 60.0 AS minutes,
               quantile_cont(seconds, 0.5) / 60.0 AS median_min
        FROM h
        WHERE airport IS NOT NULL AND context = 'arrival'
        GROUP BY airport
        ORDER BY holdings DESC, airport
        LIMIT {{n}}
        """, day, n=n)


def pms_leg_vs_direct(day) -> Result:
    """Each point-merge leg flown: distance along it, and what was left."""
    return run(f"""
        SELECT flight_id, coalesce({J('apt_icao')}, ades) AS airport,
               {J('merge_point')} AS merge_point,
               pms_leg_distance_nm AS leg_nm,
               pms_direct_to_distance_nm AS direct_nm,
               pms_leg_time_s AS leg_s, {_HOVER}
        FROM {{flight_events}}
        WHERE type = 'pms-leg-exit'
        ORDER BY airport, flight_id
        """, day)


def fir_boundaries(day, n: int = 25) -> Result:
    """The airspace boundaries crossed most often, side by side."""
    return run(f"""
        WITH e AS (
            SELECT {J('fir_from')} AS fir_from, {J('fir_to')} AS fir_to,
                   {J('vertical')} AS vertical
            FROM {{flight_events}}
            WHERE type = 'xing-fir'
        )
        SELECT fir_from, fir_to, count(*) AS crossings
        FROM e
        WHERE fir_from IS NOT NULL AND fir_to IS NOT NULL
          AND coalesce(vertical, 'false') <> 'true'
        GROUP BY fir_from, fir_to
        ORDER BY crossings DESC, fir_from, fir_to
        LIMIT {{n}}
        """, day, n=n)


def track_limits(day, n: int = TRACK_LIMITS_SAMPLE) -> Result:
    """Where tracks begin and end: a picture of what the receivers see."""
    return run(f"""
        SELECT *
        FROM (
            SELECT latitude AS lat, longitude AS lon,
                   CASE type WHEN 'first_seen' THEN 'first seen'
                             ELSE 'last seen' END AS which, {_HOVER}
            FROM {{flight_events}}
            WHERE type IN ('first_seen', 'last_seen')
              AND latitude IS NOT NULL AND longitude IS NOT NULL
        )
        USING SAMPLE reservoir({{n}} ROWS) REPEATABLE (42)
        """, day, n=n)


# ===========================================================================
# 3 -- one flight
# ===========================================================================

#: Showcase categories, in the order offered, with what each one is.
#:
#: Named after the event they show, so the list reads as "flights with a ...".
#: There is no "most events" category: the flights with the most events are
#: long taxi sequences at big airports, which is a count, not something to
#: look at.
SHOWCASE: Dict[str, str] = {
    "Holding pattern": "Airline flights that flew a holding pattern on the "
                       "way in: loops flown while waiting to land.",
    "Go-around": "Airline flights that gave up a landing, climbed away and "
                 "came round again.",
    "Point merge": "Arrivals that flew along a point-merge leg before being "
                   "turned towards the runway.",
    "Gate to gate": "Flights followed from the stand they left to the stand "
                    "they reached, with their taxi, runway and block events.",
    "Runway crossing": "Flights that taxied across another runway on their "
                       "way to or from their own.",
    "De-icing": "Flights that stopped on a de-icing pad before take-off.",
    "Stepped descent": "Arrivals that levelled off several times on the way "
                       "down, instead of descending in one go.",
    "Many airspace crossings": "Flights that passed through the most flight "
                               "information regions.",
    "Long haul": "The longest flights that were followed from take-off to "
                 "landing.",
    "Training circuits": "Flights that left and returned to one aerodrome, "
                         "flying circuits and orbits: a good picture of what "
                         "the detectors see.",
}

#: Per category: (extra filter, score, why-text), all SQL over `f` (the flight
#: row) and `c` (its event counts).
_AIRLINE = ("f.adep IS NOT NULL AND f.ades IS NOT NULL AND f.adep <> f.ades "
            "AND f.icao_operator IS NOT NULL "
            "AND f.atot IS NOT NULL AND f.aldt IS NOT NULL")


def _counted(column: str, one: str, many: str) -> str:
    """SQL text for "1 holding" / "3 holdings"."""
    return (f"{column} || CASE {column} WHEN 1 THEN ' {one}' "
            f"ELSE ' {many}' END")


_SHOWCASE_SQL = {
    "Holding pattern": (
        _AIRLINE + " AND c.holdings > 0", "c.circuits + c.holdings",
        _counted("c.holdings", "holding", "holdings")
        + " || ', ' || round(c.circuits, 1) || ' circuits'"),
    "Go-around": (
        _AIRLINE + " AND c.go_arounds > 0", "c.go_arounds",
        _counted("c.go_arounds", "go-around", "go-arounds")),
    "Point merge": (
        _AIRLINE + " AND c.pms_legs > 0", "c.pms_legs + c.merge_points",
        _counted("c.pms_legs", "point-merge leg", "point-merge legs")),
    "Gate to gate": (
        _AIRLINE + " AND c.off_blocks > 0 AND c.in_blocks > 0",
        "c.surface",
        "c.surface || ' events on the ground, stand to stand'"),
    "Runway crossing": (
        _AIRLINE + " AND c.runway_crossings > 0", "c.runway_crossings",
        _counted("c.runway_crossings", "runway crossing",
                 "runway crossings")),
    "De-icing": (
        _AIRLINE + " AND c.deicings > 0", "c.deicings",
        _counted("c.deicings", "stop on a de-icing pad",
                 "stops on a de-icing pad")),
    "Stepped descent": (
        _AIRLINE + " AND c.descent_level_offs > 1", "c.descent_level_offs",
        "c.descent_level_offs || ' level-offs in the descent'"),
    "Many airspace crossings": (
        _AIRLINE + " AND c.fir_crossings > 0", "c.fir_crossings",
        _counted("c.fir_crossings", "airspace crossing",
                 "airspace crossings")),
    "Long haul": (
        _AIRLINE, "date_diff('minute', f.atot, f.aldt)",
        "round(date_diff('minute', f.atot, f.aldt) / 60.0, 1) "
        "|| ' h in the air'"),
    "Training circuits": (
        "f.adep IS NOT NULL AND f.adep = f.ades "
        "AND c.holdings + c.go_arounds > 0",
        "c.holdings + c.go_arounds",
        "c.holdings || ' holdings or orbits, ' || c.go_arounds "
        "|| ' go-arounds'"),
}

#: Longest taxi believed, in minutes, from off-block to take-off and from
#: landing to in-block. A longer one is a block time taken from the wrong
#: stop (a stand visit before or after the flight), not a slow taxi.
MAX_TAXI_OUT_MIN = 90
MAX_TAXI_IN_MIN = 60

#: Every flight offered has its whole ground-to-ground story: off block, take
#: off, landing and in block, in that order, with believable taxis between.
_TIMED = (
    "f.aobt IS NOT NULL AND f.atot IS NOT NULL "
    "AND f.aldt IS NOT NULL AND f.aibt IS NOT NULL "
    "AND f.aobt < f.atot AND f.atot < f.aldt AND f.aldt < f.aibt "
    f"AND date_diff('minute', f.aobt, f.atot) <= {MAX_TAXI_OUT_MIN} "
    f"AND date_diff('minute', f.aldt, f.aibt) <= {MAX_TAXI_IN_MIN}")

#: Flights longer than this get no track, so they are not offered.
MAX_FLIGHT_HOURS = 20

_FLIGHT_COLUMNS = ("f.flight_id, trim(f.flt_id) AS flt_id, f.icao24, f.adep, "
                   "f.ades, f.first_seen, f.last_seen, f.typecode, "
                   "f.icao_operator")


def showcase(day, category: str, n: int = 5) -> Result:
    """The *n* flights of *category* most worth opening."""
    if category not in _SHOWCASE_SQL:
        raise ValueError(f"unknown showcase category {category!r}; "
                         f"expected one of {list(SHOWCASE)}")
    keep, score, why = _SHOWCASE_SQL[category]

    def n_of(*types: str) -> str:
        listed = ", ".join(f"'{t}'" for t in types)
        return f"count(*) FILTER (WHERE type IN ({listed}))"

    return run(f"""
        WITH c AS (
            SELECT flight_id, count(*) AS events,
                   {n_of('holding-end')} AS holdings,
                   coalesce(sum(holding_circuits)
                            FILTER (WHERE type = 'holding-end'), 0) AS circuits,
                   {n_of('go-around')} AS go_arounds,
                   {n_of('pms-leg-exit')} AS pms_legs,
                   {n_of('pms-merge-point')} AS merge_points,
                   {n_of('runway-crossing-entry')} AS runway_crossings,
                   {n_of('entry-deicing_pad')} AS deicings,
                   {n_of('level-off-descent-end')} AS descent_level_offs,
                   {n_of('xing-fir')} AS fir_crossings,
                   {n_of('AOBT')} AS off_blocks,
                   {n_of('AIBT')} AS in_blocks,
                   count(*) FILTER (WHERE type LIKE 'entry-%'
                                    OR type IN ('AOBT', 'AIBT', 'line-up',
                                                'take-off-roll',
                                                'runway-vacated')) AS surface
            FROM {{flight_events}}
            GROUP BY flight_id
        )
        SELECT {_FLIGHT_COLUMNS}, c.events,
               {score} AS score, {why} AS why
        FROM {{flight_list}} f
        JOIN c USING (flight_id)
        WHERE {keep}
          AND {_TIMED}
          AND date_diff('minute', f.first_seen, f.last_seen)
              < {{max_hours}} * 60
        ORDER BY score DESC, c.events DESC, f.flight_id
        LIMIT {{n}}
        """, day, n=n, max_hours=MAX_FLIGHT_HOURS)


# -- a sample of each table, to look at -------------------------------------

#: The measurement columns of the events table: what was measured at the
#: event, beside where and when it happened.
MEASUREMENT_COLUMNS = (
    "distance_flown_nm", "time_passed_s", "holding_duration_s",
    "holding_distance_nm", "holding_circuits", "pms_leg_time_s",
    "pms_leg_distance_nm", "pms_direct_to_distance_nm")

#: The event's own columns, before the flight columns repeated on each row.
EVENT_COLUMNS = ("event_id", "flight_id", "type", "event_time", "longitude",
                 "latitude", "altitude_ft", "source", "version", "info")


def sample_flight_list(day, n: int = 500) -> Result:
    """A random sample of flight-list rows, all columns."""
    return run("""
        SELECT *
        FROM {flight_list}
        USING SAMPLE reservoir({n} ROWS) REPEATABLE (7)
        """, day, n=n)


def sample_events(day, n: int = 500, type_: Optional[str] = None,
                  measured: bool = False) -> Result:
    """A random sample of event rows with their measurement columns.

    `type_` keeps one event type. `measured` keeps the rows that carry a
    holding or point-merge measurement, which are too rare (under one row in
    a thousand) to turn up in a plain sample.
    """
    columns = ", ".join(EVENT_COLUMNS + MEASUREMENT_COLUMNS)
    conditions, params = ["TRUE"], {}
    if type_:
        conditions.append("type = {type}")
        params["type"] = type_
    if measured:
        conditions.append("(holding_duration_s IS NOT NULL "
                          "OR pms_leg_time_s IS NOT NULL)")
    return run(f"""
        SELECT *
        FROM (
            SELECT {columns}
            FROM {{flight_events}}
            WHERE {' AND '.join(conditions)}
        )
        USING SAMPLE reservoir({{n}} ROWS) REPEATABLE (7)
        """, day, n=n, **params)


def search_flights(day, callsign: Optional[str] = None,
                   icao24: Optional[str] = None, n: int = 50) -> Result:
    """Flights whose callsign or address starts with the given text."""
    conditions, params = ["TRUE"], {}
    if callsign:
        conditions.append("upper(trim(f.flt_id)) LIKE upper({callsign}) || '%'")
        params["callsign"] = callsign.strip()
    if icao24:
        conditions.append("lower(f.icao24) LIKE lower({icao24}) || '%'")
        params["icao24"] = icao24.strip()
    return run(f"""
        SELECT {_FLIGHT_COLUMNS}
        FROM {{flight_list}} f
        WHERE {' AND '.join(conditions)}
        ORDER BY flt_id, f.first_seen
        LIMIT {{n}}
        """, day, n=n, **params)


def flight(day, flight_id: str) -> Result:
    """The flight-list row of one flight."""
    return run("""
        SELECT *
        FROM {flight_list}
        WHERE flight_id = {flight_id}
        """, day, flight_id=flight_id)


def flight_events(day, flight_id: str) -> Result:
    """Every event of one flight, in the order they happened."""
    return run("""
        SELECT event_id, type, event_time, latitude AS lat, longitude AS lon,
               altitude_ft, version, info, distance_flown_nm, time_passed_s,
               holding_duration_s, holding_distance_nm, holding_circuits,
               pms_leg_time_s, pms_leg_distance_nm, pms_direct_to_distance_nm
        FROM {flight_events}
        WHERE flight_id = {flight_id}
        ORDER BY event_time, event_id
        """, day, flight_id=flight_id)


# ===========================================================================
# 4 -- across flights
# ===========================================================================

def holdings_by_destination_hour(day, n: int = 15) -> Result:
    """Holding, by destination and hour, for the airports with the most."""
    return run(f"""
        WITH h AS (
            SELECT ades AS airport, hour(event_time) AS hour,
                   holding_duration_s AS seconds
            FROM {{flight_events}}
            WHERE type = 'holding-end' AND ades IS NOT NULL
              AND {J('context')} = 'arrival'
        ), top AS (
            SELECT airport FROM h GROUP BY airport
            ORDER BY count(*) DESC, airport LIMIT {{n}}
        )
        SELECT airport, hour, count(*) AS holdings,
               sum(seconds) / 60.0 AS minutes
        FROM h SEMI JOIN top USING (airport)
        GROUP BY airport, hour
        ORDER BY airport, hour
        """, day, n=n)


def level_share_in_descent(day, n: int = 25) -> Result:
    """Level flight during the descent, per arrival, by destination."""
    return run(f"""
        WITH arrived AS (
            SELECT flight_id, ades AS airport
            FROM {{flight_list}}
            WHERE movement_arr AND ades IS NOT NULL
        ), lo AS (
            -- level time of the flights that count as arrivals, so the
            -- minutes and the arrivals they are divided by are the same
            -- flights
            SELECT a.airport, e.flight_id,
                   sum(TRY_CAST({J('duration_s')} AS DOUBLE)) AS level_s
            FROM {{flight_events}} e
            JOIN arrived a USING (flight_id)
            WHERE e.type = 'level-off-descent-end'
            GROUP BY a.airport, e.flight_id
        ), arrivals AS (
            SELECT airport, count(*) AS arrivals
            FROM arrived
            GROUP BY airport
        )
        SELECT a.airport, a.arrivals,
               count(lo.flight_id) AS with_level_off,
               coalesce(sum(lo.level_s), 0) / 60.0 / a.arrivals
                   AS level_min_per_arrival
        FROM arrivals a
        LEFT JOIN lo USING (airport)
        GROUP BY a.airport, a.arrivals
        ORDER BY a.arrivals DESC, a.airport
        LIMIT {{n}}
        """, day, n=n)
