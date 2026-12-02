"""Showing only the days from a given date on."""

import datetime as dt

import pandas as pd
import pytest

from opdi_explorer import config, release
from opdi_explorer import data, ui

from .conftest import DAY, _serve_cache
from .test_pages import all_text, run_step

EARLIER = dt.date(2026, 4, 3)


@pytest.fixture
def two_days(explorer_release):
    """The release of the other tests, with an earlier day beside it."""
    pub = explorer_release / "published"
    cat = pd.read_parquet(pub / "catalogue.parquet")
    older = cat.iloc[[0]].assign(day=EARLIER, flights=99)
    pd.concat([older, cat]).to_parquet(pub / "catalogue.parquet")
    for kind in ("flight_list", "flight_events"):
        frame = pd.read_parquet(pub / kind / f"{kind}_20260428.parquet")
        frame.assign(dof=EARLIER).to_parquet(
            pub / kind / f"{kind}_20260403.parquet")
    release._catalogue["key"] = None
    return explorer_release


def test_without_the_setting_every_day_is_listed(two_days, monkeypatch):
    assert release.days() == [EARLIER, DAY]
    _serve_cache(two_days, monkeypatch)
    assert ui.days() == [EARLIER, DAY]          # in order, first day first


def test_days_before_the_cut_off_are_left_out_everywhere(two_days,
                                                         monkeypatch):
    monkeypatch.setattr(config, "FROM_DAY", dt.date(2026, 4, 28))
    assert release.days() == [DAY]
    assert list(data.days_trend().frame["day"]) == [DAY]
    _serve_cache(two_days, monkeypatch)
    assert ui.days() == [DAY]


def test_the_cut_off_day_itself_is_kept(two_days, monkeypatch):
    monkeypatch.setattr(config, "FROM_DAY", EARLIER)
    assert release.days() == [EARLIER, DAY]


def test_changing_the_cut_off_is_not_answered_from_memory(two_days,
                                                          monkeypatch):
    assert len(release.days()) == 2
    monkeypatch.setattr(config, "FROM_DAY", dt.date(2026, 4, 28))
    assert len(release.days()) == 1


def test_a_cut_off_after_every_day_stops_the_build(two_days, monkeypatch,
                                                   tmp_path):
    from opdi_explorer import build

    monkeypatch.setattr(config, "FROM_DAY", dt.date(2027, 1, 1))
    with pytest.raises(RuntimeError):
        build.run(tmp_path / "cut", log=lambda *_: None)


def test_the_start_says_which_days_are_shown(two_days, monkeypatch):
    monkeypatch.setattr(config, "FROM_DAY", dt.date(2026, 4, 28))
    _serve_cache(two_days, monkeypatch)
    monkeypatch.setattr(config, "FROM_DAY", None)   # the app has no setting
    at = run_step("start")
    assert not at.exception
    text = all_text(at)
    assert "1 day** shown, from 28 April 2026 on" in text
    assert "28 April 2026 in numbers" in text


def test_the_setting_is_a_date():
    assert config.day_from("2026-07-01", "X") == dt.date(2026, 7, 1)
    assert config.day_from("", "X") is None and config.day_from(None, "X") is None
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        config.day_from("July 2026", "OPDI_EXPLORER_FROM_DAY")


def test_days_after_the_last_day_are_left_out_everywhere(two_days,
                                                         monkeypatch):
    monkeypatch.setattr(config, "TO_DAY", EARLIER)
    assert release.days() == [EARLIER]
    assert list(data.days_trend().frame["day"]) == [EARLIER]


def test_the_last_day_itself_is_kept(two_days, monkeypatch):
    monkeypatch.setattr(config, "TO_DAY", DAY)
    assert release.days() == [EARLIER, DAY]


def test_changing_the_last_day_is_not_answered_from_memory(two_days,
                                                           monkeypatch):
    assert len(release.days()) == 2
    monkeypatch.setattr(config, "TO_DAY", EARLIER)
    assert len(release.days()) == 1


def test_the_start_says_the_first_and_last_day_shown(two_days, monkeypatch):
    monkeypatch.setattr(config, "FROM_DAY", EARLIER)
    monkeypatch.setattr(config, "TO_DAY", EARLIER)
    _serve_cache(two_days, monkeypatch)
    monkeypatch.setattr(config, "FROM_DAY", None)   # the app has no setting
    monkeypatch.setattr(config, "TO_DAY", None)
    at = run_step("start")
    assert not at.exception
    assert "1 day** shown, from 03 April 2026 to 03 April 2026" in all_text(at)


def test_the_day_picker_opens_on_the_first_day(two_days, monkeypatch):
    from tests.test_pages import run_step

    _serve_cache(two_days, monkeypatch)
    at = run_step("start")
    box = [s for s in at.selectbox if s.label == "Day"][0]
    assert box.value == EARLIER
    assert list(box.options)[0].startswith("03 Apr")
