"""Save every answer OPDI Explorer shows into `cache/`.

Run on a machine that has the release's key; the app itself then needs none:

    python scripts/build_cache.py [--out cache] [--resume [--reselect]]
    python scripts/build_cache.py --refresh where,example_flight

The release settings (`OPDI_EXPLORER_RELEASE`, `OPDI_S3_ENDPOINT`, the key,
optionally `OPDI_TRACKS` for tracks) come from the environment, or from
`.streamlit/secrets.toml` for any not set there.
"""

import argparse
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _secrets_to_environment() -> None:
    path = ROOT / ".streamlit" / "secrets.toml"
    if not path.exists():
        return
    with path.open("rb") as f:
        for name, value in tomllib.load(f).items():
            if isinstance(value, str) and name not in os.environ:
                os.environ[name] = value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "cache",
                        help="Where to write the cache (default: cache/).")
    parser.add_argument("--resume", action="store_true",
                        help="Keep the days a failed build finished.")
    parser.add_argument("--reselect", action="store_true",
                        help="With --resume: pick the kept days' showcase "
                             "flights again under the current rule.")
    parser.add_argument("--refresh", metavar="NAMES",
                        help="Ask only these answers again (comma-separated), "
                             "in the existing cache, for every day it holds.")
    options = parser.parse_args()
    out = options.out

    _secrets_to_environment()
    sys.path.insert(0, str(ROOT / "src"))
    from opdi_explorer import build, config

    if not config.RELEASE:
        sys.exit("Set OPDI_EXPLORER_RELEASE (see .streamlit/secrets.toml.example).")
    if not config.TRACKS:
        print("OPDI_TRACKS is not set: flights are saved without tracks.")
    log = lambda line: print(line, flush=True)
    if options.refresh:
        build.refresh(out, [n.strip() for n in options.refresh.split(",")
                            if n.strip()], log=log)
        return
    build.run(out, log=log, resume=options.resume, reselect=options.reselect)


if __name__ == "__main__":
    main()
