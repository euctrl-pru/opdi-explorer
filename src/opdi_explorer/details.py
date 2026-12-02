"""What one event measured, in words: for tables, and for the hover of every
event drawn on a map or a chart."""

import json

import pandas as pd

from opdi_explorer import names


def info(event) -> dict:
    """`info` as a dict; empty when it is anything else.

    `info` is JSON text in principle. Empty text, text that is not JSON, and
    JSON that is not an object (a list, a number, `null`) all mean the same
    here: no details.
    """
    try:
        parsed = json.loads(event["info"]) if event["info"] else {}
    except (TypeError, ValueError, KeyError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def num(value, default: float = 0.0) -> float:
    """A JSON number as a float; a missing or `null` one is the default."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _given(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    try:
        return not pd.isna(value)
    except (TypeError, ValueError):
        return True


def _at(text: str, airport) -> str:
    return f"{text} at {names.airport(airport)}" if _given(airport) else text


def measures(event) -> str:
    """The measurements an event carries, in words; empty when none."""
    i = info(event)
    t = event["type"]
    if t == "holding-end":
        return (f"{i.get('pattern', 'holding')}, "
                f"{i.get('circuits', '?')} circuits, "
                f"{num(i.get('duration_s')) / 60:.0f} minutes, "
                f"{i.get('distance_nm', '?')} NM")
    if t == "go-around":
        return (f"lowest {i.get('low_height_ft', '?')} ft above the "
                f"airport, then up to {i.get('recovery_roc_ft_min', '?')} "
                "ft/min")
    if t == "pms-leg-exit":
        return (f"{i.get('distance_nm', '?')} NM along the leg in "
                f"{num(i.get('duration_s')):.0f} s, merge point "
                f"{i.get('merge_point', '?')}")
    if t == "runway-crossing-entry":
        return f"crossing runway {i.get('runway', '?')}"
    if t in ("entry-deicing_pad", "exit-deicing_pad"):
        minutes = round(num(i.get('opdi_time_in_use_s')) / 60)
        return f"{minutes} minute{'' if minutes == 1 else 's'} on the pad"
    if t == "xing-fir":
        return f"{i.get('fir_from', '?')} to {i.get('fir_to', '?')}"
    if t.startswith("xing-") and t.endswith("nm") and "direction" in i:
        text = f"{i['direction']}, {num(i.get('bearing')):.0f}°"
        airport = i.get("apt_icao")
        return (f"{text} from {names.airport(airport)}" if _given(airport)
                else text)
    if "runway" in i:
        return _at(f"runway {i['runway']}", i.get("apt_icao"))
    if "stand" in i:
        return _at(f"stand {i['stand']}", i.get("apt_icao"))
    if "osm_aeroway" in i:
        area = str(i["osm_aeroway"]).replace("_", " ")
        if _given(i.get("osm_ref")):
            area += f" {i['osm_ref']}"
        return _at(area, i.get("osm_airport"))
    if "level_ft" in i:
        return f"level {num(i['level_ft']):,.0f} ft"
    return ""


def _flight(event) -> str:
    name = str(event.get("flt_id") or "").strip()
    if not name:
        return ""
    ends = [event.get("adep"), event.get("ades")]
    if any(_given(e) for e in ends):
        name += " " + " → ".join(names.airport(e) if _given(e) else "?"
                                 for e in ends)
    return name


def hover(event) -> str:
    """The lines shown when the pointer is on an event, joined by `<br>`:
    the flight (when the row names one), what was measured, and the
    altitude, distance and time into the flight."""
    where = []
    if _given(event.get("altitude_ft")):
        where.append(f"{num(event['altitude_ft']):,.0f} ft")
    if _given(event.get("distance_flown_nm")):
        where.append(f"{num(event['distance_flown_nm']):,.0f} NM flown")
    if _given(event.get("time_passed_s")):
        minutes = int(num(event["time_passed_s"]) // 60)
        where.append(f"{minutes // 60}:{minutes % 60:02d} after first seen")
    lines = [_flight(event), measures(event), " · ".join(where)]
    if event.get("placed") is True:
        lines.append("drawn where the aircraft was at that time: the event "
                     "has no position of its own")
    return "<br>".join(line for line in lines if line)
