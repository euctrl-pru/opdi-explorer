"""Saved answers: what the app shows, written once by `scripts/build_cache.py`.

The app reads only this folder. Each answer of `data.<name>(*args, **kwargs)`
is one parquet file; its SQL, kept to be shown under the chart, is in the
day's `sql.json`:

    <root>/manifest.json
    <root>/<YYYY-MM-DD or "all">/<name>__<hash>.parquet
    <root>/<YYYY-MM-DD or "all">/sql.json
    <root>/<YYYY-MM-DD>/tracks/<hash>.parquet

The same `key` names a file for the script that writes it and the app that
reads it, so the two cannot disagree.
"""

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Optional

import pandas as pd

from opdi_explorer.data import Result


class Missing(LookupError):
    """An answer the cache does not hold."""

    def __init__(self, name, args, kwargs):
        super().__init__(f"{name}{tuple(args)!r} {dict(kwargs)!r}")
        self.name = name


def _has_day(args) -> bool:
    return bool(args) and isinstance(args[0], dt.date)


def _hash(value) -> str:
    text = json.dumps(value, default=str, ensure_ascii=False)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def folder(args) -> str:
    """The folder an answer goes in: its day, or `all`."""
    return f"{args[0]:%Y-%m-%d}" if _has_day(args) else "all"


def key(name: str, args, kwargs) -> str:
    """The file name (without extension) of an answer."""
    rest = list(args[1:] if _has_day(args) else args)
    return f"{name}__{_hash([rest, sorted(dict(kwargs).items())])}"


def _sql_file(root: Path, args) -> Path:
    return Path(root) / folder(args) / "sql.json"


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save(root: Path, name: str, args, kwargs, result: Result) -> None:
    where = Path(root) / folder(args)
    where.mkdir(parents=True, exist_ok=True)
    k = key(name, args, kwargs)
    result.frame.to_parquet(where / f"{k}.parquet", index=False,
                            compression="zstd")
    sql_file = _sql_file(root, args)
    entries = _read_json(sql_file)
    entries[k] = {"name": name,
                  "args": [str(a) for a in args],
                  "kwargs": {n: str(v) for n, v in dict(kwargs).items()},
                  "sql": result.sql}
    sql_file.write_text(json.dumps(entries, indent=1, ensure_ascii=False),
                        encoding="utf-8")


def forget(root: Path, name: str, args, kwargs) -> None:
    """Remove one saved answer; nothing happens when it is not saved."""
    k = key(name, args, kwargs)
    (Path(root) / folder(args) / f"{k}.parquet").unlink(missing_ok=True)
    sql_file = _sql_file(root, args)
    entries = _read_json(sql_file)
    if entries.pop(k, None) is not None:
        sql_file.write_text(json.dumps(entries, indent=1, ensure_ascii=False),
                            encoding="utf-8")


def saved(root: Path, day: dt.date, name: str) -> list:
    """The arguments after the day of every saved *name* answer of *day*."""
    entries = _read_json(Path(root) / f"{day:%Y-%m-%d}" / "sql.json")
    return [e["args"][1:] for e in entries.values() if e["name"] == name]


def load(root: Path, name: str, args, kwargs) -> Result:
    k = key(name, args, kwargs)
    path = Path(root) / folder(args) / f"{k}.parquet"
    entry = _read_json(_sql_file(root, args)).get(k)
    if entry is None or not path.exists():
        raise Missing(name, args, kwargs)
    return Result(pd.read_parquet(path), entry["sql"])


def _track_path(root: Path, day: dt.date, flight_id: str) -> Path:
    return Path(root) / f"{day:%Y-%m-%d}" / "tracks" / f"{_hash(flight_id)}.parquet"


def save_track(root: Path, day: dt.date, flight_id: str,
               frame: pd.DataFrame) -> None:
    path = _track_path(root, day, flight_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False, compression="zstd")


def load_track(root: Path, day: dt.date,
               flight_id: str) -> Optional[pd.DataFrame]:
    path = _track_path(root, day, flight_id)
    return pd.read_parquet(path) if path.exists() else None


def manifest(root: Path) -> dict:
    return _read_json(Path(root) / "manifest.json")


def write_manifest(root: Path, values: dict) -> None:
    Path(root).mkdir(parents=True, exist_ok=True)
    (Path(root) / "manifest.json").write_text(
        json.dumps(values, indent=1, default=str), encoding="utf-8")


def exists(root: Path) -> bool:
    return (Path(root) / "manifest.json").exists()
