"""OPDI Explorer: a guided tour of the published flight list and flight events.

Run with `streamlit run streamlit_app.py`. It serves the answers saved in
`cache/` by `scripts/build_cache.py` and reads nothing else; see README.md.
"""

import sys
from pathlib import Path

# The package lives under `src/`. Put it on the path so the app runs from a
# plain checkout, without an install step.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import streamlit as st  # noqa: E402

from opdi_explorer import cache, config, style, ui  # noqa: E402
from opdi_explorer.steps import (  # noqa: E402
    across, events, flight, flight_list, start,
)

st.set_page_config(page_title="OPDI Explorer", page_icon=str(ui.MARK), layout="wide",
                   initial_sidebar_state="collapsed")

if not cache.exists(config.CACHE_DIR):
    st.markdown(style.page_css(), unsafe_allow_html=True)
    ui.logo()
    st.title("OPDI Explorer")
    st.info(
        "Explorer shows answers saved from a release, and none are saved in "
        f"`{config.CACHE_DIR.name}/`. Build them on a machine that has the "
        "release's key:\n\n"
        "```\n"
        "python scripts/build_cache.py\n"
        "```\n\n"
        "See the README.")
    st.stop()

_RENDER = {"start": start.render, "flight_list": flight_list.render,
           "events": events.render, "flight": flight.render,
           "across": across.render}

pages = []
for number, (key, title, _) in enumerate(ui.STEPS, start=1):
    page = st.Page(_RENDER[key], title=f"{number} {title}", url_path=key,
                   default=(key == "start"))
    ui.PAGES[key] = page
    pages.append(page)

st.navigation(pages, position="top").run()
