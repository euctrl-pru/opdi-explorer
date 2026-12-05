"""The step banner with the tour's timeline, and presenter mode."""
import datetime as dt

from streamlit.testing.v1 import AppTest

from opdi_explorer import config, style, ui
from tests.test_pages import all_text, run_step

DAY = dt.date(2026, 4, 28)


def test_banner_marks_the_current_step():
    html = ui.banner_html("events", "One row is one event.", DAY)
    assert html.count("class='ex-dot") == 5
    assert "ex-dot done" in html and "ex-dot on" in html and "ex-dot todo" in html
    assert "<h1>Flight events</h1>" in html and "One row is one event." in html
    assert "Step 3 of 5 · 28 Apr 2026" in html
    # Relative: on Streamlit Cloud the app runs under /~/+/, and a link from the
    # domain's root would load the hosting page inside the app.
    assert "href='flight_list' target='_self'" in html and "href='./' target='_self'" in html
    assert "href='/" not in html


def test_banner_links_keep_presenter_mode(monkeypatch):
    monkeypatch.setattr(ui, "presenting", lambda: True)
    html = ui.banner_html("events", "lead", DAY)
    assert "href='flight?present'" in html and "href='./?present'" in html


def test_banner_wears_opdi_navy_and_teal():
    css = style.page_css()
    assert style.NAVY == "#00376f" and ".ex-banner" in css and style.NAVY in css
    assert style.ACCENT in css[css.index(".ex-dot.done"):][:120]


def test_presenter_mode_hides_the_queries(explorer_cache):
    at = AppTest.from_string("from opdi_explorer.steps import flight_list\nflight_list.render()\n",
                             default_timeout=120)
    at.session_state["present"] = True
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not [e for e in at.expander if "query" in e.label.lower()]


def test_queries_shown_by_default(explorer_cache):
    at = run_step("flight_list")
    assert [e for e in at.expander if "query" in e.label.lower()]


def test_start_shows_the_replay(explorer_cache):
    at = run_step("start")
    assert not at.exception, [e.value for e in at.exception]
    pages = list(config.STATIC_DIR.glob("replay-*.html"))
    assert len(pages) == 1 and "maplibregl" in pages[0].read_text()
    assert "Step 1 of 5" in all_text(at)


def test_start_tip_says_another_day_flies_another_flight(explorer_cache):
    text = all_text(run_step("start"))
    assert "pick another day" in text.lower() and "another example flight" in text.lower()


def test_banner_has_a_phone_layout():
    css = style.page_css()
    phone = css[css.index("@media (max-width: 640px)"):]
    assert ".ex-banner" in phone and ".ex-dot" in phone


def test_start_lead_says_worldwide():
    from opdi_explorer.steps import start
    import inspect
    src = inspect.getsource(start.render)
    assert "<b>worldwide</b> <b>flight list</b>" in src



def test_static_files_are_addressed_relative_to_the_app():
    css = style.page_css()
    assert "url('app/static/" in css and "url('/app" not in css


def test_static_page_frame_resolves_inside_the_app():
    page = ui.static_frame_html("app/static/replay-x.html")
    assert "app/static/replay-x.html" in page and "/app/static" not in page
    assert "location.replace" in page and "document.baseURI" in page


def test_cards_have_a_teal_header_band():
    css = style.page_css()
    card = css[css.index(".ex-card {"):css.index("}", css.index(".ex-card {"))]
    assert "border-top" not in card
    head = css[css.index(".ex-card h4"):css.index("}", css.index(".ex-card h4"))]
    assert style.ACCENT in head and "#fff" in head


def test_start_shows_one_tip_and_two_numbered_parts(explorer_cache):
    at = run_step("start")
    md = [m.value for m in at.markdown]
    tips = [m for m in md if "<div class='ex-tip'>" in m]
    assert len(tips) == 1
    assert "another example flight." in tips[0]
    assert "One flight" not in tips[0] and "top right" not in tips[0]
    parts = [m for m in md if "<div class='ex-part'>" in m]
    assert len(parts) == 2 and "In the flight list" in parts[0] and "In the flight events table" in parts[1]
    assert not [b for b in at.get("page_link") if "One flight" in str(b.proto)]
