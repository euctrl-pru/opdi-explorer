"""The on-disk layout of saved answers."""

import datetime as dt

import pandas as pd
import pytest

from opdi_explorer import cache
from opdi_explorer.data import Result

DAY = dt.date(2026, 4, 28)
DAY2 = dt.date(2026, 4, 29)


def _frame():
    return pd.DataFrame({"airport": ["EGLL", "EDDF"], "movements": [3, 1]})


def test_a_saved_answer_loads_back_equal(tmp_path):
    cache.save(tmp_path, "runway_use", (DAY, "EGLL"), {},
               Result(_frame(), "SELECT 1"))
    got = cache.load(tmp_path, "runway_use", (DAY, "EGLL"), {})
    pd.testing.assert_frame_equal(got.frame, _frame(), check_dtype=False)
    assert got.sql == "SELECT 1"


def test_the_key_ignores_the_day_and_kwarg_order():
    a = cache.key("x", (DAY, "a"), {"n": 1, "m": 2})
    assert a == cache.key("x", (DAY2, "a"), {"m": 2, "n": 1})
    assert a != cache.key("x", (DAY, "b"), {"n": 1, "m": 2})


def test_unsafe_argument_text_is_fine(tmp_path):
    args = (DAY, "a/b c é")
    cache.save(tmp_path, "where", args, {}, Result(_frame(), "q"))
    assert cache.load(tmp_path, "where", args, {}).sql == "q"


def test_a_missing_answer_raises_missing(tmp_path):
    with pytest.raises(cache.Missing):
        cache.load(tmp_path, "day_numbers", (DAY,), {})


def test_an_answer_without_a_day_goes_to_all(tmp_path):
    assert cache.folder(()) == "all"
    cache.save(tmp_path, "days_trend", (), {}, Result(_frame(), "q"))
    assert any((tmp_path / "all").glob("days_trend__*.parquet"))


def test_a_track_round_trips_and_absent_is_none(tmp_path):
    track = pd.DataFrame({"lat": [1.0, 2.0], "lon": [3.0, 4.0]})
    cache.save_track(tmp_path, DAY, "F/1", track)
    pd.testing.assert_frame_equal(cache.load_track(tmp_path, DAY, "F/1"),
                                  track)
    assert cache.load_track(tmp_path, DAY, "other") is None


def test_the_manifest_round_trips_and_marks_the_cache(tmp_path):
    assert cache.manifest(tmp_path) == {}
    assert not cache.exists(tmp_path)
    cache.write_manifest(tmp_path, {"days": 1})
    assert cache.manifest(tmp_path) == {"days": 1}
    assert cache.exists(tmp_path)
