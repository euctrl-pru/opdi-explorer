"""The Start page's flight replay: one flight flown again, its events popping up.

`flight_data` turns a flight's cached track and events into what the page
needs; `html` writes the page (MapLibre on CARTO Dark Matter, all drawing in the
browser); `publish` puts it in Streamlit's static folder and returns its URL.
"""

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import List, Optional

import numpy as np
import pandas as pd

from opdi_explorer import basemap, catalogue, details, names, style, tracks

#: At most this many track points go into the page.
MAX_POINTS = 1500

_MAPLIBRE = "https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl"

#: Events that also pop up a card; the rest only drop a pin and enter the log.
MILESTONES = {
    "AOBT", "line-up", "take-off-roll", "ATOT", "top-of-climb", "top-of-descent",
    "xing-fir", "holding-start", "holding-end", "go-around",
    "xing-runway-threshold", "ALDT", "runway-vacated", "AIBT",
    "pms-leg-entry", "pms-leg-exit", "pms-merge-point",
}

_NAMES = {
    "AOBT": "Off-block (AOBT)", "ATOT": "Take-off (ATOT)",
    "ALDT": "Landing (ALDT)", "AIBT": "In-block (AIBT)",
    "first_seen": "First seen", "last_seen": "Last seen",
    "xing-fir": "FIR crossing", "xing-runway-threshold": "Runway threshold",
    "pms-leg-entry": "Point merge: leg entered",
    "pms-leg-exit": "Point merge: leg left",
    "pms-merge-point": "Point merge: merge point",
}


def label(type_: str) -> str:
    """An event type as people would say it: "Top of climb", "FL100 crossed"."""
    if type_ in _NAMES:
        return _NAMES[type_]
    if type_.startswith("xing-fl"):
        return f"FL{type_[7:]} crossed"
    if type_.startswith("xing-") and type_.endswith("nm"):
        return f"{type_[5:-2]} NM ring crossed"
    text = type_.replace("_", " ").replace("-", " ")
    return text[:1].upper() + text[1:]


def _round_to(value, step: int) -> int:
    return int(round(float(value) / step) * step)


def brief(event, alt=None) -> str:
    """A few words on one event for the replay's event log: which taxiway,
    stand or runway, which FIRs, which way, at what level."""
    i = details.info(event)
    t = str(event["type"])
    if alt is None:
        alt = event.get("altitude_ft")
    if t in ("first_seen", "last_seen"):
        return f"{'first' if t == 'first_seen' else 'last'} ADS-B report"
    if t.startswith(("entry-", "exit-")):
        kind = i.get("osm_aeroway") or t.split("-", 1)[1]
        # OpenStreetMap names can carry a date note: "P (from 2026-11-26)".
        ref = re.sub(r"\s*\((from|until|since)[^)]*\)", "", str(i.get("osm_ref") or "")).strip()
        if kind == "parking_position":
            return f"Stand {ref}" if ref else "a stand"
        if kind == "taxiway":
            return str(ref) if ref else "unnamed taxiway"
        return f"{kind.replace('_', ' ')} {ref}".strip() if ref else kind.replace("_", " ")
    if i.get("runway") and t in ("line-up", "take-off-roll", "ATOT", "xing-runway-threshold",
                                 "ALDT", "runway-vacated", "go-around"):
        return f"RWY {i['runway']}"
    if t == "AIBT" and i.get("stand"):
        return f"Stand {i['stand']}"
    if t == "xing-fir" and i.get("fir_from"):
        return f"{i['fir_from']} → {i.get('fir_to', '?')}"
    if t.startswith("xing-fl"):
        return {"up": "climbing", "down": "descending"}.get(i.get("direction"), "")
    if t.startswith("xing-") and t.endswith("nm"):
        bearing = i.get("bearing")
        way = i.get("direction", "")
        return f"{way}, {float(bearing):.0f}°" if bearing is not None else way
    if t in ("level-start", "level-end", "top-of-climb", "top-of-descent") and alt is not None \
            and not pd.isna(alt):
        return f"at FL{_round_to(alt, 1000) // 100:03d}" if t.startswith("level") \
            else f"FL{_round_to(alt, 100) // 100:03d}"
    if t.startswith("level-off") and i.get("level_ft") is not None:
        return f"{_round_to(i['level_ft'], 10):,} ft for {float(i.get('duration_s', 0)):.0f} s"
    if t == "holding-start" and i.get("pattern"):
        turns = {"L": "left turns", "R": "right turns"}.get(i.get("direction"), "")
        return ", ".join(x for x in (i["pattern"], turns) if x)
    if t == "pms-leg-entry":
        way = {"cw": "clockwise", "ccw": "anticlockwise"}.get(i.get("direction"), "")
        dist = i.get("leg_distance_nm")
        parts = [f"{i['merge_point']} leg" if i.get("merge_point") else "leg",
                 f"{float(dist):.0f} NM" if dist is not None else "", way]
        return ", ".join(x for x in parts if x)
    if t == "pms-leg-exit":
        minutes = f"{float(i.get('duration_s', 0)) / 60:.0f} min on the leg"
        direct = i.get("direct_to_distance_nm")
        to = f" to {i['merge_point']}" if i.get("merge_point") else ""
        return f"{minutes}, then {float(direct):.0f} NM direct{to}" if direct is not None else minutes
    if t == "pms-merge-point":
        closest = i.get("closest_nm")
        near = f"passed at {float(closest):.1f} NM" if closest is not None else ""
        return ", ".join(x for x in (i.get("merge_point"), near) if x)
    if t == "holding-end" and i.get("circuits") is not None:
        return f"{i['circuits']} circuits, {float(i.get('duration_s', 0)) / 60:.0f} min"
    return ""


def _first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".") + "."


def _seconds(times, t0) -> np.ndarray:
    return (pd.to_datetime(times) - t0).dt.total_seconds().to_numpy()


def _thin(frame: pd.DataFrame) -> pd.DataFrame:
    """At most MAX_POINTS points, evenly spread, plus the points that hold
    the altitude over a gap (see `tracks.hold_altitude`) and the report on
    each side of them."""
    if len(frame) <= MAX_POINTS:
        return frame
    keep = np.linspace(0, len(frame) - 1, MAX_POINTS).round().astype(int)
    if "held" in frame:
        held = np.flatnonzero(frame["held"].to_numpy(bool))
        keep = np.concatenate([keep, held, held - 1, held + 1])
    keep = np.unique(np.clip(keep, 0, len(frame) - 1))
    return frame.iloc[keep]


#: Below this ground speed (kt) the aircraft is standing still: the replay
#: fast-forwards.
STILL_KT = 3.0


def _ground_speed(track: pd.DataFrame, t: np.ndarray) -> np.ndarray:
    """Speed in kt from the positions: to the next point, smoothed by a 3-point median."""
    lat, lon = np.radians(track["lat"].to_numpy(float)), np.radians(track["lon"].to_numpy(float))
    d = 2 * 3440.065 * np.arcsin(np.sqrt(
        np.sin(np.diff(lat) / 2) ** 2
        + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(np.diff(lon) / 2) ** 2))
    dt_h = np.maximum(np.diff(t), 1.0) / 3600
    kt = np.append(d / dt_h, d[-1] / dt_h[-1] if len(d) else 0.0)
    return pd.Series(kt).rolling(3, center=True, min_periods=1).median().to_numpy()


def _phases(at: dict, end: float) -> List[dict]:
    """Taxi-out, climb, cruise, descent, taxi-in, from the milestones the flight has."""
    take_off = at.get("ATOT", at.get("take-off-roll"))
    landing = at.get("ALDT", at.get("xing-runway-threshold"))
    toc, tod = at.get("top-of-climb"), at.get("top-of-descent")
    air_start = take_off if take_off is not None else 0.0
    air_end = landing if landing is not None else end
    spans = []
    if take_off is not None and take_off > 0:
        spans.append(("Taxi-out", 0.0, take_off))
    if toc is not None and tod is not None and air_start < toc < tod < air_end:
        spans += [("Climb", air_start, toc), ("Cruise", toc, tod), ("Descent", tod, air_end)]
    else:
        spans.append(("Airborne", air_start, air_end))
    if landing is not None and landing < end:
        spans.append(("Taxi-in", landing, end))
    return [{"name": n, "start": float(s), "end": float(e)} for n, s, e in spans]


#: The trajectory starts this long before off-block (or before the aircraft
#: first moves, when there is no off-block event): a long wait at the stand
#: shows nothing.
LEAD = pd.Timedelta(minutes=5)


def _cut(track: pd.DataFrame, events: pd.DataFrame):
    """Track and events from LEAD before off-block (or the first move) on."""
    aobt = events.loc[events["type"] == "AOBT", "event_time"]
    if len(aobt):
        begin = pd.Timestamp(aobt.min()) - LEAD
    else:
        t = _seconds(track["event_time"], pd.Timestamp(track["event_time"].iloc[0]))
        still = _ground_speed(track, t) < STILL_KT
        moving = np.flatnonzero(~still)
        if not len(moving):
            return track, events
        begin = pd.Timestamp(track["event_time"].iloc[moving[0]]) - LEAD
    kept = track[track["event_time"] >= begin]
    if len(kept) < 2:
        return track, events
    return kept.reset_index(drop=True), events[events["event_time"] >= begin]


def flight_data(flight, track: pd.DataFrame, events: pd.DataFrame) -> dict:
    """What the replay page needs, from one flight's row, cleaned track and events.

    The trajectory starts LEAD before off-block. Times are seconds after its
    first point. Altitude on the ground is 0 ft; a missing altitude in the air
    is filled from its neighbours. An event without a position is placed on the
    track at its time.
    """
    track = track.sort_values("event_time").reset_index(drop=True)
    track, events = _cut(track, events)
    track = tracks.hold_altitude(track, events)
    t0 = pd.Timestamp(track["event_time"].iloc[0])
    full_t = _seconds(track["event_time"], t0)
    alt = track["altitude_ft"].astype(float)
    alt = alt.mask(track["on_ground"].fillna(False).astype(bool), 0.0)
    alt = alt.interpolate(limit_direction="both").fillna(0.0).clip(lower=0)
    # On the ground the track's speed is missing or a stale airborne value:
    # there, the speed comes from the positions.
    derived = _ground_speed(track, full_t)
    on_ground = (alt.to_numpy() < 50)
    speed = track["speed_kt"].astype(float).to_numpy()
    speed = np.where(on_ground | np.isnan(speed), derived, speed)
    still = on_ground & (derived < STILL_KT)
    end = float(full_t[-1])

    thin = _thin(pd.DataFrame({"t": full_t, "lat": track["lat"], "lon": track["lon"],
                               "alt": alt, "spd": speed, "still": still,
                               "held": track["held"] if "held" in track else False}))

    run_on = np.degrees(np.unwrap(np.radians(track["lon"].astype(float).to_numpy())))
    out_events, first_at = [], {}
    ev = events.sort_values("event_time").reset_index(drop=True)
    times = np.clip(_seconds(ev["event_time"], t0), 0.0, end)
    for (_, e), t in zip(ev.iterrows(), times):
        lat, lon = e.get("lat"), e.get("lon")
        if lat is None or lon is None or pd.isna(lat) or pd.isna(lon):
            lat = float(np.interp(t, full_t, track["lat"]))
            # Across the date line the short way: 179°E to 179°W is 2°.
            lon = float(np.interp(t, full_t, run_on)) % 360
            lon = lon - 360 if lon > 180 else lon
        e_alt = e.get("altitude_ft")
        if e_alt is None or pd.isna(e_alt):
            e_alt = float(np.interp(t, full_t, alt))
        type_ = str(e["type"])
        first_at.setdefault(type_, float(t))
        out_events.append({
            "t": round(float(t), 1), "type": type_, "label": label(type_),
            "lat": round(float(lat), 6), "lon": round(float(lon), 6),
            "alt": round(float(e_alt)), "colour": style.colour_of(type_),
            "card": type_ in MILESTONES,
            "text": _first_sentence(catalogue.event(type_).description),
            "detail": details.measures(e) if "info" in e else "",
            "brief": brief(e, e_alt) if "info" in e else "",
        })

    return {
        "start": 0.0,
        "flight": {
            "callsign": str(flight.get("flt_id", "") or "").strip(),
            "adep": str(flight.get("adep", "") or ""), "ades": str(flight.get("ades", "") or ""),
            "adep_name": names.airport(flight.get("adep")),
            "ades_name": names.airport(flight.get("ades")),
            "typecode": str(flight.get("typecode", "") or ""),
            "operator": str(flight.get("icao_operator", "") or ""),
        },
        "t0": t0.isoformat(),
        "day": f"{t0:%d %b %Y}",
        "track": {"t": [round(float(v), 1) for v in thin["t"]],
                  "lat": [round(float(v), 5) for v in thin["lat"]],
                  "lon": [round(float(v), 5) for v in thin["lon"]],
                  "alt": [round(float(v)) for v in thin["alt"]],
                  "spd": [round(float(v)) for v in thin["spd"]],
                  "still": [int(v) for v in thin["still"]]},
        "events": out_events,
        "phases": _phases(first_at, end),
    }


def publish(page: str, static_dir: Path) -> str:
    """Write *page* into Streamlit's static folder; return its URL, relative to
    the app (see `ui.static_frame`).

    One file per page content (`replay-<hash>.html`), so every day keeps its own
    page and several visitors on different days never remove each other's.
    """
    name = f"replay-{hashlib.sha1(page.encode()).hexdigest()[:12]}.html"
    static_dir.mkdir(parents=True, exist_ok=True)
    target = static_dir / name
    if not target.exists():
        tmp = target.with_suffix(".part")
        tmp.write_text(page)
        tmp.replace(target)
    return f"app/static/{name}"


#: The OPDI logo in its version for dark backgrounds, shown on the map.
LOGO = Path(__file__).resolve().parent / "assets" / "opdi-logo-dark.png"


def _logo_uri() -> str:
    import base64
    return "data:image/png;base64," + base64.b64encode(LOGO.read_bytes()).decode()


def html(data: dict, start_speed: int = 1) -> str:
    """The replay page for *data* (see `flight_data`)."""
    payload = json.dumps(data).replace("</", "<\\/")
    groups = "".join(
        f"<span><i style='background:{c}'></i>{g}</span>"
        for g, c in style.GROUP_COLOUR.items())
    return _PAGE.replace("__DATA__", payload) \
        .replace("__MAPLIBRE__", _MAPLIBRE) \
        .replace("__BASEMAP__", basemap.style("dark-matter")) \
        .replace("__ACCENT__", style.ACCENT) \
        .replace("__GROUPS__", groups) \
        .replace("__SPEED__", str(int(start_speed))) \
        .replace("__LOGO__", _logo_uri())


_PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script src="__MAPLIBRE__.js"></script>
<link href="__MAPLIBRE__.css" rel="stylesheet">
<style>
  html, body { margin: 0; height: 100%; background: #07101f; overflow: hidden;
               font-family: Inter, system-ui, -apple-system, sans-serif; color: #fff; }
  #map { position: absolute; inset: 0 0 118px 0; }
  #trail { position: absolute; left: 0; top: 0; width: 100%; height: calc(100% - 118px);
           pointer-events: none; }
  #logo { position: absolute; left: 20px; bottom: 130px; height: 34px; opacity: .92;
          pointer-events: none; filter: drop-shadow(0 1px 6px rgba(0,0,0,.6)); }
  .hud { position: absolute; left: 20px; top: 16px; pointer-events: none;
         text-shadow: 0 1px 10px rgba(0,0,0,.8); }
  .kicker { font-size: 11px; letter-spacing: .14em; text-transform: uppercase;
            color: #5fd3d3; font-weight: 700; }
  .call { font-size: 34px; font-weight: 800; line-height: 1.1; }
  .route { font-size: 15px; opacity: .9; margin-top: 2px; }
  .route b { color: #5fd3d3; }
  .meta { font-size: 12px; opacity: .7; margin-top: 2px; }
  .gauges { position: absolute; right: 20px; top: 16px; text-align: right; pointer-events: none;
            text-shadow: 0 1px 10px rgba(0,0,0,.8); }
  .clock { font-size: 40px; font-weight: 800; font-variant-numeric: tabular-nums; line-height: 1; }
  .clock small { font-size: 14px; opacity: .7; margin-left: 4px; }
  .read { font-size: 15px; margin-top: 6px; font-variant-numeric: tabular-nums; opacity: .92; }
  .read b { color: #5fd3d3; }
  #feed { position: absolute; left: 20px; top: 128px; width: 340px; pointer-events: none;
          display: flex; flex-direction: column; gap: 5px; }
  .item { background: rgba(7,16,31,.72); border-radius: 8px; padding: 5px 9px; font-size: 12.5px;
          display: flex; gap: 8px; align-items: baseline; backdrop-filter: blur(3px);
          animation: in .35s ease-out; }
  .item i { width: 9px; height: 9px; border-radius: 50%; flex: none; transform: translateY(1px); }
  .item .tm { opacity: .6; font-variant-numeric: tabular-nums; }
  .item em { font-style: normal; color: #6fdcdc; margin-left: 4px; }
  .item:nth-child(n+5) { opacity: .55; }
  @keyframes in { from { opacity: 0; transform: translateX(-12px); } to { opacity: 1; transform: none; } }
  #card { position: absolute; right: 20px; top: 118px; width: 330px; background: rgba(7,16,31,.88);
          border-radius: 14px; padding: 14px 16px 14px 20px; backdrop-filter: blur(4px);
          box-shadow: 0 10px 30px rgba(0,0,0,.45); opacity: 0; transform: translateY(-8px);
          transition: opacity .35s, transform .35s; pointer-events: none; overflow: hidden; }
  #card.on { opacity: 1; transform: none; }
  #card .stripe { position: absolute; left: 0; top: 0; bottom: 0; width: 6px; }
  #card .what { font-size: 11px; letter-spacing: .12em; text-transform: uppercase; opacity: .7; }
  #card .name { font-size: 22px; font-weight: 800; margin: 2px 0 4px; }
  #card .when { font-size: 13px; color: #5fd3d3; font-variant-numeric: tabular-nums; }
  #card .text { font-size: 13.5px; line-height: 1.45; margin-top: 8px; opacity: .92; }
  #card .detail { font-size: 13px; margin-top: 6px; color: #ffe08a; }
  .bottom { position: absolute; left: 0; right: 0; bottom: 0; height: 118px; background: #0b1730;
            border-top: 1px solid rgba(255,255,255,.08); }
  #phases { display: flex; height: 22px; margin: 8px 20px 0; gap: 2px; }
  #phases div { font-size: 11px; text-align: center; line-height: 22px; border-radius: 4px;
                background: rgba(255,255,255,.06); color: rgba(255,255,255,.55);
                overflow: hidden; white-space: nowrap; transition: background .3s, color .3s; }
  #phases div.on { background: __ACCENT__; color: #fff; font-weight: 700; }
  #profile { display: block; margin: 4px 20px 0; width: calc(100% - 40px); height: 52px; cursor: pointer; }
  .ctl { position: absolute; left: 20px; bottom: 8px; display: flex; gap: 6px; align-items: center; }
  .ctl button { background: rgba(255,255,255,.1); color: #fff; font: inherit; font-size: 12px;
                border: 1px solid rgba(255,255,255,.22); border-radius: 7px; padding: 3px 9px; cursor: pointer; }
  .ctl button.on { background: __ACCENT__; border-color: __ACCENT__; }
  .groups { position: absolute; right: 20px; bottom: 10px; display: flex; gap: 10px;
            font-size: 11px; opacity: .8; }
  .groups i { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; }
  .plane { width: 30px; height: 30px; filter: drop-shadow(0 0 6px rgba(0,163,163,.9)); }
  .maplibregl-ctrl-attrib { font-size: 10px; }
  /* Phones: the same pieces, stacked so nothing overlaps. */
  @media (max-width: 640px) {
    #map, #trail { bottom: 132px; }
    #trail { height: calc(100% - 132px); }
    .hud { left: 12px; top: 10px; right: 12px; }
    .kicker { font-size: 9px; letter-spacing: .1em; }
    .call { font-size: 22px; }
    .route { font-size: 11.5px; }
    .meta { display: none; }
    .gauges { left: 12px; right: auto; top: 82px; text-align: left; display: flex;
              gap: 10px; align-items: baseline; }
    .clock { font-size: 20px; }
    .clock small { font-size: 10px; }
    .read { font-size: 12px; margin-top: 0; }
    #feed { left: 12px; right: 12px; width: auto; top: 112px; gap: 3px; }
    .item { font-size: 11px; padding: 3px 7px; }
    .item:nth-child(n+4) { display: none; }
    #card { left: 12px; right: 12px; width: auto; top: auto; bottom: 168px;
            padding: 9px 12px 10px 16px; border-radius: 10px; }
    #card .name { font-size: 16px; }
    #card .text { font-size: 12px; margin-top: 4px; }
    #card .detail, #card .when { font-size: 11.5px; }
    .bottom { height: 132px; }
    #phases { margin: 6px 12px 0; height: 18px; }
    #phases div { font-size: 9.5px; line-height: 18px; }
    #profile { margin: 4px 12px 0; width: calc(100% - 24px); height: 44px; }
    .ctl { left: 12px; right: 12px; bottom: 8px; gap: 4px; flex-wrap: nowrap; }
    .ctl button { font-size: 11px; padding: 5px 7px; flex: 1 1 auto; }
    .groups { display: none; }
    #logo { left: 12px; bottom: 142px; height: 22px; }
  }
  /* Phones held sideways (also full screen): a compact layout. Never matches the
     desktop page, whose frame is 660 px tall. */
  @media (max-height: 480px) {
    #map, #trail { bottom: 96px; }
    #trail { height: calc(100% - 96px); }
    .hud { left: 14px; top: 8px; }
    .kicker { font-size: 9px; letter-spacing: .1em; }
    .call { font-size: 20px; }
    .route { font-size: 11.5px; }
    .meta { display: none; }
    .gauges { right: 14px; top: 8px; }
    .clock { font-size: 22px; }
    .clock small { font-size: 10px; }
    .read { font-size: 12px; margin-top: 2px; }
    #feed { left: 14px; top: 74px; width: 300px; gap: 3px; }
    .item { font-size: 11px; padding: 3px 7px; }
    .item:nth-child(n+4) { display: none; }
    #card { right: 14px; top: 62px; width: 270px; padding: 8px 12px 9px 16px; }
    #card .name { font-size: 16px; }
    #card .text { font-size: 12px; margin-top: 4px; }
    #card .detail, #card .when { font-size: 11.5px; }
    .bottom { height: 96px; }
    #phases { margin: 5px 14px 0; height: 16px; }
    #phases div { font-size: 9.5px; line-height: 16px; }
    #profile { margin: 3px 14px 0; width: calc(100% - 28px); height: 30px; }
    .ctl { left: 14px; bottom: 6px; }
    .ctl button { font-size: 11px; padding: 3px 8px; }
    .groups { display: none; }
    #logo { left: 14px; bottom: 104px; height: 22px; }
  }
</style></head>
<body>
<div id="map"></div>
<canvas id="trail"></canvas>
<img id="logo" src="__LOGO__" alt="OPDI">
<div class="hud">
  <div class="kicker">One flight, as it happened · <span id="day"></span></div>
  <div class="call" id="call"></div>
  <div class="route" id="route"></div>
  <div class="meta" id="meta"></div>
</div>
<div class="gauges">
  <div class="clock"><span id="clock">--:--:--</span><small>UTC</small></div>
  <div class="read" id="read"></div>
</div>
<div id="feed"></div>
<div id="card"><div class="stripe" id="cstripe"></div>
  <div class="what" id="cwhat"></div><div class="name" id="cname"></div>
  <div class="when" id="cwhen"></div><div class="text" id="ctext"></div>
  <div class="detail" id="cdetail"></div></div>
<div class="bottom">
  <div id="phases"></div>
  <canvas id="profile"></canvas>
  <div class="ctl"><button id="play">Pause</button>
    <button data-speed="0.5">0.5×</button><button data-speed="1">1×</button><button data-speed="2">2×</button><button data-speed="4">4×</button>
    <button id="again">Restart</button>
    <button id="full" title="Full screen (Esc to leave)">⛶ Full screen</button></div>
  <div class="groups">__GROUPS__</div>
</div>
<script>
const D = __DATA__;
const T = D.track.t, LAT = D.track.lat, LON = D.track.lon, ALT = D.track.alt, SPD = D.track.spd;
const END = T[T.length - 1], EV = D.events, T0 = new Date(D.t0 + "Z").getTime();
const MAXALT = Math.max(1000, ...ALT);
const START = D.start || 0, STILL = D.track.still;
let t = START, speed = __SPEED__, playing = true, last = performance.now(), next = 0;
let zoom = 14.5, cardTimer = null, endTimer = null;

const $ = id => document.getElementById(id);
$("day").textContent = D.day;
$("call").textContent = D.flight.callsign || "Flight";
$("route").innerHTML = "<b>" + esc(D.flight.adep) + "</b> " + esc(short(D.flight.adep_name)) +
  "  →  <b>" + esc(D.flight.ades) + "</b> " + esc(short(D.flight.ades_name));
$("meta").textContent = [D.flight.typecode, D.flight.operator].filter(Boolean).join(" · ");

// Longitudes that run on across the date line (179, 181, ...): a line drawn
// from them crosses it the short way instead of going back round the world.
function runOn(lons) {
  const out = lons.slice();
  for (let i = 1; i < out.length; i++) out[i] = out[i - 1] + (((lons[i] - lons[i - 1]) % 360 + 540) % 360 - 180);
  return out;
}
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
function short(name) { return String(name || "").replace(/\s*\([A-Z0-9]{4}\)$/, ""); }
function hms(sec) { const d = new Date(T0 + sec * 1000); return d.toISOString().substr(11, 8); }
function idx(time) { let lo = 0, hi = T.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (T[m] <= time) lo = m; else hi = m - 1; } return lo; }
function at(time) {
  const i = Math.min(idx(time), T.length - 2), span = (T[i + 1] - T[i]) || 1;
  const f = Math.max(0, Math.min(1, (time - T[i]) / span)), L = (a) => a[i] + (a[i + 1] - a[i]) * f;
  const y = Math.sin((LON[i + 1] - LON[i]) * Math.PI / 180) * Math.cos(LAT[i + 1] * Math.PI / 180);
  const x = Math.cos(LAT[i] * Math.PI / 180) * Math.sin(LAT[i + 1] * Math.PI / 180) -
            Math.sin(LAT[i] * Math.PI / 180) * Math.cos(LAT[i + 1] * Math.PI / 180) *
            Math.cos((LON[i + 1] - LON[i]) * Math.PI / 180);
  // Across the date line the short way round: 179°E to 179°W passes 180°.
  const dl = ((LON[i + 1] - LON[i]) % 360 + 540) % 360 - 180;
  const lon = ((LON[i] + dl * f) % 360 + 540) % 360 - 180;
  return { i, lat: L(LAT), lon, alt: L(ALT), spd: L(SPD),
           hdg: (Math.atan2(y, x) * 180 / Math.PI + 360) % 360 };
}
// Flight seconds per real second at 1×: slow on the ground, where events are dense.
function rate(p) { return STILL[p.i] && STILL[Math.min(p.i + 1, T.length - 1)] ? 600
  : 30 + 270 * Math.min(1, p.alt / 32000); }
function targetZoom(alt) { return alt < 50 ? 14.6 : Math.max(5.6, Math.min(13.2, 13.2 - 2.1 * Math.log2(1 + alt / 1500))); }

const map = new maplibregl.Map({ container: "map", style: "__BASEMAP__", center: [LON[0], LAT[0]],
  zoom: 14.5, pitch: 50, attributionControl: { compact: true }, interactive: false });
const planeEl = document.createElement("div");
planeEl.innerHTML = '<svg class="plane" viewBox="0 0 24 24"><path fill="#fff" stroke="__ACCENT__" stroke-width=".8" d="M12 1.5c.9 0 1.4 1 1.4 2.4v5.3l8.1 4.7v2.2l-8.1-2.4v4.6l2.4 1.9v1.8L12 21l-3.8 1v-1.8l2.4-1.9v-4.6L2.5 16.1v-2.2l8.1-4.7V3.9c0-1.4.5-2.4 1.4-2.4z"/></svg>';
const plane = new maplibregl.Marker({ element: planeEl, rotationAlignment: "map", pitchAlignment: "map" })
  .setLngLat([LON[0], LAT[0]]);

const line = (coords) => ({ type: "Feature", geometry: { type: "LineString", coordinates: coords } });
// The flown trail and the event pins are drawn on a canvas over the map,
// projected every frame: they move with the aircraft and never lag behind.
const tc = document.getElementById("trail"), tx = tc.getContext("2d");
function drawTrail(p) {
  const r = devicePixelRatio, w = tc.width = tc.clientWidth * r, h = tc.height = tc.clientHeight * r;
  tx.clearRect(0, 0, w, h); tx.save(); tx.scale(r, r);
  // With the camera tilted, a point beyond the horizon projects to a wild spot
  // on the screen: draw only points that are near the screen and that project
  // back to where they are, and break the line where the track leaves the view.
  const W = tc.clientWidth, H = tc.clientHeight;
  const seen = (lon, lat) => { const q = map.project([lon, lat]);
    if (!isFinite(q.x) || !isFinite(q.y) || q.x < -W || q.x > 2 * W || q.y < -H || q.y > 2 * H) return null;
    const back = map.unproject(q), dl = ((back.lng - lon) % 360 + 540) % 360 - 180;
    return Math.abs(dl) < 0.05 && Math.abs(back.lat - lat) < 0.05 ? q : null; };
  tx.beginPath();
  let pen = false, plon = null, plat = null;
  // Each point on the aircraft's side of the date line, where the map is.
  const put = (lon, lat) => { const q = seen(p.lon + (((lon - p.lon) % 360 + 540) % 360 - 180), lat);
    if (!q) { pen = false; return; }
    if (pen) tx.lineTo(q.x, q.y); else tx.moveTo(q.x, q.y); pen = true; };
  // Over the ocean reports can be hours apart: both ends of such a stretch lie
  // far off the screen, so it is cut into short steps, the way the aircraft
  // flies it, and the steps in view are drawn up to the aircraft.
  const to = (lon, lat) => {
    if (plon !== null) {
      const dl = ((lon - plon) % 360 + 540) % 360 - 180, da = lat - plat;
      const n = Math.ceil(Math.max(Math.abs(dl), Math.abs(da)) / 0.2);
      for (let k = 1; k < n; k++) put(plon + dl * k / n, plat + da * k / n); }
    put(lon, lat); plon = lon; plat = lat; };
  for (let i = 0; i <= p.i; i++) to(LON[i], LAT[i]);
  to(p.lon, p.lat);
  tx.lineCap = "round"; tx.lineJoin = "round";
  tx.strokeStyle = "rgba(0,163,163,0.35)"; tx.lineWidth = 9; tx.stroke();
  tx.strokeStyle = "__ACCENT__"; tx.lineWidth = 3; tx.stroke();
  for (let k = 0; k < next; k++) { const e = EV[k], q = seen(p.lon + (((e.lon - p.lon) % 360 + 540) % 360 - 180), e.lat); if (!q) continue;
    tx.beginPath(); tx.arc(q.x, q.y, e.card ? 7 : 4.5, 0, 2 * Math.PI);
    tx.fillStyle = e.colour; tx.fill();
    tx.lineWidth = e.card ? 2 : 1; tx.strokeStyle = "#fff"; tx.stroke(); }
  tx.restore();
}

seek(START);
// CARTO Dark Matter paints runways and taxiways near-black: bring the airport
// layout out, over a faint fill of the airport grounds.
function airportLayout() {
  const tune = (id, colour, width) => { if (!map.getLayer(id)) return;
    map.setPaintProperty(id, "line-color", colour); map.setPaintProperty(id, "line-width", width); };
  tune("aeroway-runway", "#a7b2c4",
       ["interpolate", ["exponential", 2], ["zoom"], 11, 1.5, 13, 5, 15, 16, 17, 60]);
  tune("aeroway-taxiway", "#66728a",
       ["interpolate", ["exponential", 2], ["zoom"], 13, 0.8, 15, 3, 17, 11]);
  const runway = map.getLayer("aeroway-runway");
  if (runway) map.addLayer({ id: "aerodrome", type: "fill", source: runway.source,
    "source-layer": "landuse",
    filter: ["in", ["get", "kind"], ["literal", ["aerodrome", "apron", "airfield"]]],
    paint: { "fill-color": "#16233a", "fill-opacity": 0.9 } },
    map.getLayer("aeroway-taxiway") ? "aeroway-taxiway" : "aeroway-runway");
}

map.on("load", () => {
  airportLayout();
  const RUN = runOn(LON);
  map.addSource("route", { type: "geojson", data: line(T.map((_, i) => [RUN[i], LAT[i]])) });
  map.addLayer({ id: "route", type: "line", source: "route",
    paint: { "line-color": "#ffffff", "line-opacity": 0.18, "line-width": 1.4, "line-dasharray": [2, 2] } });
  plane.addTo(map);
  requestAnimationFrame(frame);
});

function fire(e) {
  const item = document.createElement("div"); item.className = "item";
  item.innerHTML = "<i style='background:" + e.colour + "'></i><span class='tm'>" + hms(e.t) +
                   "</span><span>" + esc(e.label) + (e.brief ? " <em>" + esc(e.brief) + "</em>" : "") + "</span>";
  $("feed").prepend(item);
  while ($("feed").children.length > 7) $("feed").lastChild.remove();
  if (e.card) showCard(e);
}
function showCard(e) {
  $("cstripe").style.background = e.colour; $("cwhat").textContent = "Flight event";
  $("cname").textContent = e.label;
  $("cwhen").textContent = hms(e.t) + " UTC" + (e.alt > 50 ? " · FL" + String(Math.round(e.alt / 100)).padStart(3, "0") : " · on the ground");
  $("ctext").textContent = e.text; $("cdetail").textContent = e.detail || "";
  $("card").classList.add("on"); clearTimeout(cardTimer);
  cardTimer = setTimeout(() => $("card").classList.remove("on"), 6500);
}
function seek(time) {
  t = Math.max(0, Math.min(END, time)); next = 0;
  while (next < EV.length && EV[next].t <= t) next++;
  $("feed").innerHTML = ""; EV.slice(Math.max(0, next - 7), next).forEach(e => {
    const item = document.createElement("div"); item.className = "item";
    item.innerHTML = "<i style='background:" + e.colour + "'></i><span class='tm'>" + hms(e.t) +
                     "</span><span>" + esc(e.label) + (e.brief ? " <em>" + esc(e.brief) + "</em>" : "") + "</span>"; $("feed").prepend(item); });
  $("card").classList.remove("on");
}

// Phases and the altitude strip.
D.phases.forEach(p => { const d = document.createElement("div");
  d.style.flex = String(Math.max(p.end - p.start, END * 0.04)); d.textContent = p.name; d.dataset.s = p.start;
  d.dataset.e = p.end; $("phases").appendChild(d); });
const cv = $("profile"), cx = cv.getContext("2d");
function drawProfile() {
  const w = cv.width = cv.clientWidth * devicePixelRatio, h = cv.height = cv.clientHeight * devicePixelRatio;
  const X = s => s / END * w, Y = a => h - 4 - a / MAXALT * (h - 14);
  cx.clearRect(0, 0, w, h);
  const area = (upto, fill) => { cx.beginPath(); cx.moveTo(0, h);
    for (let i = 0; i < T.length && T[i] <= upto; i++) cx.lineTo(X(T[i]), Y(ALT[i]));
    // Up to the playhead at the altitude flown there: over a gap in the track
    // (the ocean) the last report can be hours back.
    const end = Math.min(upto, END);
    cx.lineTo(X(end), Y(at(end).alt)); cx.lineTo(X(end), h);
    cx.closePath(); cx.fillStyle = fill; cx.fill(); };
  area(END, "rgba(255,255,255,0.08)"); area(t, "rgba(0,163,163,0.55)");
  EV.forEach(e => { cx.fillStyle = e.colour; cx.globalAlpha = e.t <= t ? 1 : 0.35;
    cx.fillRect(X(e.t) - devicePixelRatio, 0, 2 * devicePixelRatio, e.card ? 9 * devicePixelRatio : 5 * devicePixelRatio); });
  cx.globalAlpha = 1; cx.fillStyle = "#fff"; cx.fillRect(X(t) - devicePixelRatio, 0, 2 * devicePixelRatio, h);
}
cv.addEventListener("click", ev => { const r = cv.getBoundingClientRect(); seek((ev.clientX - r.left) / r.width * END); });

function frame(now) {
  const dt = Math.min(0.1, (now - last) / 1000); last = now;
  let p = at(t);
  if (playing) {
    t = Math.min(END, t + dt * rate(p) * speed);
    while (next < EV.length && EV[next].t <= t) { fire(EV[next]); next++; }
    if (t >= END && !endTimer) endTimer = setTimeout(() => { endTimer = null; seek(START); }, 4000);
  }
  p = at(t);

  plane.setLngLat([p.lon, p.lat]).setRotation(p.hdg);
  zoom += (targetZoom(p.alt) - zoom) * Math.min(1, dt * 1.2);
  map.jumpTo({ center: [p.lon, p.lat], zoom, pitch: p.alt < 50 ? 50 : 32 });
  drawTrail(p);
  $("clock").textContent = hms(t);
  $("read").innerHTML = p.alt < 50 ? "<b>On the ground</b> · " + Math.round(p.spd) + " kt"
    : "<b>FL" + String(Math.round(p.alt / 100)).padStart(3, "0") + "</b> · " + Math.round(p.spd) + " kt";
  [...$("phases").children].forEach(d => d.classList.toggle("on", t >= +d.dataset.s && t < +d.dataset.e));
  drawProfile();
  requestAnimationFrame(frame);
}

$("play").onclick = () => { playing = !playing; $("play").textContent = playing ? "Pause" : "Play"; last = performance.now(); };
$("again").onclick = () => { seek(START); playing = true; $("play").textContent = "Pause"; };
document.querySelectorAll("[data-speed]").forEach(b => {
  b.classList.toggle("on", +b.dataset.speed === speed);
  b.onclick = () => { speed = +b.dataset.speed;
    document.querySelectorAll("[data-speed]").forEach(x => x.classList.toggle("on", x === b)); }; });
window.addEventListener("resize", drawProfile);
// Full screen: the frame allows it. Should a browser refuse, open the page in
// its own tab instead.
const fullBtn = $("full");
// iPhones have no full screen for pages: there the button opens the replay in a
// tab of its own, and in that tab, where it can do nothing more, it is hidden.
const root = document.documentElement;
const goFull = root.requestFullscreen || root.webkitRequestFullscreen;
const framed = window.self !== window.top;
if (!goFull && !framed) fullBtn.style.display = "none";
fullBtn.onclick = () => {
  const fullEl = document.fullscreenElement || document.webkitFullscreenElement;
  if (fullEl) { (document.exitFullscreen || document.webkitExitFullscreen).call(document); return; }
  if (!goFull) { window.open(location.href, "_blank"); return; }
  const asked = goFull.call(root);
  if (asked && asked.catch) asked.catch(() => window.open(location.href, "_blank"));
};
document.addEventListener("webkitfullscreenchange", () => { fullBtn.textContent = fullLabel(); });
const narrow = () => innerWidth <= 640;
const fullLabel = () => (document.fullscreenElement || document.webkitFullscreenElement) ? (narrow() ? "Exit" : "Exit full screen")
                                                    : (narrow() ? "⛶" : "⛶ Full screen");
fullBtn.textContent = fullLabel();
document.addEventListener("fullscreenchange", () => { fullBtn.textContent = fullLabel(); });
window.addEventListener("resize", () => { fullBtn.textContent = fullLabel(); });
</script>
</body></html>"""
