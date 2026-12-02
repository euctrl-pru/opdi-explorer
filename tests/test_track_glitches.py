"""A drawn track loses its glitches: sudden jumps in position or altitude
that the aircraft cannot have flown."""

import base64
import json

import numpy as np
import pandas as pd

from opdi_explorer import tracks


def _climb(n=60):
    """A climb to the east: 4 s a point, 2,400 ft/min, 300 kt."""
    t = pd.date_range("2026-08-01 08:00", periods=n, freq="4s")
    return pd.DataFrame({
        "event_time": t,
        "lat": np.full(n, 50.0),
        "lon": 8.0 + np.arange(n) * 0.0055,       # about 0.33 NM a point
        "altitude_ft": 1000.0 + np.arange(n) * 160.0,
    })


def test_a_smooth_climb_is_left_alone():
    t = _climb()
    pd.testing.assert_frame_equal(tracks.clean(t), t)


def test_a_position_spike_is_dropped():
    t = _climb()
    t.loc[20, "lat"] = 51.5                       # 90 NM off, for one report
    t.loc[40, ["lat", "lon"]] = [49.9, 9.5]       # and another
    out = tracks.clean(t)
    assert len(out) == len(t) - 2
    assert 20 not in out.index and 40 not in out.index


def test_a_spike_of_three_reports_is_dropped():
    t = _climb()
    t.loc[30:32, "lon"] = 12.0
    assert len(tracks.clean(t)) == len(t) - 3


def test_an_altitude_spike_is_blanked_and_the_position_kept():
    t = _climb()
    t.loc[25, "altitude_ft"] = 37000.0
    t.loc[26, "altitude_ft"] = 0.0
    out = tracks.clean(t)
    assert len(out) == len(t)
    assert out.loc[[25, 26], "altitude_ft"].isna().all()
    assert out["altitude_ft"].notna().sum() == len(t) - 2


def test_a_turn_is_left_alone():
    """A 3-degree-a-second turn at 250 kt: no point is a glitch."""
    n = 90
    heading = np.radians(np.arange(n) * 3 * 4)
    step = 250 / 3600 * 4 / 60                    # degrees of latitude a point
    t = pd.DataFrame({
        "event_time": pd.date_range("2026-08-01 08:00", periods=n, freq="4s"),
        "lat": 50.0 + np.cumsum(np.cos(heading)) * step,
        "lon": 8.0 + np.cumsum(np.sin(heading)) * step / np.cos(np.radians(50)),
        "altitude_ft": np.full(n, 5000.0),
    })
    assert len(tracks.clean(t)) == n


def test_missing_altitudes_and_short_tracks_survive():
    t = _climb(5)
    t.loc[1, "altitude_ft"] = np.nan
    out = tracks.clean(t)
    assert len(out) == 5 and out["altitude_ft"].isna().sum() == 1
    assert tracks.clean(t.iloc[0:0]).empty
    assert tracks.clean(None) is None


def _values(array):
    """A figure's array: a list, or Plotly's base64 `{dtype, bdata}`."""
    if isinstance(array, dict):
        return np.frombuffer(base64.b64decode(array["bdata"]),
                             dtype=array["dtype"])
    return np.asarray(array, dtype=float)


def test_the_pages_draw_the_track_without_its_glitches(explorer_cache):
    from opdi_explorer import cache, config
    from tests.conftest import DAY
    from tests.test_pages import run_step

    saved = cache.load_track(config.CACHE_DIR, DAY, "H1")
    spiked = saved.copy()
    spiked.loc[spiked.index[len(spiked) // 2], "lat"] = 80.0
    cache.save_track(config.CACHE_DIR, DAY, "H1", spiked)
    for step in ("start", "flight"):           # H1 is the example and first
        at = run_step(step)
        assert not at.exception, [e.value for e in at.exception]
        lats = [_values(t["lat"]).max()
                for c in at.get("plotly_chart")
                for t in json.loads(c.proto.spec)["data"]
                if t.get("name") == "OpenSky track" and "lat" in t]
        assert lats and max(lats) < 60


def test_a_position_held_while_no_new_one_came_is_drawn_once():
    """OpenSky repeats the last position until a new one arrives; the line
    then runs straight to the next real report instead of stepping."""
    t = _climb()
    t.loc[11:15, ["lat", "lon", "altitude_ft"]] = t.loc[10, ["lat", "lon",
                                                           "altitude_ft"]].values
    out = tracks.clean(t)
    assert len(out) == len(t) - 5
    assert 10 in out.index and 16 in out.index
