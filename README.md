# OPDI Explorer

A guided tour of the data published by the
Open Performance Data Initiative (OPDI): the **flight
list** and the **flight events** table. It is a Streamlit app for someone who
has just found the files and wants to know what is in them.

Five steps, read in order:

1. **Start** — the two tables, how they join, the day in numbers, and one
   example flight replayed. The example is right on the ground (at a stand
   at each end, through the apron, a believable taxi) and in the air; it
   flies between continents every other day, and one with a holding or point
   merge is preferred. The build checks each candidate's track and keeps the
   first that makes a good demo (`data.example_flight`,
   `build._choose_example`). A day's example can be pinned in
   `data.PINNED_EXAMPLES`, or sent to a region outside Europe and North
   America in `data.EXAMPLE_REGIONS`.
2. **Flight list** — what a row is, the 46 columns in groups with a real
   example, a sample of the table, and what the table answers by itself
   (airports, routes, hours, aircraft).
3. **Flight events** — pick a family, then an event type: what it means, what
   its `info` fields hold, a real row, where and when it happens, one chart of
   its family, and a sample of the table with its measurement columns.
4. **One flight** — a showcase flight (holding pattern, go-around, point merge,
   gate to gate, runway crossing, de-icing, stepped descent, …), drawn on its
   track with its events on it. Up to 25 flights a day are offered.
5. **Across flights** — questions one day of events answers: holdings,
   go-arounds, taxi-out, point merge, runway use, level flight in the descent,
   airspace boundaries.

Every chart has a **Show the query** under it: the SQL that produced it,
written against the file names of a downloaded copy, so you can run it
yourself in DuckDB.

## How it works

The app shows answers saved in `cache/`, and reads nothing else: no release,
no S3, no key. `scripts/build_cache.py` makes that folder. It runs on a
machine that has the release's key, reads the published parquet files with
[DuckDB](https://duckdb.org), asks every question the five steps ask, for
every published day, and saves each answer with the SQL that produced it:

```
<release>/published/catalogue.parquet                      which days exist
<release>/published/flight_list/**/flight_list_YYYYMMDD.parquet
<release>/published/flight_events/**/flight_events_YYYYMMDD.parquet
<release>/oa_airports/*.parquet                            names and positions (optional)
```

A day's file is found in a partition folder
(`year=2026/dof=2026-08-01/`) or straight in its table's folder.

```
cache/manifest.json                    when, from which release, how much
cache/all/                             answers that span days
cache/<YYYY-MM-DD>/*.parquet, sql.json one day's answers and their SQL
cache/<YYYY-MM-DD>/tracks/             the showcase flights' tracks
```

A release without the airports table still works; the airport and route maps
say why they are empty.

## Build the cache

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then fill it in

.venv/bin/python scripts/build_cache.py
```

The script takes the settings below from the environment, or from
`.streamlit/secrets.toml` for any not set there. It rebuilds the whole folder
each time: build into `cache.tmp/`, then swap it in, so a failed build leaves
the old cache as it was. A read that fails on the network is tried again a few
times; if the build still stops, `--resume` keeps the days it finished and
builds the rest. Add `--reselect` to pick the kept days' showcase flights
again after the rule for picking them changed; only that part of each day is
redone. When only a few queries changed, `--refresh where,example_flight`
asks just those answers again, for every day of the existing cache, and keeps
the rest; `--days 2026-08-02,2026-08-04` keeps it to those days. With tracks a full build takes hours. Commit `cache/` afterwards.

## Run it

```bash
.venv/bin/streamlit run streamlit_app.py
```

No settings are needed. `OPDI_EXPLORER_CACHE` points the app at another
cache folder.

## Settings (for the build script)

| Variable | What it does |
|---|---|
| `OPDI_EXPLORER_RELEASE` | The release folder — the one that holds `published/`. An `s3://` address or a local path. **Required.** |
| `OPDI_S3_ENDPOINT` | The S3 endpoint the release is on. Omit for AWS itself. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | The key that can read the release. |
| `OPDI_EXPLORER_FROM_DAY` | Optional, `YYYY-MM-DD`. Days before this one are not saved. |
| `OPDI_EXPLORER_TO_DAY` | Optional, `YYYY-MM-DD`. Days after this one are not saved. |
| `OPDI_TRACKS` | Optional. Where flight tracks are read from: a folder of raw state vectors, one sub-folder per hour named `hour=<unix hour>`. Without it, the showcase flights are saved without tracks and step 4 draws them from their events alone. |
| `OPDI_TRACKS_ENDPOINT` | The endpoint the tracks are on. Defaults to `OPDI_S3_ENDPOINT`. |
| `OPDI_TRACKS_KEY_ID`, `OPDI_TRACKS_SECRET` | The key for the tracks, when it is not the release's key. |
| `OPDI_EXPLORER_ENV_FILE` | Optional. A file of `NAME = value` lines holding any of the above, for a machine where the keys already live in a file. Keep that file outside the repository. |
| `OPDI_EXPLORER_MEMORY` | DuckDB's memory limit. Default `2GB`. |

### Tracks

Step 4 draws a flight on the position reports it was built from: raw state
vectors, one row a second per aircraft. The build script reads the hours
between each showcase flight's first and last report for that one aircraft
and thins them to at most 4,000 points. Flights longer than 20 hours get no
track. A track that cannot be read is skipped with a line in the build's
output, and the page draws that flight from its events alone.

## Keys and secrets

**No key belongs in this repository, and the app needs none.** Only the build
script reads the release, with a key from the environment, from
`.streamlit/secrets.toml`, or from a file you name with
`OPDI_EXPLORER_ENV_FILE`.

- `.gitignore` excludes `.env`, `*.env`, `env`, and `.streamlit/secrets.toml`.
  Do not force-add them.
- `cache/` holds answers only: no key, endpoint or bucket name.
- Whoever can read this repository can read the saved answers.

## Hosting it

On a platform that runs Streamlit apps from a repository, point it at
`streamlit_app.py`. Enter no secrets: the app serves the committed `cache/`.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests build a small release and a slice of state vectors on local disk,
build a cache from them, and then run every step against the cache with the
release taken away. They need no network and no key.

## Where the wording comes from

The description of every event type and every flight-list column is copied
from the OPDI data dictionary (`src/opdi_explorer/catalogue.py` and
`_columns.py` name the source). An event type that is in the data but not yet
in the dictionary is still selectable, under "Not described yet".
