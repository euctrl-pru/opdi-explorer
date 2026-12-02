"""Every event drawn on a map or a chart says, on hover, what it measured."""

import pandas as pd

from opdi_explorer import charts, details


def _event(type_, info, **more):
    row = {"type": type_, "info": info,
           "event_time": pd.Timestamp("2026-04-28 08:12:00"),
           "altitude_ft": 3000.0, "distance_flown_nm": 60.0,
           "time_passed_s": 720.0}
    row.update(more)
    return pd.Series(row)


def test_a_runway_event_names_its_runway_and_airport():
    e = _event("ATOT", '{"runway": "25R", "apt_icao": "EDDF"}')
    assert details.measures(e) == "runway 25R at EDDF"


def test_an_area_event_names_the_area_and_airport():
    e = _event("entry-taxiway", '{"osm_aeroway": "taxiway", "osm_ref": "N", '
                                '"osm_airport": "EDDF"}')
    assert details.measures(e) == "taxiway N at EDDF"


def test_a_ring_crossing_says_which_way_and_where():
    e = _event("xing-40nm", '{"apt_icao": "EGLL", "direction": "inbound", '
                            '"bearing": 95.0}')
    assert details.measures(e) == "inbound, 95° from EGLL"


def test_the_hover_has_the_altitude_and_how_far_into_the_flight():
    lines = details.hover(_event("ATOT", '{"runway": "25R"}'))
    assert "runway 25R" in lines
    assert "3,000 ft" in lines
    assert "60 NM flown" in lines and "0:12 after first seen" in lines


def test_the_hover_leaves_out_what_the_event_does_not_have():
    lines = details.hover(_event("AOBT", "", altitude_ft=None,
                                 distance_flown_nm=None, time_passed_s=None))
    assert "ft" not in lines and "NM" not in lines and "None" not in lines


def test_the_hover_names_the_flight_when_the_row_has_it():
    lines = details.hover(_event("go-around", "{}", flt_id="AFR100",
                                 adep="LFPG", ades="EGLL"))
    assert "AFR100 LFPG → EGLL" in lines


def test_the_flight_map_hover_carries_the_details(explorer_release):
    from opdi_explorer import data
    from tests.conftest import DAY

    ev = data.flight_events(DAY, "H1").frame
    fig = charts.flight_map(None, ev)
    hovers = " ".join(str(c) for t in fig.data if t.customdata is not None
                      for row in t.customdata for c in row)
    assert "runway 25R at EDDF" in hovers and "NM flown" in hovers


def test_the_where_map_hover_names_the_flight():
    frame = pd.DataFrame({"lat": [51.0], "lon": [0.0], "type": ["ATOT"],
                          "event_time": [pd.Timestamp("2026-04-28 08:12")],
                          "altitude_ft": [380.0], "flt_id": ["DLH900"],
                          "adep": ["EDDF"], "ades": ["EGLL"],
                          "info": ['{"runway": "25R"}']})
    fig = charts.point_map(frame, name="ATOT")
    assert "DLH900 EDDF → EGLL" in " ".join(
        str(c) for row in fig.data[0].customdata for c in row)


def test_every_answer_drawn_as_events_carries_what_the_hover_needs(
        explorer_release):
    from opdi_explorer import data
    from tests.conftest import DAY

    for answer in (data.where(DAY, "ATOT"), data.track_limits(DAY),
                   data.holding_stats(DAY), data.pms_leg_vs_direct(DAY)):
        assert set(data.EVENT_HOVER_COLUMNS) <= set(answer.frame.columns)
        assert not answer.frame.empty


def test_one_minute_is_one_minute():
    e = _event("entry-deicing_pad", '{"opdi_time_in_use_s": 60}')
    assert details.measures(e) == "1 minute on the pad"


# -- block times: their own colour, placed, and on top ------------------------

def _h1(explorer_release):
    from opdi_explorer import data
    from tests.conftest import DAY

    return data.flight_events(DAY, "H1").frame


def _track(events):
    """A track through H1's events, one point a minute."""
    times = pd.date_range(events["event_time"].min(),
                          events["event_time"].max(), freq="1min")
    n = len(times)
    return pd.DataFrame({"event_time": times,
                         "lat": [50.0 + i / n for i in range(n)],
                         "lon": [8.5 - 9 * i / n for i in range(n)],
                         "altitude_ft": [400.0] * n})


def test_block_times_have_a_colour_of_their_own():
    from opdi_explorer import style

    assert style.colour_of("AOBT") == style.colour_of("AIBT")
    assert style.colour_of("AOBT") != style.colour_of("entry-taxiway")
    assert style.colour_of("AOBT") != style.colour_of("ATOT")


def test_block_times_are_drawn_last_on_the_map_and_the_charts(
        explorer_release):
    ev = _h1(explorer_release)
    track = _track(ev)
    for fig in (charts.flight_map(track, ev), charts.flight_profile(track, ev),
                charts.event_timeline(ev), charts.flight_map(None, ev)):
        assert fig.data[-1].name == "Block times"
        last = fig.data[-1]
        points = last.lat if hasattr(last, "lat") else last.x
        assert len(points) == 2                            # AOBT and AIBT


def test_block_times_are_placed_where_the_aircraft_was(explorer_release):
    ev = _h1(explorer_release)
    track = _track(ev)
    blocks = charts.flight_map(track, ev).data[-1]
    aobt = ev[ev["type"] == "AOBT"]["event_time"].iloc[0]
    at = track.iloc[(track["event_time"] - aobt).abs().argmin()]
    assert abs(blocks.lat[0] - at["lat"]) < 0.02
    hovers = " ".join(str(c) for row in blocks.customdata for c in row)
    assert "where the aircraft was" in hovers
