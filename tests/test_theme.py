"""The app opens in the light theme, whatever the viewer's system uses."""

import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"


def test_the_default_theme_is_light():
    with CONFIG.open("rb") as f:
        assert tomllib.load(f)["theme"]["base"] == "light"
