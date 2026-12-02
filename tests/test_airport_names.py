"""An airport is named, not only coded: "London Heathrow (EGLL)"."""

import pytest

from opdi_explorer import data, names


def test_the_release_gives_every_airport_its_name(explorer_release):
    frame = data.airport_names().frame.set_index("airport")
    assert frame.loc["EGLL", "name"] == "London Heathrow Airport"


def test_without_an_airports_table_there_are_no_names(
        explorer_release_no_airports):
    assert data.airport_names().frame.empty


@pytest.mark.parametrize("name, short", [
    ("Brussels Airport", "Brussels"),
    ("Toronto Pearson International Airport", "Toronto Pearson"),
    ("London Heathrow Airport", "London Heathrow"),
    ("Zürich Airport", "Zürich"),
    ("Airport", "Airport"),
    ("Birmingham", "Birmingham"),
])
def test_a_name_loses_its_airport(name, short):
    assert names.short(name) == short


def test_a_code_is_shown_with_its_name(explorer_cache):
    assert names.airport("EGLL") == "London Heathrow (EGLL)"
    assert names.airport("ZZZZ") == "ZZZZ"          # not in the table
    assert names.airport(None) == ""
    assert names.airport("  EDDF ") == "Frankfurt am Main (EDDF)"


def test_a_frame_column_of_codes_is_named(explorer_cache):
    import pandas as pd

    f = pd.DataFrame({"airport": ["EGLL", "ZZZZ", None], "n": [1, 2, 3]})
    out = names.labelled(f, "airport")
    assert list(out["airport"])[:2] == ["London Heathrow (EGLL)", "ZZZZ"]
    assert list(f["airport"])[0] == "EGLL"             # the original kept


def test_without_names_the_codes_stay(explorer_cache_no_airports):
    assert names.airport("EGLL") == "EGLL"


def test_event_details_name_their_airport(explorer_cache):
    import pandas as pd

    from opdi_explorer import details

    e = pd.Series({"type": "ATOT", "info": '{"runway": "25R", '
                                          '"apt_icao": "EDDF"}',
                   "flt_id": "DLH900", "adep": "EDDF", "ades": "EGLL"})
    assert details.measures(e) == "runway 25R at Frankfurt am Main (EDDF)"
    assert ("DLH900 Frankfurt am Main (EDDF) → London Heathrow (EGLL)"
            in details.hover(e))


@pytest.mark.parametrize("step, shown", [
    ("start", "Frankfurt am Main (EDDF)"),
    ("flight_list", "London Heathrow (EGLL)"),
    ("flight", "Frankfurt am Main (EDDF)"),
    ("across", "London Heathrow (EGLL)"),
])
def test_every_step_names_its_airports(explorer_cache, step, shown):
    from tests.test_pages import all_text, run_step

    at = run_step(step)
    assert not at.exception, [e.value for e in at.exception]
    labels = [str(o) for s in at.selectbox for o in s.options]
    charts = " ".join(c.proto.spec for c in at.get("plotly_chart"))
    assert shown in all_text(at) + " ".join(labels) + charts
