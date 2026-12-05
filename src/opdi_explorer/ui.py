"""The pieces every step is built from.

One place for the things that make explorer read the same on every step: the
numbered header with the day picker, the figure with its query underneath,
the row of big numbers, Back and Next.
"""

import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional

import streamlit as st

from opdi_explorer import cache, config, data, style

#: The steps, in order: (key, title, one line on what it holds).
#: `streamlit_app.py` registers a page for each key in `PAGES`, which is how
#: Back/Next find them.
STEPS = [
    ("start", "Start", "The two tables and the day in numbers"),
    ("flight_list", "Flight list", "One row per flight"),
    ("events", "Flight events", "One row per event of a flight"),
    ("flight", "One flight", "A flight on its track, with its events"),
    ("across", "Across flights", "Questions a whole day can answer"),
]
PAGES: Dict[str, object] = {}

_DAY_KEY = "explorer_day"


def days() -> List[dt.date]:
    """Saved days, in order: the first day first, and picked by default."""
    try:
        frame = _load(str(config.CACHE_DIR), "days_trend", (), ()).frame
    except cache.Missing:
        return []
    return sorted((d.date() if hasattr(d, "date") else d
                   for d in frame["day"]))


def has_airports() -> bool:
    """Whether the release the cache was built from had airport positions."""
    return bool(cache.manifest(config.CACHE_DIR).get("has_airports", False))


#: Answers kept in memory, for all visitors together. Bounded: a small host
#: has about 1 GB, and a saved answer is quick to read again.
_KEEP = 100


@st.cache_data(ttl=3600, max_entries=_KEEP, show_spinner=False)
def _load(root: str, name: str, args: tuple, kwargs: tuple) -> data.Result:
    return cache.load(Path(root), name, args, dict(kwargs))


def ask(name: str, *args, **kwargs) -> data.Result:
    """The saved answer of `data.<name>(*args, **kwargs)`.

    Nothing is queried: the answer was saved by `scripts/build_cache.py`.
    One that was not saved stops the page with a message saying so, rather
    than drawing an empty chart.
    """
    try:
        return _load(str(config.CACHE_DIR), name, args,
                     tuple(sorted(kwargs.items())))
    except cache.Missing:
        st.error(f"This answer was not saved when the cache was built: "
                 f"`{name}`. Rebuild it with `scripts/build_cache.py`.")
        st.stop()


#: The OPDI logo: the mark and "OPDI", cut from the full logo, in a version
#: for each theme -- navy letters on the light one, white on the dark one.
ASSETS = Path(__file__).resolve().parent / "assets"
MARK = ASSETS / "opdi-mark.png"


def logo_for(theme: Optional[str]) -> Path:
    """The logo that stands out on the *theme* ("light" or "dark")."""
    return ASSETS / f"opdi-logo-{'dark' if theme == 'dark' else 'light'}.png"


def page_theme(configured: Optional[str], viewer: Optional[str]) -> \
        Optional[str]:
    """The theme the page is shown in: the app's own (`theme.base` in
    `.streamlit/config.toml`) when it sets one, else the viewer's."""
    return configured if configured in ("light", "dark") else viewer


def _configured_theme() -> Optional[str]:
    try:
        return st.get_option("theme.base")
    except Exception:
        return None


def _viewer_theme() -> Optional[str]:
    return getattr(getattr(st.context, "theme", None), "type", None)


def logo() -> None:
    """The logo at the left of the step menu, in the version made for the
    page's background.

    The app is set to the light theme, so a viewer whose system is dark still
    sees a white page: the logo follows the page, not the viewer's system.
    No `icon_image`: without a sidebar Streamlit shows only that one, and the
    letters would be lost.
    """
    theme = page_theme(_configured_theme(), _viewer_theme())
    st.logo(logo_for(theme), size="large")


def static_frame_html(path: str) -> str:
    """A page that sends its frame on to *path*, a file in Streamlit's static
    folder given relative to the app ("app/static/x.html").

    Streamlit's iframe takes a URL only from the domain's root ("/app/..."),
    but on Streamlit Cloud the app runs under /~/+/, and the root shows the
    hosting page instead. This page is embedded as HTML: its relative URL
    resolves against the app's own address, wherever the app is served.
    """
    import json
    target = json.dumps(path)
    return ("<!doctype html><html><head><meta charset='utf-8'><script>"
            f"location.replace(new URL({target}, document.baseURI).href);"
            "</script></head><body style='margin:0;background:#07101f'></body></html>")


def static_frame(path: str, height: int) -> None:
    """Show a page from Streamlit's static folder in a frame on the page."""
    st.iframe(static_frame_html(path), height=height)


def presenting() -> bool:
    """Whether presenter mode is on: the queries under the charts are hidden."""
    return bool(st.session_state.get("present", "present" in st.query_params))


def banner_html(key: str, lead: str, day: Optional[dt.date]) -> str:
    """The step's banner: the tour's timeline, the step number and day, title, lead.

    Each dot links to its step (the first step is the site root). The links
    reload the page, so they carry presenter mode along when it is on.
    """
    import html

    keys = [k for k, _, _ in STEPS]
    index = keys.index(key)
    suffix = "?present" if presenting() else ""
    parts = []
    for i, (k, title, _) in enumerate(STEPS):
        state = "done" if i < index else "on" if i == index else "todo"
        # Relative links: on Streamlit Cloud the app runs under /~/+/, and a
        # link from the domain's root would open the hosting page in the app.
        href = ("./" if k == "start" else k) + suffix
        if i:
            parts.append(f"<b class='ex-line{' done' if i <= index else ''}'></b>")
        parts.append(f"<a class='ex-dot {state}' href='{href}' target='_self'>"
                     f"<i></i>{html.escape(title)}</a>")
    when = f" · {day:%d %b %Y}" if day else ""
    return (f"<div class='ex-banner'><div class='ex-progress'>{''.join(parts)}</div>"
            f"<div class='ex-kicker'>Step {index + 1} of {len(STEPS)}{when}</div>"
            f"<h1>{html.escape(STEPS[index][1])}</h1><p>{lead}</p></div>")


def header(key: str, lead: str) -> Optional[dt.date]:
    """The step's banner, then the day picker and presenter mode.

    Returns the chosen day, or stops the page when the release lists none.
    """
    st.markdown(style.page_css(), unsafe_allow_html=True)
    logo()
    published = days()
    if not published:
        st.markdown(banner_html(key, lead, None), unsafe_allow_html=True)
        st.warning("No saved days were found. Build the cache with "
                   "`scripts/build_cache.py`.")
        st.stop()
    # The widget has its own key per step: Streamlit forgets a widget's value
    # when a page does not draw it, so the chosen day is kept in session state
    # and handed back to each step's picker. A just-changed picker's value is
    # read first, so the banner above it already shows the new day.
    current = st.session_state.get(f"day_{key}", st.session_state.get(_DAY_KEY))
    if current not in published:
        current = published[0]
    st.markdown(banner_html(key, lead, current), unsafe_allow_html=True)
    _, present, picker = st.columns([4, 1.3, 1.3], vertical_alignment="bottom")
    with picker:
        day = st.selectbox(
            "Day", published, index=published.index(current),
            key=f"day_{key}", format_func=lambda d: f"{d:%d %b %Y}",
            help="Everything on this step is computed from this one day's "
                 "files.")
    with present:
        st.session_state["present"] = st.toggle(
            "Presenter mode", value=presenting(), key=f"present_{key}",
            help="Hides the queries under the charts, for presenting. "
                 "Also on with ?present in the address.")
    st.session_state[_DAY_KEY] = day
    return day


def numbers(values: Dict[str, str]) -> None:
    """A row of big numbers with small labels."""
    boxes = "".join(
        f"<div class='ex-numbox'><div class='ex-num'>{value}</div>"
        f"<div class='ex-numlabel'>{label}</div></div>"
        for label, value in values.items())
    st.markdown(f"<div class='ex-nums'>{boxes}</div>", unsafe_allow_html=True)


def table(rows, headers, classes=None) -> None:
    """A small table whose text wraps.

    For tables that are read, not sorted: Streamlit's dataframe keeps every
    cell on one line and cuts a long description off mid-sentence, which is
    the wrong trade for a column of meanings.
    """
    import html

    classes = classes or [""] * len(headers)
    head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(
            f"<td class='{c}'>{html.escape(str(cell))}</td>"
            for cell, c in zip(row, classes)) + "</tr>"
        for row in rows)
    st.markdown(f"<table class='ex-table'><thead><tr>{head}</tr></thead>"
                f"<tbody>{body}</tbody></table>", unsafe_allow_html=True)


def chart(fig, result: Optional[data.Result], key: str,
          note: Optional[str] = None) -> None:
    """A figure, an optional line on how to read it, and its query."""
    st.plotly_chart(fig, key=key)
    if note:
        st.caption(note)
    if result is not None:
        query(result)


def query(result: data.Result, label: str = "Show the query") -> None:
    """The SQL behind an answer, runnable against the downloaded files; hidden
    in presenter mode."""
    if presenting():
        return
    with st.expander(label):
        st.code(result.sql, language="sql")
        st.caption("Runs in DuckDB from the folder that holds the published "
                   "files.")


#: Under every chart that draws a flight's track.
TRACK_NOTE = ("Track: ADS-B reports only, roughly cleaned of sudden jumps. "
              "Events: computed from ADS-B and ADS-C, so one can sit off the "
              "drawn track.")


def track_note() -> None:
    """The small note on where the track and the events come from."""
    st.caption(TRACK_NOTE)


def question(text: str, answer: Optional[str] = None) -> None:
    st.markdown(f"<div class='ex-q'>{text}</div>", unsafe_allow_html=True)
    if answer:
        st.markdown(answer)


def tag(text: str, colour: str) -> str:
    return f"<span class='ex-tag' style='background:{colour}'>{text}</span>"


def back_next(key: str) -> None:
    """Back and Next at the foot of a step."""
    keys = [k for k, _, _ in STEPS]
    i = keys.index(key)
    st.divider()
    left, _, right = st.columns([2, 3, 2])
    if i > 0 and keys[i - 1] in PAGES:
        left.page_link(PAGES[keys[i - 1]],
                       label=f"← {i}. {STEPS[i - 1][1]}")
    if i + 1 < len(keys) and keys[i + 1] in PAGES:
        right.page_link(PAGES[keys[i + 1]],
                        label=f"{i + 2}. {STEPS[i + 1][1]} →")


def number(value, digits: int = 0) -> str:
    """A count as people write it."""
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return "–"
