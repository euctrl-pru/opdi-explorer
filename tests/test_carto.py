"""Every CARTO basemap is loaded with the project's key."""
import re
from pathlib import Path

from opdi_explorer import basemap, style

KEY = "cb1_26a6_1_c0c99e3e59f889dd51fd730d"
SRC = Path(__file__).resolve().parent.parent / "src"


def test_key_and_style_url():
    assert basemap.CARTO_KEY == KEY
    assert basemap.style("positron") == (
        f"https://basemaps.cartocdn.com/gl/positron-gl-style/style.json?key={KEY}")


def test_plotly_maps_use_keyed_style():
    assert style.MAP_STYLE == basemap.style("positron")


def test_no_carto_url_or_style_name_without_the_key():
    for path in list(SRC.rglob("*.py")) + [SRC.parent / "streamlit_app.py"]:
        text = path.read_text()
        assert '"carto-' not in text, f"{path}: Plotly's built-in CARTO style loads without the key"
        for url in re.findall(r"https://basemaps\.cartocdn\.com[^\"' ]*", text):
            assert "{" in url or "key=" in url, f"{path}: {url}"
