"""The OPDI logo heads every page, in a version for the light and the dark
theme."""

import numpy as np
import pytest
import streamlit as st
from PIL import Image

from opdi_explorer import ui

from .test_pages import run_step


def _letters(path):
    """The opaque pixels of the right half: the letters "OPDI"."""
    a = np.asarray(Image.open(path).convert("RGBA")).astype(float)
    right = a[:, a.shape[1] // 2:]
    return right[right[..., 3] > 200][:, :3].mean(axis=1)


@pytest.mark.parametrize("theme, name", [
    ("light", "opdi-logo-light.png"), ("dark", "opdi-logo-dark.png"),
    (None, "opdi-logo-light.png")])
def test_the_logo_follows_the_theme(theme, name):
    assert ui.logo_for(theme).name == name
    assert ui.logo_for(theme).exists()


def test_the_letters_stand_out_in_each_theme():
    assert _letters(ui.logo_for("light")).mean() < 100    # dark on white
    assert _letters(ui.logo_for("dark")).mean() > 200     # light on dark


def test_every_page_shows_the_logo(explorer_cache, monkeypatch):
    shown = []
    monkeypatch.setattr(st, "logo", lambda image, **kw: shown.append(
        (str(image), str(kw.get("icon_image")))))
    at = run_step("start")
    assert not at.exception
    assert shown and "opdi-logo" in shown[0][0]
