"""Draw the step banners' texture: faint flight events over Europe.

    python scripts/make_banner.py

Reads the event positions of the showcase flights from the cache and writes
static/banner-events.svg: one dot per event, in the colour of its group.
"""

import random
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opdi_explorer import config, style  # noqa: E402

LONS, LATS = (-15.0, 40.0), (33.0, 63.0)
W, H, X0 = 1200, 300, 300


def main(n: int = 7000) -> None:
    frames = [pd.read_parquet(p, columns=["type", "lat", "lon"])
              for p in sorted(config.CACHE_DIR.glob("*/flight_events__*.parquet"))]
    events = pd.concat(frames).dropna(subset=["lat", "lon"])
    events = events[events.lon.between(*LONS) & events.lat.between(*LATS)]
    random.seed(3)
    rows = events.iloc[sorted(random.sample(range(len(events)), min(n, len(events))))]
    dots = "".join(
        f'<circle cx="{X0 + (r.lon - LONS[0]) / (LONS[1] - LONS[0]) * (W - X0):.0f}" '
        f'cy="{H - (r.lat - LATS[0]) / (LATS[1] - LATS[0]) * H:.0f}" r="1.6" '
        f'fill="{style.colour_of(r.type)}"/>'
        for r in rows.itertuples())
    out = ROOT / "static" / "banner-events.svg"
    out.parent.mkdir(exist_ok=True)
    out.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
                   f'viewBox="0 0 {W} {H}"><g opacity="0.55">{dots}</g></svg>\n')
    print(f"{len(rows):,} events -> {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
