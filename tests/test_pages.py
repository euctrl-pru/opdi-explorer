"""The five steps run, top to bottom, against a local release."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from opdi_explorer import config

EXPLORER = Path(__file__).resolve().parents[1] / "streamlit_app.py"
STEPS = ["start", "flight_list", "events", "flight", "across"]


def run_step(step: str) -> AppTest:
    at = AppTest.from_string(
        f"from opdi_explorer.steps import {step}\n"
        f"{step}.render()\n", default_timeout=120)
    return at.run()


def all_text(at: AppTest) -> str:
    parts = []
    for kind in ("markdown", "caption", "info", "warning", "header",
                 "subheader", "title"):
        parts += [str(e.value) for e in at.get(kind)]
    for df in at.dataframe:
        parts.append(df.value.to_string())
    return "\n".join(parts)


def pick(at: AppTest, label: str, value) -> AppTest:
    box = [s for s in at.selectbox if s.label == label][0]
    return box.set_value(value).run()


@pytest.mark.parametrize("step", STEPS)
def test_every_step_opens(explorer_cache, step):
    at = run_step(step)
    assert not at.exception, [e.value for e in at.exception]


def test_the_entry_script_opens_on_the_first_step(explorer_cache):
    at = AppTest.from_file(str(EXPLORER), default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Step 1 of 5" in all_text(at)




def test_the_start_shows_the_day_in_numbers_and_one_flight(explorer_cache):
    text = all_text(run_step("start"))
    assert "28 April 2026 in numbers" in text
    assert "One row is one flight" in text
    # The example flight's first events come with their meaning.
    assert "The first position report of the track." in text


def test_the_flight_list_step_explains_every_column_group(explorer_cache):
    at = run_step("flight_list")
    text = all_text(at)
    assert "Unique identifier of the flight." in text
    assert "London Heathrow (EGLL)" in text
    assert [t.label for t in at.tabs][:2] == [
        "Identity", "Route and how the airports were found"]


def test_every_chart_offers_its_query(explorer_cache):
    at = run_step("flight_list")
    assert sum(e.label == "Show the query" for e in at.expander) >= 6
    assert any("flight_list/flight_list_20260428.parquet" in c.value
               for c in at.code)


def test_a_release_without_airports_still_renders_the_flight_list_step(
        explorer_cache_no_airports):
    at = run_step("flight_list")
    assert not at.exception
    assert "no table of airport positions" in all_text(at)


def test_choosing_an_event_type_explains_it(explorer_cache):
    at = run_step("events")
    at = pick(at, "Family", "Holding")
    at = pick(at, "Event type", "holding-end")
    assert not at.exception, [e.value for e in at.exception]
    text = all_text(at)
    assert "Last turning sample of the pattern" in text
    assert "Number of loops" in text              # the meaning of `circuits`
    assert "racetrack" in text                    # ...and its real value


def test_every_family_present_can_be_opened(explorer_cache):
    from opdi_explorer import catalogue

    at = run_step("events")
    for family in catalogue.FAMILIES:
        at = pick(at, "Family", family)
        assert not at.exception, (family, [e.value for e in at.exception])


def test_a_family_with_no_events_on_the_day_says_so(
        explorer_cache_no_point_merge):
    at = pick(run_step("events"), "Family", "Point merge")
    assert not at.exception
    assert any("No event of this family" in i.value for i in at.info)


def test_a_type_missing_from_the_catalogue_is_shown_not_broken(
        explorer_cache):
    at = pick(run_step("events"), "Family", "Not described yet")
    assert not at.exception, [e.value for e in at.exception]
    text = all_text(at)
    assert "xing-tma" in text
    assert "not yet in the data dictionary" in text
    assert "LONDON" in text                       # its raw field still shown


def test_a_showcase_flight_draws_its_track_with_its_events(explorer_cache):
    at = run_step("flight")       # first category, first flight: H1
    assert not at.exception, [e.value for e in at.exception]
    assert len(at.get("plotly_chart")) >= 4       # map, profile, timeline, close-up
    text = all_text(at)
    assert "DLH900" in text and "Close-ups" in text
    assert "racetrack, 2.0 circuits, 10 minutes" in text
    assert not any("events alone" in i.value for i in at.info)


def test_every_showcase_category_opens(explorer_cache):
    from opdi_explorer import data

    at = run_step("flight")
    for category in data.SHOWCASE:
        at = pick(at, "Flights with a…", category)
        assert not at.exception, (category, [e.value for e in at.exception])


def test_a_flight_across_midnight_gets_its_track(explorer_cache):
    at = pick(run_step("flight"), "Flights with a…", "Long haul")
    assert not at.exception
    assert "BAW117" in all_text(at)
    assert not any("events alone" in i.value for i in at.info)




def test_a_day_with_no_point_merge_says_so(explorer_cache_no_point_merge):
    at = run_step("across")
    assert not at.exception
    assert any("No point-merge leg" in i.value for i in at.info)


def test_the_across_step_answers_with_numbers(explorer_cache):
    text = all_text(run_step("across"))
    assert "Where do aircraft hold before landing" in text
    # One holding before landing (H1 into Heathrow); the training flight's
    # two holds are not before a landing and are not counted here.
    assert "1 holding before landing" in text


def test_without_a_cache_explorer_says_how_to_build_it(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "empty")
    at = AppTest.from_file(str(EXPLORER), default_timeout=60).run()
    assert not at.exception
    assert any("scripts/build_cache.py" in m.value for m in at.info)


def test_a_flight_without_a_saved_track_falls_back_to_the_events(
        explorer_cache_no_tracks):
    at = run_step("flight")
    assert not at.exception, [e.value for e in at.exception]
    assert any("No track was saved" in i.value and "events alone" in i.value
               for i in at.info)
    assert len(at.get("plotly_chart")) >= 3


def test_the_flight_step_offers_no_search(explorer_cache):
    at = run_step("flight")
    assert not [r for r in at.radio if r.label == "Find a flight"]
    assert not at.text_input


def test_a_category_with_no_flights_says_so(explorer_cache_no_point_merge):
    at = pick(run_step("flight"), "Flights with a…", "Point merge")
    assert not at.exception
    assert any("No such flight" in i.value for i in at.info)


def _pickers(at):
    return [w for w in list(at.selectbox) + list(at.radio)]


def _walk(at, step, done=(), depth=0):
    """Choose every option of every picker, and of every picker that choice
    brings up, so no reachable answer goes untried."""
    labels = [w.label for w in _pickers(at) if w.label not in done]
    for label in labels:
        widget = next((w for w in _pickers(at) if w.label == label), None)
        if widget is None:
            continue
        for option in list(widget.options):
            widget = next((w for w in _pickers(at) if w.label == label), None)
            if widget is None or option not in widget.options:
                break
            at = widget.set_value(option).run()
            where = (step, label, option)
            assert not at.exception, (where, [e.value for e in at.exception])
            assert not at.error, (where, [e.value for e in at.error])
            if depth < 3:
                at = _walk(at, step, set(done) | set(labels), depth + 1)
    return at


def test_every_picker_option_has_an_answer(explorer_cache):
    """Every option of every picker, on every step, was saved."""
    for step in STEPS:
        _walk(run_step(step), step)


def test_the_ring_chart_on_a_day_without_40nm_draws_nothing_not_an_error(
        explorer_release, state_vectors, monkeypatch):
    import pandas as pd

    from .conftest import _serve_cache

    path = (explorer_release / "published" / "flight_events"
            / "flight_events_20260428.parquet")
    events = pd.read_parquet(path)
    events["type"] = events["type"].replace("xing-40nm", "xing-50nm")
    events.to_parquet(path)
    _serve_cache(explorer_release, monkeypatch)
    at = _walk(run_step("events"), "events")
    assert not at.exception


def test_the_flight_page_says_only_some_flights_are_offered(explorer_cache):
    from opdi_explorer import build

    text = all_text(run_step("flight"))
    assert "a selection" in text
    assert f"{build.MAX_SHOWCASE_FLIGHTS} flights" in text


def test_the_flight_list_step_no_longer_asks_how_each_end_is_found(
        explorer_cache):
    from opdi_explorer import build

    at = run_step("flight_list")
    assert "each end of a flight" not in all_text(at)
    assert "airport_sources" not in build.PER_DAY


def test_the_start_is_for_researchers_and_enthusiasts(explorer_cache):
    text = all_text(run_step("start"))
    assert "researchers and enthusiasts can download" in text
    assert "anyone" not in text


def test_the_start_draws_the_example_on_a_map_and_in_height(explorer_cache):
    """The day's example (H1) on its track, and its altitude over time, both
    with the events on them."""
    at = run_step("start")
    assert not at.exception, [e.value for e in at.exception]
    charts = at.get("plotly_chart")
    assert len(charts) >= 3            # map, height, and the days of the release
    text = all_text(at)
    assert "DLH900" in text
    assert not any("events alone" in i.value for i in at.info)


def test_the_start_keeps_every_event_of_the_example_in_one_block(
        explorer_cache):
    at = run_step("start")
    assert not at.exception, [e.value for e in at.exception]
    block = [e for e in at.expander if e.label == "See all flight events"]
    assert len(block) == 1
    inside = "\n".join(str(m.value) for m in block[0].markdown)
    assert "22 rows" in inside                       # H1's events, all of them
    assert inside.count("<tr>") == 22 + 1            # and the header
    # What each event measured, as in the hovers.
    assert "runway 25R at Frankfurt am Main (EDDF)" in inside
    assert "taxiway N at Frankfurt am Main (EDDF)" in inside
    assert "racetrack, 2.0 circuits, 10 minutes, 30.0 NM" in inside
    assert any("flight_events" in c.value for c in block[0].code)


def test_every_track_chart_notes_its_source_and_the_events_theirs(
        explorer_cache):
    """One small note under each chart that draws the track: the map and
    the height on Start; the map, the height and each close-up on Flight."""
    from opdi_explorer import ui

    for step, charts_with_track in (("start", 2), ("flight", 3)):
        at = run_step(step)
        notes = [c for c in at.caption if c.value == ui.TRACK_NOTE]
        assert len(notes) >= charts_with_track
        assert "ADS-B reports only" in ui.TRACK_NOTE
        assert "ADS-B and ADS-C" in ui.TRACK_NOTE


def test_the_start_suggests_another_day_for_another_trajectory(
        explorer_cache):
    text = all_text(run_step("start"))
    assert "Select a different day to see another sample trajectory" in text
    assert "One flight step" in text
