# Flight replay, step timeline, presenter mode — design

Agreed in conversation on 2026-12-05. Brings the presentation features built for
adrr-preview to OPDI Explorer, in OPDI's own look.

## 1. Flight replay (Start page hero)

The day's example flight, animated from the committed cache (its track in
`cache/<day>/tracks/`, its events in `flight_events`). No new data is read.

- The aircraft moves along its track; the flown part is drawn in teal over the
  faint full path, on CARTO Dark Matter (keyed, `basemap.py`).
- The camera follows it: close on the ground, pulled back with altitude.
- Every event drops a pin in its family's colour when the aircraft passes it,
  and enters a running event log. Milestones (block times, line-up, take-off
  roll, take-off, top of climb and descent, FIR crossings, holdings, threshold,
  landing, runway vacated) also pop up a card: what the event means
  (catalogue) and what it measured (`details.measures`).
- An altitude strip with event ticks and a playhead (click to jump), and the
  phases taxi-out, climb, cruise, descent, taxi-in with the current one lit.
- Playback is time-warped by altitude (slow on the ground where events are
  dense, fast in cruise); speed buttons 1×, 2×, 4×; starts at 2×.
- Events without a position are placed on the track at their time.
- Served as a self-contained page from Streamlit's static folder
  (`server.enableStaticServing`), one per day: `static/replay-<hash>.html`.

## 2. Step banner with timeline

Each step opens with an OPDI-navy (#00376f, the logo's) banner: the tour's
timeline Start → Flight list → Flight events → One flight → Across flights
(done, current, to come; clickable), "Step N of 5 · <day>", title, lead. Teal
accents. Texture: faint event dots of the showcase flights, coloured by group
(`static/banner-events.svg`, drawn from the cache by `scripts/make_banner.py`).
The day picker stays, below the banner at the right.

## 3. Presenter mode

A switch beside the day picker (or `?present`) hides every "Show the query"
expander. Banner links carry it along.

## Constraints

- The app still reads only `cache/` (plus the static pages it writes).
- Existing page tests keep passing: "Step N of 5" text, a "Day" picker.
