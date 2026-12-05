"""Explorer's look: palette, Plotly template, page styling.

The six hues were validated with the dataviz skill's checker, not eyeballed,
and the same six pass on both surfaces::

    light  #00a3a3,#d1495b,#3d6fd9,#c77d00,#7a4fd0,#3d9a3d  -> all checks pass
    dark   #00a3a3,#d1495b,#3d6fd9,#c77d00,#7a4fd0,#3d9a3d  -> all checks pass

(worst adjacent pair under colour-vision deficiency: ΔE 10.4, target 8.)

Six is the cap the checker passes, and the dictionary has ten event families,
so colour is assigned to six *groups* of families and never cycled. Inside a
group the families differ by marker shape where the chart can draw shapes
(profile, timeline); a map cannot, so there each family is its own legend
entry and names itself on hover.
"""

from typing import Dict

from opdi_explorer import basemap, catalogue

#: Colour group -> hue, in fixed order. Colour follows the group, never the
#: number of groups on screen.
GROUP_COLOUR: Dict[str, str] = {
    "Runway": "#00a3a3",
    "Holding and point merge": "#d1495b",
    "Vertical profile": "#3d6fd9",
    "Ground": "#c77d00",
    "Rings and airspace": "#7a4fd0",
    "Track limits": "#3d9a3d",
}

#: An event type the dictionary does not describe: a neutral, so it never
#: borrows the identity of a real group.
NEUTRAL = "#7a7f87"

#: The accent used for single-series charts and for the flight's track.
ACCENT = "#00a3a3"
#: The OPDI logo's navy: the step banners.
NAVY = "#00376f"
#: Faint event dots of the showcase flights, behind the banner's text.
#: Relative to the app: on Streamlit Cloud the app runs under /~/+/.
BANNER_TEXTURE = "app/static/banner-events.svg"
TRACK = "#4b5563"

#: Family -> marker shape. Two families of one group never share a shape.
FAMILY_SYMBOL: Dict[str, str] = {
    "Take-off and landing": "circle",
    "Other runway events": "diamond",
    "Block times": "square",
    "Airport surface": "circle",
    "Vertical profile": "circle",
    "Distance rings": "circle",
    "Airspace": "diamond",
    "Holding": "circle",
    "Point merge": "diamond",
    "Track limits": "circle",
}

#: Sequential ramp for magnitude (one hue, light to dark).
SEQUENTIAL = [[0.0, "#e6f5f5"], [0.5, "#5cc4c4"], [1.0, "#00696b"]]

#: The basemap of every Plotly map: CARTO Positron, loaded with the key.
MAP_STYLE = basemap.style("positron")


#: Families that wear a colour of their own instead of their group's. Block
#: times share the Ground group with the airport surface events, but are the
#: milestones a flight is timed by, and must not look like one more taxiway.
FAMILY_COLOUR: Dict[str, str] = {
    "Block times": "#111827",
}

#: Families drawn after all others, so nothing covers them.
ON_TOP = ("Block times",)


def colour_of_family(family: str) -> str:
    return FAMILY_COLOUR.get(family) or GROUP_COLOUR.get(
        catalogue.group_of(family), NEUTRAL)


def colour_of(type_: str) -> str:
    """The colour an event type wears on every explorer chart."""
    return colour_of_family(catalogue.family_of(type_))


def symbol_of(type_: str) -> str:
    return FAMILY_SYMBOL.get(catalogue.family_of(type_), "x")


def apply(fig, height: int = 380, legend: bool = True):
    """The explorer template: quiet axes, no chart-junk, room for labels."""
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=28, b=8),
        font=dict(family="Inter, system-ui, sans-serif", size=13),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0,
                    title_text=""),
        hoverlabel=dict(font_size=13),
        bargap=0.25,
    )
    fig.update_xaxes(showgrid=False, zeroline=False, ticks="outside",
                     ticklen=3, tickcolor="rgba(128,128,128,0.4)")
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.18)", zeroline=False)
    return fig


def page_css() -> str:
    """Styling that makes explorer read as a guide, not a dashboard."""
    return f"""
<style>
  /* The step menu sits in a fixed bar across the top of the page. The first
     thing on the page has to start below it: with less room than this the
     step label slides under the menu. */
  .block-container {{ max-width: 1180px; padding-top: 5.2rem;
                      padding-bottom: 4rem; }}
  .ex-step {{ font-size: 0.8rem; letter-spacing: 0.12em;
              text-transform: uppercase; color: {ACCENT}; font-weight: 700;
              margin-bottom: 0.1rem; }}
  .ex-lead {{ font-size: 1.12rem; line-height: 1.6; max-width: 60rem;
              margin: 0.2rem 0 1.4rem 0; }}
  /* Cards: a teal header band, OPDI Explorer's accent. */
  .ex-card {{ border: 1px solid rgba(0,55,111,0.18); border-radius: 14px;
              overflow: hidden; min-height: 9.2rem; margin-bottom: 0.9rem;
              background: #fff; box-shadow: 0 1px 3px rgba(0,55,111,0.08); }}
  .ex-card h4 {{ background: {ACCENT}; color: #fff; margin: 0; padding: 0.6rem 1.2rem;
                 font-weight: 700; font-size: 1.05rem; }}
  .ex-card p {{ margin: 0.85rem 1.2rem 1rem 1.2rem; line-height: 1.55; }}
  /* A tip: one box of text with an inline link (no Streamlit widgets in it). */
  .ex-tip {{ background: rgba(0,163,163,0.08); border-left: 4px solid {ACCENT};
             border-radius: 10px; padding: 0.8rem 1.1rem; margin: 0.4rem 0 1rem 0;
             line-height: 1.55; color: {NAVY}; }}
  .ex-tip a {{ color: {NAVY}; font-weight: 700; text-decoration: none;
               border-bottom: 2px solid {ACCENT}; white-space: nowrap; }}
  /* The numbered parts of "One flight, in both tables". */
  .ex-part {{ display: flex; align-items: baseline; gap: 0.7rem; margin: 1.6rem 0 0.4rem 0;
              font-size: 1.15rem; font-weight: 700; color: {NAVY}; }}
  .ex-part .n {{ flex: none; width: 1.7rem; height: 1.7rem; border-radius: 50%;
                 background: {ACCENT}; color: #fff; font-size: 0.95rem;
                 display: inline-flex; align-items: center; justify-content: center;
                 transform: translateY(0.15rem); }}
  .ex-part em {{ font-style: normal; font-weight: 500; opacity: 0.7; font-size: 1rem; }}
  .ex-nums {{ display: flex; flex-wrap: wrap; gap: 0.8rem;
              margin: 0.4rem 0 1.1rem 0; }}
  .ex-numbox {{ flex: 1 1 9rem; border-radius: 12px; padding: 0.8rem 1rem;
                background: rgba(0,163,163,0.08); }}
  .ex-num {{ font-size: 1.9rem; font-weight: 700; line-height: 1.15; }}
  .ex-numlabel {{ font-size: 0.85rem; opacity: 0.75; }}
  .ex-q {{ font-size: 1.3rem; font-weight: 650; margin: 2.6rem 0 0.3rem 0;
           padding-top: 1.4rem;
           border-top: 1px solid rgba(128,128,128,0.22); }}
  .ex-tag {{ display: inline-block; padding: 0.08rem 0.6rem;
             border-radius: 999px; font-size: 0.8rem; color: white;
             margin-right: 0.45rem; }}
  .ex-flight {{ border-radius: 14px; padding: 1.1rem 1.4rem;
                margin: 1.2rem 0 0.6rem 0;
                background: rgba(0,163,163,0.08);
                border-left: 5px solid {ACCENT}; }}
  .ex-flight .route {{ font-size: 1.9rem; font-weight: 700;
                       line-height: 1.2; }}
  .ex-flight .sub {{ opacity: 0.8; margin-top: 0.25rem; }}
  .ex-table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem;
               margin: 0.3rem 0 0.8rem 0; }}
  .ex-table th {{ text-align: left; font-weight: 600; opacity: 0.7;
                  padding: 0.45rem 0.7rem; white-space: nowrap;
                  border-bottom: 1px solid rgba(128,128,128,0.35); }}
  .ex-table td {{ padding: 0.45rem 0.7rem; vertical-align: top;
                  border-bottom: 1px solid rgba(128,128,128,0.16);
                  line-height: 1.45; }}
  .ex-table td.k {{ white-space: nowrap; font-family: ui-monospace, monospace;
                    font-size: 0.86rem; }}
  .ex-table td.v {{ font-family: ui-monospace, monospace; font-size: 0.86rem;
                    overflow-wrap: anywhere; min-width: 11rem;
                    max-width: 22rem; }}
  /* A tip box in the colours of Streamlit's own blue callout, which cannot
     hold a page link itself. */
  [class*='st-key-tip'] {{ background: rgba(28,131,225,0.1); color: rgb(0,66,128);
                 border-radius: 0.5rem; padding: 1rem 1rem 0.5rem 1rem;
                 gap: 0.5rem; }}
  [class*='st-key-tip'] p {{ margin-bottom: 0; }}
  [class*='st-key-tip'] a {{ padding-left: 0; }}
  [class*='st-key-tip'] a p {{ font-weight: 600; }}
  h2 {{ margin-top: 1.6rem; }}
  h3 {{ margin-top: 1.2rem; }}
  /* The map's credit line belongs in its bottom-right corner. Streamlit
     1.50 does not load the map library's own rules for it, and the credit
     then falls below the map, over the chart under it. */
  .maplibregl-ctrl-bottom-right {{ position: absolute; right: 0; bottom: 0;
                                   z-index: 2; pointer-events: none; }}
  .maplibregl-ctrl-bottom-right > .maplibregl-ctrl {{
      pointer-events: auto; margin: 0 6px 6px 0; font-size: 11px;
      background: rgba(255,255,255,0.8); border-radius: 10px;
      padding-top: 1px; padding-bottom: 1px; padding-left: 8px;
      color: #333; }}
  .maplibregl-ctrl-attrib-button {{ display: none; }}
  /* The step banner: OPDI navy, faint event dots, the tour's timeline. */
  .ex-banner {{ border-radius: 18px; padding: 1.2rem 1.8rem 1.5rem 1.8rem;
                margin: 0 0 0.5rem 0; color: #fff; overflow: hidden;
                background: linear-gradient(90deg, {NAVY} 38%, rgba(0,55,111,0.6) 78%,
                                            rgba(0,55,111,0.4)),
                            url('{BANNER_TEXTURE}') right center / cover no-repeat, {NAVY}; }}
  .ex-progress {{ display: flex; align-items: center; margin-bottom: 1.2rem; }}
  .ex-banner a.ex-dot {{ display: flex; align-items: center; gap: 0.45rem; white-space: nowrap;
                         color: rgba(255,255,255,0.7); text-decoration: none;
                         font-size: 0.82rem; font-weight: 600; }}
  .ex-banner a.ex-dot:hover {{ color: #fff; }}
  .ex-dot i {{ width: 0.75rem; height: 0.75rem; border-radius: 50%; display: inline-block;
               border: 2px solid rgba(255,255,255,0.6); }}
  .ex-dot.done i {{ background: {ACCENT}; border-color: {ACCENT}; }}
  .ex-banner a.ex-dot.on {{ color: #fff; }}
  .ex-dot.on i {{ background: #fff; border-color: #fff;
                  box-shadow: 0 0 0 4px rgba(0,163,163,0.65); }}
  .ex-line {{ flex: 1; min-width: 1rem; height: 2px; margin: 0 0.6rem;
              background: rgba(255,255,255,0.25); }}
  .ex-line.done {{ background: {ACCENT}; }}
  .ex-kicker {{ font-size: 0.75rem; letter-spacing: 0.14em; text-transform: uppercase;
                color: #6fdcdc; font-weight: 700; }}
  .ex-banner h1 {{ color: #fff; font-weight: 800; font-size: 2.5rem; line-height: 1.1;
                   margin: 0.15rem 0 0.4rem 0; padding: 0; }}
  .ex-banner p {{ color: rgba(255,255,255,0.88); font-size: 1.08rem; line-height: 1.55;
                  max-width: 54rem; margin: 0; }}
  /* Phones: the banner's timeline keeps its dots, only the current step named. */
  @media (max-width: 640px) {{
    .ex-banner {{ padding: 0.9rem 1rem 1.1rem 1rem; border-radius: 14px; }}
    .ex-progress {{ margin-bottom: 0.8rem; }}
    .ex-banner a.ex-dot {{ font-size: 0.75rem; }}
    .ex-banner a.ex-dot:not(.on) {{ font-size: 0; gap: 0; }}
    .ex-line {{ margin: 0 0.35rem; }}
    .ex-banner h1 {{ font-size: 1.8rem; }}
    .ex-banner p {{ font-size: 0.95rem; line-height: 1.45; }}
  }}
</style>
"""
