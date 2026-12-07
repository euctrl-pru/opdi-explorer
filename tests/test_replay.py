"""The flight replay on the Start page: its data and its page."""
import pandas as pd

from opdi_explorer import replay

T0 = pd.Timestamp("2026-08-01 16:00:00")


def _track():
    rows = []
    for i in range(0, 61):  # one point a minute, an hour
        on_ground = i < 5 or i > 55
        alt = 0 if on_ground else min(35000, (i - 5) * 2500) if i < 30 else max(0, (55 - i) * 1400)
        rows.append(dict(event_time=T0 + pd.Timedelta(minutes=i), lat=47.0 - i * 0.1,
                         lon=8.5 - i * 0.1, altitude_ft=None if on_ground else alt,
                         speed_kt=0 if on_ground else 400, roc_ft_min=0, on_ground=on_ground))
    return pd.DataFrame(rows)


def _events():
    def e(minute, type_, lat=None, lon=None, alt=None, info=None):
        return dict(event_id=minute, type=type_, event_time=T0 + pd.Timedelta(minutes=minute),
                    lat=lat, lon=lon, altitude_ft=alt, info=info)
    return pd.DataFrame([
        e(1, "AOBT"),
        e(2, "entry-taxiway", 46.8, 8.3),
        e(5, "ATOT", 46.5, 8.0),
        e(20, "top-of-climb", 45.0, 6.5, 35000),
        e(40, "top-of-descent", 43.0, 4.5, 35000),
        e(56, "ALDT", 41.4, 2.9),
        e(59, "AIBT"),
    ])


FLIGHT = pd.Series(dict(flight_id="abc_1", flt_id="SWR36K ", adep="LSZH", ades="LPPT",
                        typecode="BCS3", icao_operator="SWR"))


def test_flight_data_times_are_seconds_from_the_first_track_point():
    d = replay.flight_data(FLIGHT, _track(), _events())
    assert d["track"]["t"][0] == 0 and d["track"]["t"][-1] == 3600
    assert len(d["track"]["t"]) == len(d["track"]["lat"]) == len(d["track"]["alt"])


def test_ground_altitude_is_zero_not_missing():
    d = replay.flight_data(FLIGHT, _track(), _events())
    assert d["track"]["alt"][0] == 0 and None not in d["track"]["alt"]


def test_events_without_position_are_placed_on_the_track():
    d = replay.flight_data(FLIGHT, _track(), _events())
    aobt = next(e for e in d["events"] if e["type"] == "AOBT")
    assert aobt["t"] == 60
    assert abs(aobt["lat"] - 46.9) < 1e-6 and abs(aobt["lon"] - 8.4) < 1e-6


def test_milestones_get_a_card_and_taxiways_do_not():
    events = {e["type"]: e for e in replay.flight_data(FLIGHT, _track(), _events())["events"]}
    assert events["ATOT"]["card"] and events["top-of-climb"]["card"]
    assert not events["entry-taxiway"]["card"]
    assert events["top-of-climb"]["colour"].startswith("#")
    assert events["top-of-climb"]["text"]  # what the event means, from the catalogue


def test_phases_follow_the_milestones():
    phases = replay.flight_data(FLIGHT, _track(), _events())["phases"]
    assert [p["name"] for p in phases] == ["Taxi-out", "Climb", "Cruise", "Descent", "Taxi-in"]
    assert phases[1]["start"] == 300 and phases[1]["end"] == 1200


def test_phases_skip_what_is_missing():
    ev = _events()
    ev = ev[~ev.type.isin(["top-of-climb", "top-of-descent"])]
    phases = replay.flight_data(FLIGHT, _track(), ev)["phases"]
    assert [p["name"] for p in phases] == ["Taxi-out", "Airborne", "Taxi-in"]


def test_long_tracks_are_thinned():
    track = pd.concat([_track()] * 40, ignore_index=True)
    track["event_time"] = [T0 + pd.Timedelta(seconds=i) for i in range(len(track))]
    d = replay.flight_data(FLIGHT, track, _events())
    assert len(d["track"]["t"]) <= replay.MAX_POINTS


def test_page_embeds_the_flight_and_cannot_close_its_script():
    flight = FLIGHT.copy()
    flight["flt_id"] = "</script><b>x"
    page = replay.html(replay.flight_data(flight, _track(), _events()))
    assert "maplibregl" in page and "top-of-climb" in page
    assert "</script><b>" not in page


def test_page_uses_the_keyed_dark_basemap():
    from opdi_explorer import basemap
    assert basemap.style("dark-matter") in replay.html(replay.flight_data(FLIGHT, _track(), _events()))


def test_publish_keeps_other_days_pages(tmp_path):
    a = replay.publish("<p>one day</p>", tmp_path)
    b = replay.publish("<p>another day</p>", tmp_path)
    assert a != b and a.startswith("app/static/replay-")
    assert len(list(tmp_path.glob("replay-*.html"))) == 2
    assert replay.publish("<p>one day</p>", tmp_path) == a


def _parked_then_taxi():
    """Five minutes parked at the stand, then taxiing at about 15 kt."""
    rows = []
    for s in range(0, 900, 10):
        moving = s >= 300
        lat = 47.0 + (s - 300) * 15 / 3600 / 60 if moving else 47.0  # 15 kt northwards
        rows.append(dict(event_time=T0 + pd.Timedelta(seconds=s), lat=lat, lon=8.5,
                         altitude_ft=None, speed_kt=None, roc_ft_min=None, on_ground=True))
    return pd.DataFrame(rows)


def test_ground_speed_comes_from_the_positions():
    d = replay.flight_data(FLIGHT, _parked_then_taxi(), _events().iloc[0:0])
    spd = d["track"]["spd"]
    assert spd[5] == 0
    assert 12 <= spd[60] <= 18


def test_standing_still_is_flagged_for_fast_forward():
    d = replay.flight_data(FLIGHT, _parked_then_taxi(), _events().iloc[0:0])
    assert d["track"]["still"][5] == 1 and d["track"]["still"][60] == 0


def test_trajectory_is_cut_five_minutes_before_off_block():
    events = pd.DataFrame([
        dict(event_id=1, type="first_seen", event_time=T0 + pd.Timedelta(seconds=20),
             lat=47.0, lon=8.5, altitude_ft=None, info=None),
        dict(event_id=2, type="AOBT", event_time=T0 + pd.Timedelta(seconds=400),
             lat=None, lon=None, altitude_ft=None, info=None)])
    d = replay.flight_data(FLIGHT, _parked_then_taxi(), events)
    assert d["track"]["t"][0] == 0 and d["track"]["t"][-1] == 890 - 100
    assert d["t0"].startswith("2026-08-01T16:01:40")
    assert [e["type"] for e in d["events"]] == ["AOBT"] and d["events"][0]["t"] == 300
    assert d["start"] == 0


def test_without_off_block_the_cut_is_five_minutes_before_the_aircraft_moves():
    track = _parked_then_taxi()
    track["event_time"] = track["event_time"] + pd.Timedelta(minutes=10)  # ...after 15 min parked
    track = pd.concat([_parked_then_taxi().iloc[:60].assign(lat=47.0), track], ignore_index=True)
    track = track.drop_duplicates("event_time").sort_values("event_time")
    d = replay.flight_data(FLIGHT, track, _events().iloc[0:0])
    first_move = 600 + 300
    assert d["track"]["t"][-1] == (600 + 890) - (first_move - 300)


def test_on_the_ground_a_stale_reported_speed_is_ignored():
    track = _parked_then_taxi()
    track["speed_kt"] = 97.7  # carried over from the last airborne report
    d = replay.flight_data(FLIGHT, track, _events().iloc[0:0])
    assert d["track"]["spd"][5] == 0 and 12 <= d["track"]["spd"][60] <= 18


def test_page_brings_out_the_airport_layout():
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    assert "aeroway-runway" in page and "aeroway-taxiway" in page  # CARTO paints them near-black
    assert '"aerodrome"' in page or "'aerodrome'" in page


def _event(type_, info=None, alt=None):
    import json as _json
    return pd.Series(dict(type=type_, info=_json.dumps(info) if info else None, altitude_ft=alt))


def test_brief_names_the_taxiway_stand_and_runway():
    assert replay.brief(_event("entry-taxiway", {"osm_aeroway": "taxiway", "osm_ref": "TWY H"})) == "TWY H"
    assert replay.brief(_event("exit-taxiway", {"osm_aeroway": "taxiway"})) == "unnamed taxiway"
    assert replay.brief(_event("entry-parking_position",
                               {"osm_aeroway": "parking_position", "osm_ref": "6"})) == "Stand 6"
    assert replay.brief(_event("line-up", {"runway": "03R"})) == "RWY 03R"
    assert replay.brief(_event("AIBT", {"stand": "6"})) == "Stand 6"


def test_brief_for_airborne_events():
    assert replay.brief(_event("xing-fir", {"fir_from": "LSASUIR", "fir_to": "LFFFUIR"})) == "LSASUIR → LFFFUIR"
    assert replay.brief(_event("xing-fl100", {"direction": "up"})) == "climbing"
    assert replay.brief(_event("xing-fl100", {"direction": "down"})) == "descending"
    assert replay.brief(_event("xing-40nm", {"direction": "outbound", "bearing": 293.0})) == "outbound, 293°"
    assert replay.brief(_event("level-start", alt=34012)) == "at FL340"
    assert replay.brief(_event("level-off-descent-start",
                               {"level_ft": 4856.25, "duration_s": 40.0})) == "4,860 ft for 40 s"
    assert replay.brief(_event("holding-start", {"pattern": "racetrack", "direction": "L"})) == "racetrack, left turns"
    assert replay.brief(_event("holding-end", {"circuits": 2.3, "duration_s": 775.0})) == "2.3 circuits, 13 min"
    assert replay.brief(_event("first_seen")) == "first ADS-B report"


def test_events_carry_their_brief():
    d = replay.flight_data(FLIGHT, _track(), _events())
    assert all("brief" in e for e in d["events"])


def test_point_merge_is_spelled_out():
    assert replay.label("pms-leg-entry") == "Point merge: leg entered"
    assert replay.label("pms-leg-exit") == "Point merge: leg left"
    assert replay.label("pms-merge-point") == "Point merge: merge point"
    assert {"pms-leg-entry", "pms-leg-exit", "pms-merge-point"} <= replay.MILESTONES


def test_point_merge_briefs():
    assert replay.brief(_event("pms-leg-entry", {"merge_point": "IRMAR", "leg_distance_nm": 25.0,
                                                 "direction": "ccw"})) == "IRMAR leg, 25 NM, anticlockwise"
    assert replay.brief(_event("pms-leg-exit", {"merge_point": "IRMAR", "duration_s": 245.0,
                                                "direct_to_distance_nm": 18.3})) == \
        "4 min on the leg, then 18 NM direct to IRMAR"
    assert replay.brief(_event("pms-merge-point", {"merge_point": "IRMAR", "closest_nm": 1.24})) == \
        "IRMAR, passed at 1.2 NM"


def test_page_has_a_fullscreen_button():
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    assert 'id="full"' in page and "requestFullscreen" in page and "exitFullscreen" in page


def test_brief_drops_date_notes_from_osm_names():
    assert replay.brief(_event("entry-taxiway", {"osm_aeroway": "taxiway",
                                                 "osm_ref": "P (from 2026-11-26)"})) == "P"


def test_page_has_a_phone_layout():
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    assert "@media (max-width: 640px)" in page


def test_page_has_a_half_speed_button():
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    assert '<button data-speed="0.5">0.5×</button>' in page


def test_page_shows_the_opdi_logo():
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    assert 'id="logo"' in page and "data:image/png;base64," in page


def test_page_works_full_screen_on_phones():
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    assert "@media (max-height: 480px)" in page          # phones held sideways
    assert "webkitRequestFullscreen" in page               # older Safari
    assert "window.self !== window.top" in page            # no button where it cannot help


def _drawn_profile(times, alts, playhead):
    """Runs the page's own altitude-strip code in Node with a canvas that
    records each point drawn, and returns those of the played part."""
    import json
    import re
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("needs Node to run the page's script")
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    at = re.search(r"function at\(time\) \{.*?\n\}", page, re.S).group(0)
    idx = re.search(r"function idx\(time\) \{.*?\n\}|const idx = .*?;\n", page,
                    re.S).group(0)
    draw = re.search(r"function drawProfile\(\) \{.*?\n\}", page, re.S).group(0)
    script = f"""
const T = {json.dumps(times)}, ALT = {json.dumps(alts)};
const LAT = T.map(() => 50), LON = T.map(() => 0), SPD = T.map(() => 400);
const END = T[T.length - 1], MAXALT = 40000, EV = [], devicePixelRatio = 1;
let t = {playhead};
const fills = []; let path = [];
const cx = {{ clearRect() {{}}, beginPath() {{ path = []; }},
  moveTo(x, y) {{ path.push([x, y]); }}, lineTo(x, y) {{ path.push([x, y]); }},
  closePath() {{}}, fill() {{ fills.push(path); }}, fillRect() {{}} }};
const cv = {{ clientWidth: 1000, clientHeight: 100 }};
{idx}
{at}
{draw}
drawProfile();
console.log(JSON.stringify({{ played: fills[1], w: cv.width, h: cv.height }}));
"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True,
                                    text=True, check=True).stdout)
    return out


def test_the_altitude_strip_holds_its_height_over_a_gap_in_the_track():
    """Over the ocean the track has no reports for hours. The played part of
    the strip must reach the playhead at the altitude flown there, not slope
    down to zero from the last report."""
    out = _drawn_profile([0, 100, 10000, 10100], [30000, 30000, 32000, 0], 5050)
    w, h = out["w"], out["h"]
    x = 5050 / 10100 * w
    y = h - 4 - 31000 / 40000 * (h - 14)
    assert any(abs(px - x) < 1e-6 and abs(py - y) < 1e-6
               for px, py in out["played"]), out["played"]


def test_over_a_gap_the_replay_holds_the_altitude_even_when_thinned():
    """A long-haul: one report a second up to the ocean, three hours with
    none, then reports again at a new level. The replay's altitude stays at
    the old level until the new one is given, also after thinning."""
    import numpy as np

    rows = []
    def add(t, alt, ground=False):
        rows.append(dict(event_time=T0 + pd.Timedelta(seconds=t), lat=47.0 + t / 1e5,
                         lon=-50.0 + t / 1e5, altitude_ft=None if ground else alt,
                         speed_kt=0 if ground else 500, roc_ft_min=0,
                         on_ground=ground))
    for s in range(0, 3600):
        add(s, 33000)
    for s in range(3600 + 3 * 3600, 3600 + 3 * 3600 + 3600):
        add(s, 35000)
    track = pd.DataFrame(rows)
    events = pd.DataFrame([dict(event_id=1, type="xing-fir",
                                event_time=T0 + pd.Timedelta(hours=2), lat=50.0,
                                lon=-40.0, altitude_ft=None, info=None)])
    data = replay.flight_data(FLIGHT, track, events)
    t, alt = np.array(data["track"]["t"]), np.array(data["track"]["alt"])
    assert len(t) <= replay.MAX_POINTS + 50
    before_next = (3600 + 3 * 3600) - 2
    assert np.interp(before_next, t, alt) == 33000
    assert np.interp(3600 * 2.5, t, alt) == 33000


def _drawn_trail(lons, plane_lon, scale=100):
    """Runs the page's own trail code in Node over a flat fake map centred on
    the aircraft, `scale` pixels to a degree, and returns the points stroked."""
    import json
    import re
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("needs Node to run the page's script")
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    draw = re.search(r"function drawTrail\(p\) \{.*?\n\}", page, re.S).group(0)
    helpers = re.findall(r"^(?:const|function) (?:seg|wrap)\b.*?(?:;|\n\})$",
                         page, re.S | re.M)
    script = f"""
const LON = {json.dumps(lons)}, LAT = LON.map(() => 50), EV = [], next = 0;
const devicePixelRatio = 1, W = 1000, H = 600, C = {plane_lon}, S = {scale};
const map = {{ project: ([lon, lat]) => ({{ x: W / 2 + (lon - C) * S, y: H / 2 - (lat - 50) * S }}),
  unproject: (q) => ({{ lng: C + (q.x - W / 2) / S, lat: 50 - (q.y - H / 2) / S }}) }};
let path = []; const strokes = [];
const tx = {{ clearRect() {{}}, save() {{}}, restore() {{}}, scale() {{}}, beginPath() {{ path = []; }},
  moveTo(x, y) {{ path.push([x, y]); }}, lineTo(x, y) {{ path.push([x, y]); }},
  stroke() {{ strokes.push(path.slice()); }}, arc() {{}}, fill() {{}} }};
const tc = {{ clientWidth: W, clientHeight: H }};
{chr(10).join(helpers)}
{draw}
drawTrail({{ i: LON.length - 1, lon: C, lat: 50 }});
console.log(JSON.stringify(strokes[strokes.length - 1]));
"""
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_the_trail_reaches_the_aircraft_over_a_gap_in_the_track():
    """Over the ocean the last report can lie far behind, off the screen. The
    flown trail must still be drawn up to the aircraft, not vanish."""
    stroked = _drawn_trail([-62.0, -61.9, -61.8], plane_lon=-40.0)
    near = [(x, y) for x, y in stroked if 0 <= x <= 1000 and 0 <= y <= 600]
    assert near, stroked
    assert min(x for x, _ in near) < 50          # comes in from the left edge
    assert any(abs(x - 500) < 1 and abs(y - 300) < 1 for x, y in near)


def test_over_the_date_line_the_aircraft_takes_the_short_way():
    """Between a report at 179°E and one at 179°W the aircraft is near 180°,
    not over Europe."""
    import json
    import re
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("needs Node to run the page's script")
    page = replay.html(replay.flight_data(FLIGHT, _track(), _events()))
    at = re.search(r"function at\(time\) \{.*?\n\}", page, re.S).group(0)
    idx = re.search(r"function idx\(time\) \{.*?\n\}|const idx = .*?;\n", page,
                    re.S).group(0)
    script = f"""
const T = [0, 100], LON = [179, -179], LAT = [40, 40], ALT = [35000, 35000], SPD = [480, 480];
{idx}
{at}
console.log(JSON.stringify(at(50).lon));
"""
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert abs(abs(json.loads(run.stdout)) - 180) < 1e-6


def _date_line_flight():
    """Reports up to 170°E, three hours with none, then on from 170°W."""
    rows = []
    for i in range(60):
        rows.append(dict(event_time=T0 + pd.Timedelta(minutes=i), lat=50.0, lon=164.0 + 0.1 * i,
                         altitude_ft=36000, speed_kt=500, roc_ft_min=0, on_ground=False))
    for i in range(60):
        rows.append(dict(event_time=T0 + pd.Timedelta(hours=4, minutes=i), lat=56.0,
                         lon=-170.0 + 0.1 * i, altitude_ft=36000, speed_kt=500, roc_ft_min=0,
                         on_ground=False))
    events = pd.DataFrame([dict(event_id=1, type="xing-fir", lat=None, lon=None,
                                event_time=T0 + pd.Timedelta(hours=2, minutes=30),
                                altitude_ft=None, info=None)])
    return pd.DataFrame(rows), events


def test_an_event_in_a_gap_across_the_date_line_is_placed_near_it():
    track, events = _date_line_flight()
    data = replay.flight_data(FLIGHT, track, events)
    lon = data["events"][0]["lon"]
    assert abs(((lon - 180) + 180) % 360 - 180) < 15, lon       # near 180°, not 0°


def test_the_route_line_crosses_the_date_line_the_short_way():
    """The dashed line of the whole route is drawn by the map from its
    longitudes as given: they must run on past 180 rather than jump back."""
    import json
    import re
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("needs Node to run the page's script")
    track, events = _date_line_flight()
    page = replay.html(replay.flight_data(FLIGHT, track, events))
    fn = re.search(r"function runOn\(lons\) \{.*?\n\}", page, re.S)
    assert fn, "the page has no runOn()"
    assert "runOn(LON)" in page
    lons = replay.flight_data(FLIGHT, track, events)["track"]["lon"]
    run = subprocess.run(["node", "-e", f"{fn.group(0)}\nconsole.log(JSON.stringify(runOn({json.dumps(lons)})))"],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    steps = [b - a for a, b in zip(out, out[1:])]
    assert max(abs(s) for s in steps) < 30
    assert out[-1] > 180
