"""Airports by name: "London Heathrow (EGLL)", not "EGLL" alone.

The names are OurAirports' (ourairports.com), from the release's airports
table, saved in the cache by the build as the `airport_names` answer. Without
it, or for a code it does not know, the code is shown alone.
"""

import functools
import re
from pathlib import Path
from typing import Dict, Optional

import pandas as pd

from opdi_explorer import cache, config

#: Words at the end of a name that say only that it is an airport.
_SUFFIX = re.compile(r"\s+(international\s+)?(airport|airfield|aerodrome)$",
                     re.IGNORECASE)


def short(name: str) -> str:
    """*name* without a trailing "(International) Airport": "Brussels
    Airport" is "Brussels". A name that is nothing but that stays as it is."""
    name = str(name).strip()
    cut = _SUFFIX.sub("", name).strip()
    return cut or name


@functools.lru_cache(maxsize=8)
def _table(root: str) -> Dict[str, str]:
    try:
        frame = cache.load(Path(root), "airport_names", (), {}).frame
    except cache.Missing:
        return {}
    return {str(a): short(n) for a, n in zip(frame["airport"], frame["name"])}


def name_of(code) -> Optional[str]:
    """The short name of airport *code*, or `None` when it is not known."""
    if code is None or (not isinstance(code, str) and pd.isna(code)):
        return None
    return _table(str(config.CACHE_DIR)).get(str(code).strip())


def airport(code) -> str:
    """ "London Heathrow (EGLL)"; the code alone when its name is not known,
    and an empty text for no code at all."""
    if code is None or (not isinstance(code, str) and pd.isna(code)):
        return ""
    code = str(code).strip()
    name = name_of(code)
    return f"{name} ({code})" if name else code


def labelled(frame: pd.DataFrame, *columns: str) -> pd.DataFrame:
    """A copy of *frame* with the airport codes in *columns* named."""
    out = frame.copy()
    for column in columns:
        if column in out:
            out[column] = [airport(c) if airport(c) else c
                           for c in out[column]]
    return out
