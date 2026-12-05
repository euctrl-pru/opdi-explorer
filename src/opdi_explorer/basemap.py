"""The CARTO basemaps every map draws on, loaded with the project's key.

This key is not a secret like the release's: CARTO basemap keys are meant to be
public. The browser sends it with every tile request, so anyone who opens the
app can see it. Restrict it to the app's domain in CARTO's dashboard.
CARTO adds the key to each tile, font and icon URL inside the style.
"""

CARTO_KEY = "cb1_26a6_1_c0c99e3e59f889dd51fd730d"


def style(name: str) -> str:
    """The URL of a CARTO basemap style (positron, dark-matter, ...) with the key."""
    return f"https://basemaps.cartocdn.com/gl/{name}-gl-style/style.json?key={CARTO_KEY}"
