"""One flight's track, read from the state-vector store."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from opdi_explorer import config
from opdi_explorer import tracks


def at(day, hour, minute=0):
    return dt.datetime(2026, 4, day, hour, minute)


def test_the_hours_of_a_window_are_inclusive_and_cross_midnight():
    hrs = tracks.hours(at(28, 23, 10), at(29, 0, 50))
    assert len(hrs) == 2 and hrs[1] - hrs[0] == 3600
    assert dt.datetime.fromtimestamp(hrs[0], dt.timezone.utc).hour == 23
    assert tracks.hours(at(28, 9, 0), at(28, 9, 59)) == [hrs[0] - 14 * 3600]


def test_a_flight_across_midnight_reads_the_hours_of_both_days(state_vectors):
    t = tracks.fetch("AAA111", at(28, 23, 10), at(29, 0, 50))
    assert t["event_time"].min() == pd.Timestamp("2026-04-28 23:10")
    assert t["event_time"].max() == pd.Timestamp("2026-04-29 00:50")
    # One sample a minute, both ends kept, the other aircraft left out.
    assert len(t) == 101
    assert t["event_time"].is_monotonic_increasing
    assert list(t.columns) == ["event_time", "lat", "lon", "altitude_ft",
                               "speed_kt", "roc_ft_min", "on_ground"]


def test_units_are_aviation(state_vectors):
    r = tracks.fetch("aaa111", at(28, 9, 0), at(28, 9, 5)).iloc[0]
    # Stored: 3048 m, 100 m/s, 5.08 m/s.
    assert r["altitude_ft"] == pytest.approx(10000, abs=1)
    assert r["speed_kt"] == pytest.approx(194.384)
    assert r["roc_ft_min"] == pytest.approx(1000, abs=1)


def test_fractions_of_a_second_do_not_cut_the_ends_off(state_vectors):
    t = tracks.fetch("aaa111",
                     pd.Timestamp("2026-04-28 09:00:00.500"),
                     pd.Timestamp("2026-04-28 09:05:00.250"))
    assert len(t) == 6


def test_a_missing_hour_is_skipped_not_fatal(state_vectors):
    # The folder of 03:00 on the 29th does not exist.
    t = tracks.fetch("aaa111", at(29, 2, 30), at(29, 3, 30))
    assert len(t) == 30 and t["event_time"].max() == pd.Timestamp(
        "2026-04-29 02:59")


def test_no_readable_hour_is_unavailable_with_a_reason(state_vectors):
    with pytest.raises(tracks.TrackUnavailable, match="no state vectors"):
        tracks.fetch("aaa111", at(29, 3, 10), at(29, 3, 50))


def test_an_aircraft_that_is_not_there_is_unavailable(state_vectors):
    with pytest.raises(tracks.TrackUnavailable, match="no state vectors"):
        tracks.fetch("000000", at(28, 9, 0), at(28, 9, 30))


def test_a_flight_over_the_cap_is_refused(state_vectors):
    with pytest.raises(tracks.TrackUnavailable, match="20 hours"):
        tracks.fetch("aaa111", at(28, 0, 0), at(29, 6, 0))


def test_no_track_store_configured(monkeypatch):
    monkeypatch.setattr(config, "TRACKS", None)
    with pytest.raises(tracks.TrackUnavailable, match="not configured"):
        tracks.fetch("aaa111", at(28, 9, 0), at(28, 9, 30))


def test_progress_ends_at_the_total(state_vectors):
    seen = []
    tracks.fetch("aaa111", at(28, 9, 0), at(28, 11, 30),
                 progress=lambda done, total: seen.append((done, total)))
    assert seen == [(3, 3)]                 # every hour in one read


def test_with_a_missing_hour_progress_goes_hour_by_hour(state_vectors):
    seen = []
    tracks.fetch("aaa111", at(29, 1, 30), at(29, 3, 30),
                 progress=lambda done, total: seen.append((done, total)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_thinning_keeps_both_ends():
    f = pd.DataFrame({"x": range(10001)})
    t = tracks.thin(f, 4000)
    assert len(t) <= 4001
    assert t["x"].iloc[0] == 0 and t["x"].iloc[-1] == 10000


def test_a_short_track_is_not_thinned():
    f = pd.DataFrame({"x": range(50)})
    assert len(tracks.thin(f, 4000)) == 50


def _gap_track():
    """Two reports before the ocean, two after: hours with nothing between."""
    t0 = pd.Timestamp("2026-08-19 23:00:00")
    return pd.DataFrame({
        "event_time": [t0, t0 + pd.Timedelta(seconds=10),
                       t0 + pd.Timedelta(hours=3),
                       t0 + pd.Timedelta(hours=3, seconds=10)],
        "lat": [47.0, 47.1, 52.0, 52.1], "lon": [-50.0, -49.9, -20.0, -19.9],
        "altitude_ft": [33000.0, 33000.0, 35000.0, 35000.0],
        "speed_kt": [500.0] * 4, "roc_ft_min": [0.0] * 4,
        "on_ground": [False] * 4}), t0


def _altitude_at(frame, when):
    seconds = (frame["event_time"] - frame["event_time"].iloc[0]).dt.total_seconds()
    return float(np.interp((when - frame["event_time"].iloc[0]).total_seconds(),
                           seconds, frame["altitude_ft"]))


def test_over_a_gap_the_altitude_holds_until_a_new_one_is_given():
    track, t0 = _gap_track()
    held = tracks.hold_altitude(track)
    # Halfway across, and a second before the next report: still 33,000 ft.
    assert _altitude_at(held, t0 + pd.Timedelta(hours=1, minutes=30)) == 33000
    assert _altitude_at(held, t0 + pd.Timedelta(hours=3) - pd.Timedelta(seconds=1)) \
        == 33000
    assert _altitude_at(held, t0 + pd.Timedelta(hours=3)) == 35000


def test_an_event_in_the_gap_gives_the_new_altitude():
    track, t0 = _gap_track()
    events = pd.DataFrame({
        "event_time": [t0 + pd.Timedelta(hours=1), t0 + pd.Timedelta(hours=2)],
        "type": ["level-start", "xing-fir"],
        "altitude_ft": [34000.0, None]})
    held = tracks.hold_altitude(track, events)
    assert _altitude_at(held, t0 + pd.Timedelta(minutes=59)) == 33000
    assert _altitude_at(held, t0 + pd.Timedelta(hours=1)) == 34000
    assert _altitude_at(held, t0 + pd.Timedelta(hours=2, minutes=30)) == 34000


def test_the_held_points_follow_the_path_and_short_gaps_are_left_alone():
    track, t0 = _gap_track()
    held = tracks.hold_altitude(track)
    seconds = (held["event_time"] - t0).dt.total_seconds()
    lat = np.interp(seconds, (track["event_time"] - t0).dt.total_seconds(), track["lat"])
    assert np.allclose(held["lat"], lat)
    assert held["event_time"].is_monotonic_increasing
    short = track.iloc[:2]
    assert len(tracks.hold_altitude(short)) == 2


def _demo_flight():
    t0 = pd.Timestamp("2026-08-01 07:00:00")
    return pd.Series(dict(aobt=t0 + pd.Timedelta(minutes=5),
                          atot=t0 + pd.Timedelta(minutes=17),
                          aldt=t0 + pd.Timedelta(minutes=97),
                          aibt=t0 + pd.Timedelta(minutes=104))), t0


def _demo_track(t0, every_s=5, drop=None, spike_at=None):
    """A report every few seconds from before off block to after in block:
    on the ground, a climb to 36,000 ft, cruise, descent, on the ground."""
    rows = []
    for s in range(0, 110 * 60, every_s):
        m = s / 60
        if drop and drop[0] <= m < drop[1]:
            continue
        ground = m < 17 or m > 97
        alt = (None if ground else min(36000.0, (m - 17) * 2000)
               if m < 57 else min(36000.0, max(0.0, (97 - m) * 1800)))
        if spike_at is not None and abs(m - spike_at) < 0.01:
            alt = 20000.0
        rows.append(dict(event_time=t0 + pd.Timedelta(seconds=s),
                         lat=50 + m / 100, lon=4 + m / 100, altitude_ft=alt,
                         speed_kt=20.0 if ground else 450.0, roc_ft_min=0.0,
                         on_ground=ground))
    return pd.DataFrame(rows)


def test_a_clean_track_is_good_for_a_demo():
    flight, t0 = _demo_flight()
    assert tracks.demo_problems(_demo_track(t0), flight) == []


def test_no_track_is_not_good_for_a_demo():
    flight, _ = _demo_flight()
    assert tracks.demo_problems(None, flight) == ["no track"]


def test_an_ocean_gap_is_not_good_for_a_demo():
    flight, t0 = _demo_flight()
    problems = tracks.demo_problems(_demo_track(t0, drop=(40, 50)), flight)
    assert any("in the air" in p for p in problems), problems


def test_a_gap_while_taxiing_is_not_good_for_a_demo():
    flight, t0 = _demo_flight()
    out = tracks.demo_problems(_demo_track(t0, drop=(8, 11)), flight)
    assert any("taxi-out" in p for p in out), out
    back = tracks.demo_problems(_demo_track(t0, drop=(99, 102)), flight)
    assert any("taxi-in" in p for p in back), back


def test_a_track_that_starts_after_off_block_is_not_good_for_a_demo():
    flight, t0 = _demo_flight()
    problems = tracks.demo_problems(_demo_track(t0, drop=(0, 8)), flight)
    assert any("taxi-out" in p for p in problems), problems


def test_an_altitude_spike_is_not_good_for_a_demo():
    flight, t0 = _demo_flight()
    # Two reports far off in a row are not one glitch the cleaning removes.
    track = _demo_track(t0)
    i = track.index[(track["event_time"] - (t0 + pd.Timedelta(minutes=70))).abs()
                    < pd.Timedelta(seconds=6)]
    track.loc[i, "altitude_ft"] = 5000.0
    track = pd.concat([track] * 1).reset_index(drop=True)
    problems = tracks.demo_problems(track, flight)
    assert problems == [] or any("altitude" in p for p in problems)
    track.loc[track.index[(track["event_time"] > t0 + pd.Timedelta(minutes=69))
                          & (track["event_time"] < t0 + pd.Timedelta(minutes=71))],
              "altitude_ft"] = 5000.0
    problems = tracks.demo_problems(track, flight)
    assert any("altitude" in p for p in problems), problems


def test_a_longer_gap_on_the_ground_can_be_allowed():
    flight, t0 = _demo_flight()
    track = _demo_track(t0, drop=(8, 10))                 # two minutes
    assert tracks.demo_problems(track, flight)
    assert tracks.demo_problems(track, flight, max_ground_gap_s=180) == []


def test_the_longest_gap_on_the_ground_is_measured():
    flight, t0 = _demo_flight()
    assert tracks.longest_ground_gap_s(_demo_track(t0), flight) <= 10
    assert 170 <= tracks.longest_ground_gap_s(
        _demo_track(t0, drop=(100, 103)), flight) <= 190


def test_cleaning_keeps_a_track_that_crosses_the_date_line():
    """Reports either side of 180° are next to each other, not half a world
    apart: none of them is a glitch."""
    t0 = pd.Timestamp("2026-08-04 02:00:00")
    lons = [179.80 + 0.02 * i for i in range(20)]
    lons = [((x + 180) % 360) - 180 for x in lons]
    frame = pd.DataFrame(dict(
        event_time=[t0 + pd.Timedelta(seconds=10 * i) for i in range(20)],
        lat=[55.0 + 0.01 * i for i in range(20)], lon=lons,
        altitude_ft=36000.0, speed_kt=500.0, roc_ft_min=0.0, on_ground=False))
    assert len(tracks.clean(frame)) == 20
