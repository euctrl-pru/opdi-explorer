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


@pytest.mark.parametrize("configured, viewer, name", [
    # The app's own theme wins: it is the background the logo is shown on.
    ("light", "dark", "opdi-logo-light.png"),
    ("light", None, "opdi-logo-light.png"),
    ("dark", "light", "opdi-logo-dark.png"),
    # With no theme set, the page follows the viewer, and so does the logo.
    (None, "dark", "opdi-logo-dark.png"),
    (None, None, "opdi-logo-light.png"),
])
def test_the_logo_follows_the_theme_the_page_is_shown_in(configured, viewer,
                                                         name):
    assert ui.logo_for(ui.page_theme(configured, viewer)).name == name


def test_a_dark_system_still_gets_dark_letters_on_the_light_app(
        explorer_cache, monkeypatch):
    """The app is set to the light theme; a viewer whose system is dark sees
    it light, and must get the logo with dark letters."""
    shown = []
    monkeypatch.setattr(st, "logo", lambda image, **kw: shown.append(
        str(image)))
    monkeypatch.setattr(ui, "_viewer_theme", lambda: "dark")
    at = run_step("start")
    assert not at.exception
    assert shown and shown[0].endswith("opdi-logo-light.png")
