"""The app answers from the saved cache alone: it runs no query."""

import pytest

from opdi_explorer import read, tracks
from tests.test_pages import STEPS, run_step


def _no_live(*_, **__):
    raise AssertionError("live query")


@pytest.mark.parametrize("step", STEPS)
def test_the_app_runs_no_query(explorer_cache, monkeypatch, step):
    monkeypatch.setattr(read, "query", _no_live)
    monkeypatch.setattr(tracks, "fetch", _no_live)
    at = run_step(step)
    assert not at.exception, [e.value for e in at.exception]
