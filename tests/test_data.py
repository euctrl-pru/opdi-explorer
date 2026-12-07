"""The data layer and what the flight list answers by itself."""

import pandas as pd
import pytest

from opdi_explorer import data

from .conftest import DAY


def test_the_shown_sql_uses_relative_paths_and_runs_the_real_ones(
        explorer_release):
    r = data.flights_by_hour(DAY)
    assert "read_parquet('flight_list/flight_list_20260428.parquet')" in r.sql
    assert str(explorer_release) not in r.sql and "s3://" not in r.sql
    assert r.frame["flights"].sum() == 6


def test_the_shown_sql_is_the_query_that_ran_with_its_parameters(
        explorer_release):
    r = data.aircraft_types(DAY, n=3)
    assert "LIMIT 3" in r.sql and "{" not in r.sql
    assert not r.sql.startswith(" ")


def test_a_quote_in_a_parameter_cannot_break_the_query(explorer_release):
    assert data.run("SELECT {x} AS v", x="O'Hare").frame.iloc[0]["v"] == "O'Hare"


def test_a_json_pattern_in_a_query_survives(explorer_release):
    # `'{%'` is not a placeholder, and must reach DuckDB untouched.
    r = data.run("SELECT count(*) AS n FROM {flight_events} "
                 "WHERE info LIKE '{%'", DAY)
    assert r.frame.iloc[0]["n"] > 0 and "'{%'" in r.sql


def test_the_day_in_numbers(explorer_release):
    n = data.day_numbers(DAY).frame.iloc[0]
    assert (n["flights"], n["aircraft"], n["airports"]) == (6, 6, 7)
    assert n["events"] == 53 and n["event_types"] == 31


def test_the_trend_comes_from_the_catalogue(explorer_release):
    r = data.days_trend()
    assert list(r.frame.columns) == ["day", "flights", "events"]
    assert r.frame.iloc[0]["flights"] == 6 and "catalogue.parquet" in r.sql


def test_the_example_flight_is_a_complete_one(explorer_release):
    f = data.example_flight(DAY).frame.iloc[0]
    assert f["adep"] and f["ades"] and pd.notna(f["atot"]) and pd.notna(f["aldt"])


def test_the_example_is_the_flight_whose_milestones_all_make_sense(
        explorer_release):
    """H1 is the one flight with all four block and runway times, each found
    once, in order, inside the track; G1 has more kinds of event than some,
    but no off-block or in-block event."""
    f = data.example_flight(DAY).frame
    assert list(f["flight_id"]) == ["H1"]
    assert f.iloc[0]["kinds"] == 22


def _edit(root, table, flight, **changes):
    path = (root / "published" / table / f"{table}_20260428.parquet")
    frame = pd.read_parquet(path)
    for column, (match, value) in changes.items():
        rows = frame["flight_id"] == flight
        if match is not None:
            rows &= frame["type"] == match
        frame.loc[rows, column] = value
    frame.to_parquet(path)


_FIRST = pd.Timestamp("2026-04-28 08:00:00")


@pytest.mark.parametrize("table, changes", [
    # Off the runway the moment it is first seen: no taxi was seen.
    ("flight_list", {"atot": (None, _FIRST)}),
    ("flight_list", {"aobt": (None, pd.NaT)}),
    # Parked after it was last seen.
    ("flight_list", {"aibt": (None, _FIRST + pd.Timedelta(hours=3))}),
    # The take-off event far from the flight list's take-off time.
    ("flight_events", {"event_time": ("ATOT", _FIRST + pd.Timedelta(minutes=40))}),
    # Top of climb after the landing.
    ("flight_events", {"event_time": ("top-of-climb",
                                      _FIRST + pd.Timedelta(minutes=115))}),
    # Line-up after the take-off.
    ("flight_events", {"event_time": ("line-up",
                                      _FIRST + pd.Timedelta(minutes=13))}),
])
def test_a_flight_whose_milestones_do_not_make_sense_is_no_example(
        explorer_release, table, changes):
    _edit(explorer_release, table, "H1", **changes)
    assert "H1" not in set(data.example_flight(DAY).frame["flight_id"])


def test_a_flight_that_takes_off_twice_is_no_example(explorer_release):
    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    frame = pd.read_parquet(path)
    again = frame[(frame["flight_id"] == "H1") & (frame["type"] == "ATOT")]
    again = again.assign(event_id="H1-again")
    pd.concat([frame, again]).to_parquet(path)
    assert "H1" not in set(data.example_flight(DAY).frame["flight_id"])


def test_airports_carry_names_and_positions(explorer_release):
    a = data.airports_by_departures(DAY).frame.set_index("airport")
    assert a.loc["EGLL", "name"] == "London Heathrow Airport"
    assert a.loc["EGLL", "arrivals"] == 2 and a.loc["EGLL", "departures"] == 1
    assert round(a.loc["EGLL", "lat"], 2) == 51.47


def test_without_an_airports_table_the_counts_survive(
        explorer_release_no_airports):
    assert not data.has_airports()
    a = data.airports_by_departures(DAY).frame.set_index("airport")
    assert a.loc["EGLL", "arrivals"] == 2 and pd.isna(a.loc["EGLL", "lat"])
    r = data.busiest_routes(DAY).frame
    assert len(r) == 4 and r["adep_lat"].isna().all()


def test_routes_are_pairs_of_different_airports(explorer_release):
    r = data.busiest_routes(DAY).frame
    # The training flight (EGBB to EGBB) is not a route.
    assert sorted(zip(r["adep"], r["ades"])) == [
        ("EDDF", "EGLL"), ("EGLL", "KJFK"), ("EKCH", "ENGM"), ("LFPG", "EGLL")]
    assert r["adep_lat"].notna().all()


def test_types_and_operators(explorer_release):
    assert set(data.aircraft_types(DAY).frame["typecode"]) == {
        "A320", "A20N", "B77W", "P28A"}
    assert set(data.operators(DAY).frame["operator"]) == {
        "DLH", "AFR", "SAS", "BAW"}


def test_airborne_time_is_take_off_to_landing(explorer_release):
    t = data.airborne_time_by_type(DAY).frame.set_index("typecode")
    # L1: 8 h seen, 12 min to take-off, landed 8 min before the end.
    assert t.loc["B77W", "median"] == 8 * 60 - 20
    assert t.loc["A320", "flights"] == 2


@pytest.mark.parametrize("type_, minutes", [
    ("entry-deicing_pad", 0),       # on the stand, before off-block
    ("exit-deicing_pad", 13),       # after the take-off
    ("xing-runway-threshold", 113), # after the landing
    ("go-around", 118),             # after the landing
])
def test_an_event_out_of_its_place_rules_out_the_example(
        explorer_release, type_, minutes):
    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    frame = pd.read_parquet(path)
    extra = frame[(frame["flight_id"] == "H1")
                  & (frame["type"] == "first_seen")].assign(
        event_id="H1-extra", type=type_,
        event_time=_FIRST + pd.Timedelta(minutes=minutes))
    pd.concat([frame, extra]).to_parquet(path)
    assert "H1" not in set(data.example_flight(DAY).frame["flight_id"])


def test_a_flight_that_only_crossed_a_de_icing_pad_is_no_example(
        explorer_release):
    """Seconds on the pad is taxiing across it, not de-icing."""
    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    frame = pd.read_parquet(path)
    pad = frame[(frame["flight_id"] == "H1")
                & (frame["type"] == "first_seen")]
    rows = [pad.assign(event_id=f"H1-pad-{t}", type=t,
                       event_time=_FIRST + pd.Timedelta(minutes=m),
                       info='{"osm_aeroway": "deicing_pad", '
                            '"opdi_time_in_use_s": 15}')
            for t, m in (("entry-deicing_pad", 5), ("exit-deicing_pad", 5))]
    pd.concat([frame] + rows).to_parquet(path)
    assert "H1" not in set(data.example_flight(DAY).frame["flight_id"])


@pytest.mark.parametrize("type_", [
    "entry-taxiway",          # ... both before the take-off and after landing
    "line-up", "take-off-roll", "runway-vacated",
    "top-of-climb", "top-of-descent",
])
def test_the_example_has_its_taxi_runway_and_cruise_events(
        explorer_release, type_):
    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    frame = pd.read_parquet(path)
    frame = frame[~((frame["flight_id"] == "H1") & (frame["type"] == type_))]
    frame.to_parquet(path)
    assert "H1" not in set(data.example_flight(DAY).frame["flight_id"])


@pytest.mark.parametrize("minutes", [(3, 9), (114, 117)])
def test_the_example_taxied_at_both_ends(explorer_release, minutes):
    """Without the taxiway events of one end, H1 is no example."""
    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    frame = pd.read_parquet(path)
    times = {_FIRST + pd.Timedelta(minutes=m) for m in minutes}
    gone = ((frame["flight_id"] == "H1")
            & frame["type"].isin(["entry-taxiway", "exit-taxiway"])
            & frame["event_time"].isin(times))
    frame[~gone].to_parquet(path)
    assert "H1" not in set(data.example_flight(DAY).frame["flight_id"])


def test_a_pinned_day_keeps_its_example(explorer_release, monkeypatch):
    monkeypatch.setitem(data.PINNED_EXAMPLES, DAY, "G1")
    assert list(data.example_flight(DAY).frame["flight_id"]) == ["G1"]


def test_continents_come_from_the_icao_code():
    import duckdb
    codes = ["LSZH", "LGRP", "EGLL", "UUEE", "KJFK", "CYUL", "MMMX", "SKBO",
             "FAOR", "OMDB", "YSSY", "UNNT"]
    got = duckdb.sql("SELECT " + ", ".join(
        f"{data.continent(repr(c))} AS c{i}" for i, c in enumerate(codes))
    ).fetchall()[0]
    assert dict(zip(codes, got)) == {
        "LSZH": "Europe", "LGRP": "Europe", "EGLL": "Europe", "UUEE": "Europe",
        "KJFK": "North America", "CYUL": "North America",
        "MMMX": "North America", "SKBO": "South America", "FAOR": "Africa",
        "OMDB": "Asia", "YSSY": "Oceania", "UNNT": "Asia"}


def test_every_other_day_flies_between_continents():
    import datetime as dt
    assert not data.intercontinental(dt.date(2026, 8, 1))
    assert data.intercontinental(dt.date(2026, 8, 8))
    assert not data.intercontinental(dt.date(2026, 8, 9))


def test_a_regional_day_says_whether_it_leaves_its_continent(monkeypatch):
    import datetime as dt
    day = dt.date(2026, 8, 8)
    monkeypatch.setitem(data.EXAMPLE_REGIONS, day, ("Oceania", False))
    assert not data.intercontinental(day)


def test_a_day_with_a_region_takes_its_example_from_there(explorer_release,
                                                          monkeypatch):
    monkeypatch.setitem(data.REGIONS, "Test region", ("ED", "Y"))
    monkeypatch.setitem(data.EXAMPLE_REGIONS, DAY, ("Test region", False))
    r = data.example_flight(DAY)
    assert list(r.frame["flight_id"]) == ["H1"]        # from EDDF
    assert "left(f.adep, 2) = 'ED'" in r.sql


def test_a_day_whose_region_has_no_example_falls_back_to_the_rules(
        explorer_release, monkeypatch):
    monkeypatch.setitem(data.REGIONS, "Test region", ("Y",))
    monkeypatch.setitem(data.EXAMPLE_REGIONS, DAY, ("Test region", False))
    r = data.example_flight(DAY)
    assert list(r.frame["flight_id"]) == ["H1"]
    assert "left(f.adep, 1) = 'Y'" not in r.sql


def test_regions_lie_outside_europe_and_north_america():
    import duckdb
    for name, prefixes in data.REGIONS.items():
        for p in prefixes:
            code = (p + "XXXX")[:4]
            got = duckdb.sql(f"SELECT {data.continent(repr(code))}").fetchall()[0][0]
            assert got not in ("Europe", "North America"), (name, p)
