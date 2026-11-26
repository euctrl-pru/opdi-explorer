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
