"""Where a day's files are: the release has kept them in both layouts."""
import datetime as dt

import duckdb
import pandas as pd

from opdi_explorer import config, release

DAY = dt.date(2026, 8, 1)


def _read(path):
    return duckdb.sql(f"SELECT * FROM read_parquet('{path}')").df()


def test_a_day_is_found_in_its_partition_folder(tmp_path, monkeypatch):
    folder = (tmp_path / "published" / "flight_list" / "year=2026"
              / "dof=2026-08-01")
    folder.mkdir(parents=True)
    pd.DataFrame({"flight_id": ["a"]}).to_parquet(
        folder / "flight_list_20260801.parquet")
    monkeypatch.setattr(config, "RELEASE", str(tmp_path))
    assert list(_read(release.day_file("flight_list", DAY))["flight_id"]) == ["a"]


def test_a_day_is_found_in_the_flat_folder(tmp_path, monkeypatch):
    folder = tmp_path / "published" / "flight_list"
    folder.mkdir(parents=True)
    pd.DataFrame({"flight_id": ["b"]}).to_parquet(
        folder / "flight_list_20260801.parquet")
    monkeypatch.setattr(config, "RELEASE", str(tmp_path))
    assert list(_read(release.day_file("flight_list", DAY))["flight_id"]) == ["b"]
