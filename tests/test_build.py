"""The build script saves every answer the steps ask for."""

import pytest

from opdi_explorer import build, cache, config, release
from tests.conftest import DAY


def _showcase_ids(out):
    from opdi_explorer import data

    ids = {}
    for category in data.SHOWCASE:
        frame = cache.load(out, "showcase", (DAY, category), {}).frame
        ids[category] = list(frame["flight_id"])
    return ids


def test_the_build_saves_every_answer_the_steps_ask_for(
        explorer_release, state_vectors, tmp_path):
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    for name, args, kwargs in [
            ("day_numbers", (DAY,), {}),
            ("runway_use", (DAY, "EGLL"), {}),
            ("sample_events", (DAY,), {"type_": "holding-end"}),
            ("sample_events", (DAY,), {"measured": True}),
            ("where", (DAY, "go-around"), {}),
            ("arrival_bearings", (DAY, "EGLL"), {}),
            ("days_trend", (), {})]:
        cache.load(out, name, args, kwargs)
    assert cache.manifest(out)["has_airports"] is True


def test_the_showcase_is_capped_and_spread(explorer_release, state_vectors,
                                           tmp_path, monkeypatch):
    monkeypatch.setattr(build, "MAX_SHOWCASE_FLIGHTS", 2)
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    ids = _showcase_ids(out)
    flat = [f for fs in ids.values() for f in fs]
    assert len(set(flat)) == 2
    assert sum(1 for fs in ids.values() if fs) >= 2


def test_showcase_flights_have_events_and_tracks(explorer_release,
                                                 state_vectors, tmp_path):
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    flights = {f for fs in _showcase_ids(out).values() for f in fs}
    assert flights
    for fid in flights:
        cache.load(out, "flight_events", (DAY, fid), {})
        assert cache.load_track(out, DAY, fid) is not None


def test_a_rebuild_leaves_no_stale_day(explorer_release, state_vectors,
                                       tmp_path):
    out = tmp_path / "cache"
    (out / "2020-01-01").mkdir(parents=True)
    (out / "2020-01-01" / "x").write_text("old")
    build.run(out, log=lambda *_: None)
    assert not (out / "2020-01-01").exists()
    assert cache.exists(out)


def test_no_release_location_is_saved(explorer_release, state_vectors,
                                      tmp_path):
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    leaked = [p for p in out.rglob("*") if p.is_file()
              and str(explorer_release).encode() in p.read_bytes()]
    assert not leaked


def test_an_unreadable_release_raises_with_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RELEASE", str(tmp_path / "nothing"))
    monkeypatch.setitem(release._catalogue, "key", None)
    with pytest.raises(RuntimeError):
        build.run(tmp_path / "cache", log=lambda *_: None)
    assert not (tmp_path / "cache").exists()


def test_the_ring_picker_answer_is_saved_without_the_40nm_type(
        explorer_release, state_vectors, tmp_path):
    """The Distance rings chart always asks for `xing-40nm` airports, also on
    a day that has only another ring."""
    import pandas as pd

    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    events = pd.read_parquet(path)
    events["type"] = events["type"].replace("xing-40nm", "xing-50nm")
    events.to_parquet(path)
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    assert cache.load(out, "top_airports_for", (DAY, "xing-40nm"), {}).frame.empty


def test_a_failed_read_is_tried_again(explorer_release, state_vectors,
                                      tmp_path, monkeypatch):
    import duckdb

    from opdi_explorer import data

    real, calls = data.day_numbers, []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise duckdb.IOException("Could not resolve hostname")
        return real(*args, **kwargs)

    monkeypatch.setattr(data, "day_numbers", flaky)
    monkeypatch.setattr(build, "_sleep", lambda s: None)
    build.run(tmp_path / "cache", log=lambda *_: None)
    assert len(calls) == 2
    assert cache.exists(tmp_path / "cache")


def test_a_build_that_fails_can_be_resumed(explorer_release, state_vectors,
                                           tmp_path, monkeypatch):
    out = tmp_path / "cache"
    real = cache.write_manifest

    def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(cache, "write_manifest", broken)
    with pytest.raises(OSError):
        build.run(out, log=lambda *_: None)
    monkeypatch.setattr(cache, "write_manifest", real)

    days_built = []
    real_day = build.day
    monkeypatch.setattr(build, "day", lambda *a: days_built.append(a) or
                        real_day(*a))
    build.run(out, log=lambda *_: None, resume=True)
    assert days_built == []                 # the finished day was kept
    assert cache.exists(out)
    cache.load(out, "day_numbers", (DAY,), {})


def test_a_flight_in_several_categories_is_fetched_once(
        explorer_release, state_vectors, tmp_path, monkeypatch):
    from opdi_explorer import tracks

    real, fetched = tracks.fetch, []
    monkeypatch.setattr(tracks, "fetch", lambda icao24, *a, **k:
                        fetched.append(icao24) or real(icao24, *a, **k))
    build.run(tmp_path / "cache", log=lambda *_: None)
    assert fetched and len(fetched) == len(set(fetched))


def _built_then_failed(out, monkeypatch):
    """A build whose day finished but which stopped before the swap."""
    real = cache.write_manifest
    monkeypatch.setattr(cache, "write_manifest",
                        lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        build.run(out, log=lambda *_: None)
    monkeypatch.setattr(cache, "write_manifest", real)


def test_a_kept_day_can_have_its_flights_picked_again(
        explorer_release, state_vectors, tmp_path, monkeypatch):
    """Picked again under the current rule; the day's other answers and the
    tracks of flights still picked are kept, the others' tracks removed."""
    from opdi_explorer import data, tracks

    out = tmp_path / "cache"
    _built_then_failed(out, monkeypatch)
    tmp = out.with_name("cache.tmp")
    before = set(cache.load(tmp, "showcase", (DAY, "Go-around"),
                            {}).frame["flight_id"])
    assert "G1" in before
    gone = cache._track_path(tmp, DAY, "G1")
    assert gone.exists()

    # G1 no longer qualifies: it lost its in-block time.
    import pandas as pd
    path = (explorer_release / "published" / "flight_list"
            / "flight_list_20260428.parquet")
    fl = pd.read_parquet(path)
    fl.loc[fl["flight_id"] == "G1", "aibt"] = pd.NaT
    fl.to_parquet(path)

    days_built, fetched = [], []
    real_day, real_fetch = build.day, tracks.fetch
    monkeypatch.setattr(build, "day", lambda *a: days_built.append(a) or
                        real_day(*a))
    monkeypatch.setattr(tracks, "fetch", lambda icao24, *a, **k:
                        fetched.append(icao24) or real_fetch(icao24, *a, **k))
    build.run(out, log=lambda *_: None, resume=True, reselect=True)

    assert days_built == []                          # the day was kept
    picked = {f for c in data.SHOWCASE for f in
              cache.load(out, "showcase", (DAY, c), {}).frame["flight_id"]}
    assert "G1" not in picked and picked
    assert not cache._track_path(out, DAY, "G1").exists()
    assert fetched == []                 # the rest were saved already
    for fid in picked:
        assert cache.load_track(out, DAY, fid) is not None
    example = set(cache.load(out, "example_flight", (DAY,),
                             {}).frame["flight_id"])
    assert cache.manifest(out)["tracks"] == len(picked | example)


def test_the_example_flight_has_its_events_and_track(
        explorer_release, state_vectors, tmp_path):
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    example = cache.load(out, "example_flight", (DAY,), {}).frame
    fid = example.iloc[0]["flight_id"]
    cache.load(out, "flight_events", (DAY, fid), {})
    assert cache.load_track(out, DAY, fid) is not None


def test_picking_the_flights_again_keeps_the_example_track(
        explorer_release, state_vectors, tmp_path, monkeypatch):
    from opdi_explorer import data

    out = tmp_path / "cache"
    _built_then_failed(out, monkeypatch)
    tmp = out.with_name("cache.tmp")
    # No showcase flight at all: only the example's track is left.
    import pandas as pd

    none = pd.DataFrame(columns=["flight_id", "icao24", "first_seen",
                                 "last_seen"])
    monkeypatch.setattr(data, "showcase",
                        lambda *a, **k: data.Result(none, ""))
    build.pick_flights(tmp, DAY, lambda *_: None)
    fid = cache.load(tmp, "example_flight", (DAY,), {}).frame.iloc[0]["flight_id"]
    assert cache._track_path(tmp, DAY, fid).exists()


def _flight_events_saved(out):
    import json

    entries = json.loads((out / f"{DAY:%Y-%m-%d}" / "sql.json").read_text())
    return {e["args"][1] for e in entries.values()
            if e["name"] == "flight_events"}


def test_named_answers_can_be_refreshed_in_place(
        explorer_release, state_vectors, tmp_path, monkeypatch):
    import json

    import pandas as pd

    from opdi_explorer import data

    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    before = cache.load(out, "day_numbers", (DAY,), {}).frame
    marker = pd.DataFrame({"lat": [1.0], "lon": [2.0]})
    monkeypatch.setattr(data, "where",
                        lambda day, t, n=0: data.Result(marker, "new"))
    build.refresh(out, ["where"], log=lambda *_: None)

    assert cache.load(out, "where", (DAY, "go-around"), {}).sql == "new"
    assert cache.load(out, "day_numbers", (DAY,), {}).frame.equals(before)
    everything = sum(len(json.loads(f.read_text()))
                     for f in out.glob("*/sql.json"))  # the day and "all"
    assert cache.manifest(out)["answers"] == everything
    assert not out.with_name("cache.tmp").exists()


def test_a_refreshed_example_brings_its_events_and_track_and_drops_the_old(
        explorer_release, state_vectors, tmp_path, monkeypatch):
    from opdi_explorer import data

    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    assert "H1" in _flight_events_saved(out)
    # X1 is in no showcase category: as the old example, its events go.
    monkeypatch.setattr(data, "example_flight", lambda day: data.run(
        "SELECT * FROM {flight_list} WHERE flight_id = 'X1'", day))
    build.refresh(out, ["example_flight"], log=lambda *_: None)
    assert "X1" in _flight_events_saved(out)

    monkeypatch.setattr(data, "example_flight", lambda day: data.run(
        "SELECT * FROM {flight_list} WHERE flight_id = 'G1'", day))
    build.refresh(out, ["example_flight"], log=lambda *_: None)
    saved = _flight_events_saved(out)
    assert "G1" in saved and "X1" not in saved
    assert "H1" in saved                          # still a showcase flight
    assert cache.load_track(out, DAY, "G1") is not None
    assert cache.manifest(out)["tracks"] == sum(
        1 for _ in out.rglob("tracks/*.parquet"))


def test_a_refresh_can_be_kept_to_some_days(
        explorer_release, state_vectors, tmp_path, monkeypatch):
    import datetime as dt

    from opdi_explorer import data

    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    monkeypatch.setattr(data, "example_flight", lambda day: data.run(
        "SELECT * FROM {flight_list} WHERE flight_id = 'X1'", day))
    build.refresh(out, ["example_flight"], log=lambda *_: None,
                  days=[DAY + dt.timedelta(days=1)])
    assert "X1" not in _flight_events_saved(out)
    build.refresh(out, ["example_flight"], log=lambda *_: None, days=[DAY])
    assert "X1" in _flight_events_saved(out)


def test_refreshing_an_unknown_answer_is_refused(explorer_release,
                                                 state_vectors, tmp_path):
    out = tmp_path / "cache"
    build.run(out, log=lambda *_: None)
    with pytest.raises(ValueError):
        build.refresh(out, ["no_such_answer"], log=lambda *_: None)


def _candidates(*ids):
    import pandas as pd
    t0 = pd.Timestamp("2026-08-03 07:00")
    return pd.DataFrame([dict(flight_id=i, icao24=f"a{n}", first_seen=t0,
                              last_seen=t0 + pd.Timedelta(hours=2),
                              aobt=t0, atot=t0, aldt=t0, aibt=t0)
                         for n, i in enumerate(ids)])


def _choose(tmp_path, monkeypatch, frame, problems, gaps=None, day=None,
            ground=None):
    import datetime as dt
    import pandas as pd
    from opdi_explorer import data, tracks
    day = day or dt.date(2026, 8, 3)
    monkeypatch.setattr(config, "TRACKS", "somewhere")
    monkeypatch.setattr(tracks, "fetch", lambda icao24, *a, **k:
                        pd.DataFrame({"icao24": [icao24]}))
    monkeypatch.setattr(tracks, "thin", lambda f: f)
    by_icao = dict(zip(frame["icao24"], frame["flight_id"]))
    monkeypatch.setattr(tracks, "demo_problems", lambda track, row, **k:
                        list(problems[by_icao[track["icao24"].iloc[0]]]))
    monkeypatch.setattr(tracks, "longest_air_gap_s", lambda track, row:
                        (gaps or {}).get(by_icao[track["icao24"].iloc[0]], 0.0))
    monkeypatch.setattr(tracks, "longest_ground_gap_s", lambda track, row:
                        (ground or {}).get(by_icao[track["icao24"].iloc[0]], 0.0))
    saved = []
    monkeypatch.setattr(cache, "save_track", lambda root, when, fid, track:
                        saved.append(fid))
    result = data.Result(frame, "SELECT 1")
    chosen = build._choose_example(tmp_path, day, result, lambda *a: None)
    return list(chosen.frame["flight_id"]), saved


def test_the_example_is_the_first_candidate_whose_track_makes_a_good_demo(
        tmp_path, monkeypatch):
    ids, saved = _choose(tmp_path, monkeypatch, _candidates("A", "B", "C"),
                         {"A": ["taxi-out: a gap of 300 s"], "B": [], "C": []})
    assert ids == ["B"] and saved == ["B"]


def test_with_no_good_track_the_example_has_the_fewest_problems(
        tmp_path, monkeypatch):
    ids, saved = _choose(tmp_path, monkeypatch, _candidates("A", "B"),
                         {"A": ["no track", "x"], "B": ["taxi-in: a gap of 100 s"]})
    assert ids == ["B"] and saved == ["B"]


def test_between_continents_the_shortest_gap_in_the_air_is_preferred(
        tmp_path, monkeypatch):
    import datetime as dt
    ids, _ = _choose(tmp_path, monkeypatch, _candidates("A", "B", "C"),
                     {"A": [], "B": [], "C": []},
                     gaps={"A": 4 * 3600, "B": 3 * 3600, "C": 5 * 3600},
                     day=dt.date(2026, 8, 8))
    assert ids == ["B"]
    ids, _ = _choose(tmp_path, monkeypatch, _candidates("A", "B"),
                     {"A": [], "B": []}, gaps={"A": 3600, "B": 60},
                     day=dt.date(2026, 8, 8))
    assert ids == ["A"]                   # under two hours: the first will do


def test_a_pinned_example_is_kept_as_it_is(tmp_path, monkeypatch):
    import datetime as dt
    from opdi_explorer import data
    monkeypatch.setitem(data.PINNED_EXAMPLES, dt.date(2026, 8, 3), "A")
    ids, saved = _choose(tmp_path, monkeypatch, _candidates("A"), {"A": ["no track"]})
    assert ids == ["A"]


def test_between_continents_a_longer_gap_on_the_ground_is_allowed(
        tmp_path, monkeypatch):
    import datetime as dt
    from opdi_explorer import tracks
    allowed = []
    real = tracks.demo_problems
    _choose(tmp_path, monkeypatch, _candidates("A"), {"A": []},
            day=dt.date(2026, 8, 8))
    monkeypatch.setattr(tracks, "demo_problems", lambda track, row, **k:
                        allowed.append(k.get("max_ground_gap_s")) or [])
    build._choose_example(tmp_path, dt.date(2026, 8, 8),
                          __import__("opdi_explorer").data.Result(
                              _candidates("A"), ""), lambda *a: None)
    assert allowed == [build.EXAMPLE_OCEAN_GROUND_GAP_S]


def test_with_no_good_track_a_tie_goes_to_the_shortest_gap_on_the_ground(
        tmp_path, monkeypatch):
    ids, _ = _choose(tmp_path, monkeypatch, _candidates("A", "B", "C"),
                     {"A": ["gap"], "B": ["gap"], "C": ["gap"]},
                     ground={"A": 316.0, "B": 105.0, "C": 96.0})
    assert ids == ["C"]
