"""Step 1 -- the two tables, one flight in both, then the day and the
release: from one row to all of them."""

import datetime as dt
import html

import pandas as pd
import streamlit as st

from opdi_explorer import config
from opdi_explorer import (cache, catalogue, charts, details, names,
                           replay, tracks, ui)


def _when(value) -> str:
    return "–" if pd.isna(value) else f"{pd.Timestamp(value):%H:%M:%S}"


def _row(f) -> None:
    """The example as its one row of the flight list."""
    route = (f"{html.escape(names.airport(f['adep']))} → "
             f"{html.escape(names.airport(f['ades']))}")
    times = " · ".join(
        f"{label} <b>{_when(f[column])}</b>"
        for label, column in (("off block", "aobt"), ("take-off", "atot"),
                              ("landing", "aldt"), ("in block", "aibt")))
    st.markdown(
        f"<div class='ex-flight'><div class='route'>{route}</div>"
        f"<div class='sub'><b>{html.escape(str(f['flt_id']).strip())}</b>, "
        f"a {html.escape(str(f['typecode']))} of "
        f"{html.escape(str(f['icao_operator']))} · "
        f"<code>flight_id</code> {html.escape(str(f['flight_id']))}</div>"
        f"<div class='sub'>{times} (UTC)</div></div>",
        unsafe_allow_html=True)


def _events(day, f, ev) -> None:
    """The example's rows of the events table: drawn, then listed."""
    events = ev.frame
    track = tracks.clean(cache.load_track(config.CACHE_DIR, day,
                                          f["flight_id"]))
    st.markdown(
        f"**In the flight events table** the same `flight_id` has "
        f"**{len(events)} rows**. Drawn on the flight's track they fall into "
        "place: on the ground at each end, the climb, the cruise and the "
        "descent. Hover a dot for what the event measured.")
    if track is None:
        st.info("No track was saved for this flight: the events alone are "
                "drawn, joined in time order, which is not the path flown.")
    st.plotly_chart(charts.flight_map(track, events, height=460,
                                      width=1000), key="example_map")
    ui.track_note()
    st.plotly_chart(charts.flight_profile(track, events),
                    key="example_profile")
    ui.track_note()
    with st.expander("See all flight events"):
        st.markdown(f"The same `flight_id` has **{len(events)} rows**:")
        ui.table(
            [(_when(e["event_time"]), e["type"], details.measures(e),
              catalogue.event(e["type"]).description,
              "" if pd.isna(e["altitude_ft"])
              else f"{e['altitude_ft']:,.0f}")
             for _, e in events.iterrows()],
            ["time (UTC)", "type", "detail", "what it means",
             "altitude (ft)"],
            ["k", "k", "", "", "k"])
        st.markdown("The query for this flight's events:")
        st.code(ev.sql, language="sql")
    with st.container(key="tip"):
        st.markdown("💡 **Tip:** Select a different day to see another "
                    "sample trajectory (the day picker is at the top right), "
                    "or go to the One flight step for a choice of flights "
                    "each day.")
        if "flight" in ui.PAGES:
            st.page_link(ui.PAGES["flight"], label="Go to One flight →")
    st.caption(
        "Why this flight: of the day's flights followed from stand to stand, "
        "with every milestone found once and in its place, it has the most "
        "kinds of event.")


def _release_span(count: int, built) -> str:
    from_day, to_day = built.get("from_day"), built.get("to_day")
    shown = f"**{count} day{'' if count == 1 else 's'}** shown"
    if from_day and to_day:
        return (f"{shown}, from {dt.date.fromisoformat(from_day):%d %B %Y} "
                f"to {dt.date.fromisoformat(to_day):%d %B %Y}. ")
    if from_day:
        return f"{shown}, from {dt.date.fromisoformat(from_day):%d %B %Y} on. "
    if to_day:
        return f"{shown}, up to {dt.date.fromisoformat(to_day):%d %B %Y}. "
    return f"**{count} days** in the release. "


def _replay(day) -> None:
    """The day's example flight flown again, its events popping up as they happen."""
    example = ui.ask("example_flight", day).frame
    if example.empty:
        return
    f = example.iloc[0]
    track = tracks.clean(cache.load_track(config.CACHE_DIR, day, f["flight_id"]))
    if track is None or len(track) < 2:
        st.info("No track was saved for this day's example flight, so it cannot be "
                "flown again here.")
        return
    events = ui.ask("flight_events", day, f["flight_id"]).frame
    page = replay.html(replay.flight_data(f, track, events),
                       start_speed=1)
    ui.static_frame(replay.publish(page, config.STATIC_DIR), height=660)
    st.caption("The day's example flight flown again from its track and its flight "
               "events: each event appears where and when it happened. Click the "
               "altitude strip to jump.")
    with st.container(key="tip_day"):
        st.markdown("💡 **Tip:** pick another day in the **Day** box above the replay "
                    "to fly another example flight. Each day has its own.")


def render() -> None:
    day = ui.header(
        "start",
        "The Open Performance Data Initiative (OPDI) turns the aircraft "
        "position reports received by the OpenSky Network into two tables "
        "researchers and enthusiasts can download: a <b>worldwide</b> <b>flight list</b> "
        "and a table of <b>flight events</b>. This tour shows what is in each, what "
        "every event means, and what you can work out from them.")
    _replay(day)

    st.subheader("Two tables, one key")
    left, right = st.columns(2)
    left.markdown(
        "<div class='ex-card'><h4>Flight list</h4>"
        "<p><b>One row is one flight.</b> Who flew, from where to where, with "
        "which aircraft, and when it left its stand, took off, landed and "
        "parked.</p></div>", unsafe_allow_html=True)
    right.markdown(
        "<div class='ex-card'><h4>Flight events</h4>"
        "<p><b>One row is one thing that happened to a flight</b>, with its "
        "time and place: a take-off, a level-off, a holding pattern, a "
        "taxiway entered. A flight has dozens.</p></div>",
        unsafe_allow_html=True)
    st.markdown(
        "The two are joined by **`flight_id`**. Every event row also repeats "
        "the columns of its flight, so many questions need the events table "
        "alone. Here is one flight in both.")

    st.subheader("One flight, in both tables")
    example = ui.ask("example_flight", day)
    if example.frame.empty:
        st.info("This day has no flight followed from take-off to landing "
                "with a known operator, so there is no example to show.")
    else:
        f = example.frame.iloc[0]
        st.markdown("**In the flight list** it is one row:")
        _row(f)
        _events(day, f, ui.ask("flight_events", day, f["flight_id"]))

    st.subheader(f"{day:%d %B %Y} in numbers")
    n = ui.ask("day_numbers", day)
    row = n.frame.iloc[0]
    ui.numbers({
        "flights": ui.number(row["flights"]),
        "events": ui.number(row["events"]),
        "airports": ui.number(row["airports"]),
        "aircraft": ui.number(row["aircraft"]),
        "kinds of event": ui.number(row["event_types"]),
    })
    ui.query(n)
    trend = ui.ask("days_trend")
    built = cache.manifest(config.CACHE_DIR)
    st.markdown(
        "And this day is one of " + _release_span(len(trend.frame), built)
        + "Each day has its own pair of files, so it can be read without the "
          "others.")
    ui.chart(charts.days_trend(trend.frame, "flights", "flights"), trend,
             "trend_flights")
    st.caption(
        f"Release `{built.get('release_version') or '?'}`, saved from its "
        f"published files on {str(built.get('built_at', '?'))[:10]}. "
        "Descriptions are the OPDI data dictionary's.")

    st.subheader("The tour")
    for col, (key, title, what) in zip(st.columns(len(ui.STEPS) - 1),
                                       ui.STEPS[1:]):
        with col.container(border=True):
            number = [k for k, _, _ in ui.STEPS].index(key) + 1
            st.markdown(f"**{number}. {title}**")
            st.caption(what)
            if key in ui.PAGES:
                st.page_link(ui.PAGES[key], label="Open →")
    ui.back_next("start")
