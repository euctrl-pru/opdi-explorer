# Offline Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A script saves every answer the app shows into `cache/`; the app reads only that folder and never queries the release.

**Architecture:** `opdi_explorer/cache.py` owns the on-disk layout (keys, paths, load/save). `opdi_explorer/build.py` calls every `data.*` function the steps use, for every day, and writes them through `cache.py`; `scripts/build_cache.py` is its command line. `ui.ask`, `ui.days` and the flight step's track read from `cache.py` only.

**Tech Stack:** Python 3.11+, Streamlit, pandas + pyarrow (parquet), DuckDB (script only), pytest + `streamlit.testing.v1.AppTest`.

**Spec:** `docs/superpowers/specs/2026-11-26-offline-cache-design.md`

## Global Constraints

- The app runs with no secrets and makes no S3 or release query: nothing under `src/opdi_explorer/steps/`, `ui.py` or `streamlit_app.py` calls `read`, `release`, `tracks.fetch` or a querying `data.*` function.
- Every cache file under 50 MB; the whole cache well under 500 MB.
- No key, endpoint, bucket or release path anywhere in `cache/`.
- `MAX_SHOWCASE_FLIGHTS = 25` per day, spread over the showcase categories, highest score first.
- Search by call sign / aircraft address is removed.
- The SQL under each chart is saved with the answer and shown as text.
- Commits: no Claude author/co-author trailer (user's global rule).

## Review Focus

1. A day on which a showcase category has no flights → the flight step shows its existing "No such flight" info, no exception. (Task 3 test with `explorer_release_no_point_merge`.)
2. Picker values that are not filesystem-safe (`/`, spaces, unicode) → the key is a hash, so they load fine. (Task 1 test.)
3. Rebuilding after the catalogue lost a day → no stale day folders survive; the build writes to a temp folder and swaps it in. (Task 2 test.)
4. App started with no `cache/` folder → the start page says how to build it, no exception. (Task 3 test.)
5. The release root or endpoint leaking into the saved SQL or manifest → test greps every cache file for them. (Task 2 test.)

---

### Task 1: The cache layout

**Files:**
- Create: `src/opdi_explorer/cache.py`
- Modify: `src/opdi_explorer/config.py` (add `CACHE_DIR`)
- Test: `tests/test_cache.py`

**Interfaces:**
- Produces:
  - `config.CACHE_DIR: Path` — `OPDI_EXPLORER_CACHE` if set, else `<repo>/cache` (`Path(__file__).resolve().parents[2] / "cache"`).
  - `cache.key(name: str, args: tuple, kwargs: dict) -> str` — `f"{name}__{sha1(json.dumps([args_without_day, sorted(kwargs.items())], default=str)).hexdigest()[:12]}"`, where the day is `args[0]` when it is a `datetime.date`.
  - `cache.folder(args: tuple) -> str` — `"YYYY-MM-DD"` when `args[0]` is a date, else `"all"`.
  - `cache.save(root: Path, name, args, kwargs, result: data.Result) -> None` — writes `<root>/<folder>/<key>.parquet` and merges `{key: {"name", "args", "kwargs", "sql"}}` into `<root>/<folder>/sql.json`.
  - `cache.load(root: Path, name, args, kwargs) -> data.Result` — raises `cache.Missing(name, args, kwargs)` when absent.
  - `cache.save_track(root, day, flight_id, frame)` / `cache.load_track(root, day, flight_id) -> Optional[pd.DataFrame]` — `<root>/<day>/tracks/<sha1(flight_id)[:12]>.parquet`.
  - `cache.manifest(root) -> dict` / `cache.write_manifest(root, manifest: dict)` — `<root>/manifest.json`; `{}` when missing.
  - `cache.exists(root) -> bool` — `manifest.json` present.

- [ ] **Step 1: Write the failing tests** in `tests/test_cache.py`:
  - `test_a_saved_answer_loads_back_equal`: save a `Result(frame, "SELECT 1")` for `("runway_use", (DAY, "EGLL"), {})`; `load` returns a frame equal to it (`pd.testing.assert_frame_equal`, `check_dtype=False`) and the same SQL.
  - `test_the_key_ignores_the_day_and_kwarg_order`: `key("x", (DAY, "a"), {"n": 1, "m": 2}) == key("x", (DAY2, "a"), {"m": 2, "n": 1})`; and differs when `"a"` → `"b"`.
  - `test_unsafe_argument_text_is_fine`: save and load with args `(DAY, "a/b c é")`.
  - `test_a_missing_answer_raises_missing`: `load` on an empty root raises `cache.Missing`.
  - `test_an_answer_without_a_day_goes_to_all`: `folder(())` is `"all"`; save of `("days_trend", (), {})` lands in `root/"all"`.
  - `test_a_track_round_trips_and_absent_is_none`.

- [ ] **Step 2: Run** `pytest tests/test_cache.py -v` — Expected: FAIL, `ModuleNotFoundError: opdi_explorer.cache`.

- [ ] **Step 3: Implement** `cache.py` and `config.CACHE_DIR` with the interfaces above. Frames via `DataFrame.to_parquet` / `pd.read_parquet` (pyarrow); add `pyarrow>=15` to `requirements.txt`.

- [ ] **Step 4: Run** `pytest tests/test_cache.py -v` — Expected: PASS. Then `pytest -q` — all pass.

- [ ] **Step 5: Commit** `feat: on-disk layout for saved answers`.

---

### Task 2: The build script

**Files:**
- Create: `src/opdi_explorer/build.py`, `scripts/build_cache.py`
- Test: `tests/test_build.py`

**Interfaces:**
- Consumes: Task 1's `cache.save`, `cache.save_track`, `cache.write_manifest`; existing `data.*`, `release.catalogue()`, `release.catalogue_error()`, `tracks.fetch/thin`, `config.TRACKS`.
- Produces:
  - `build.MAX_SHOWCASE_FLIGHTS = 25`; `build.SHOWCASE_PER_CATEGORY = 3` (fetched per category before the spread).
  - `build.day(root: Path, day: date, log) -> int` (answers saved) runs the calls in this order, because earlier answers decide later arguments, and saves each:
    1. Fixed per day: `day_numbers, example_flight, sample_flight_list, airports_by_departures, busiest_routes, flights_by_hour, aircraft_types, operators, airport_sources, airborne_time_by_type, type_counts, go_arounds_by_airport, lineup_to_roll, taxi_out_by_airport, surface_time_by_kind, toc_altitude, level_off_by_level, holding_stats, holdings_by_destination, pms_leg_vs_direct, fir_boundaries, track_limits, holdings_by_destination_hour, level_share_in_descent, runway_airports` — each `(day,)`, no kwargs.
    2. `sample_events`: `(day,)` with `{}`, with `{"measured": True}`, and with `{"type_": t}` for each `t` in `type_counts.frame["type"]`.
    3. Per event type `t`: `sample_row`, `where`, `by_hour`, `top_airports_for` with `(day, t)`.
    4. `runway_use (day, a)` for each `a` in `runway_airports.frame["airport"]`.
    5. `arrival_bearings (day, a)` for each `a` in `top_airports_for(day, "xing-40nm").frame["airport"]` (skip if that type is absent).
    6. `flight_events (day, fid)` for the example flight's `flight_id`.
    7. Showcase: `data.showcase(day, c, n=SHOWCASE_PER_CATEGORY)` per category in `data.SHOWCASE`, then keep flights round-robin across categories (rank 1 of each, then rank 2, …) until 25 in total, dropping a `flight_id` already kept. Save each category's kept rows as `("showcase", (day, c), {})` (the SQL from the query). For each kept flight: `flight_events (day, fid)`, and, when `config.TRACKS` is set, `cache.save_track(root, day, fid, tracks.thin(tracks.fetch(icao24, first_seen, last_seen)))`, skipping `tracks.TrackUnavailable` with a log line.
  - `build.run(out: Path, log=print) -> dict` — builds into `out.with_name(out.name + ".tmp")`, saves `("days_trend", (), {})`, every day from `release.days()`, and the manifest `{"built_at", "release_version", "days", "answers", "tracks", "has_airports"}` (`release_version` = catalogue's `release` column, `has_airports` = `data.has_airports()`); then replaces `out` with it. Raises `RuntimeError(release.catalogue_error() or "no published days")` when there are no days. Logs one line per day with answer count and bytes, and the total size at the end.
  - `scripts/build_cache.py`: `python scripts/build_cache.py [--out cache]`; loads `.streamlit/secrets.toml` into the environment (string values, not overriding existing ones) before importing `opdi_explorer`, then calls `build.run`.

- [ ] **Step 1: Write the failing tests** in `tests/test_build.py` (fixtures `explorer_release`, `state_vectors`, `tmp_path`):
  - `test_the_build_saves_every_answer_the_steps_ask_for`: after `build.run(out)`, `cache.load` succeeds for `("day_numbers",(DAY,),{})`, `("runway_use",(DAY,"EGLL"),{})`, `("sample_events",(DAY,),{"type_":"holding-end"})`, `("arrival_bearings",(DAY,"EGLL"),{})`, `("days_trend",(),{})`.
  - `test_the_showcase_is_capped_and_spread`: monkeypatch `MAX_SHOWCASE_FLIGHTS = 2`; total distinct flight ids over all saved showcase categories is 2, from two different categories.
  - `test_showcase_flights_have_events_and_tracks`: for every saved showcase flight, `flight_events` loads and `cache.load_track` is not None.
  - `test_a_rebuild_leaves_no_stale_day`: create `out/"2020-01-01"/x`; after `build.run(out)` it is gone.
  - `test_no_release_location_is_saved`: no file under `out` contains `str(explorer_release)`.
  - `test_an_unreadable_release_raises_with_the_reason`: `config.RELEASE` → missing folder; `build.run` raises `RuntimeError`.

- [ ] **Step 2: Run** `pytest tests/test_build.py -v` — Expected: FAIL, `ModuleNotFoundError: opdi_explorer.build`.

- [ ] **Step 3: Implement** `build.py` and `scripts/build_cache.py` as above.

- [ ] **Step 4: Run** `pytest tests/test_build.py -v` — Expected: PASS; `pytest -q` — all pass.

- [ ] **Step 5: Commit** `feat: script that saves every answer to cache/`.

---

### Task 3: The app reads only the cache

**Files:**
- Modify: `src/opdi_explorer/ui.py` (`days`, `_ask`/`ask`, `header` warning; add `has_airports`)
- Modify: `src/opdi_explorer/steps/flight.py` (`_pick`, `_track`, `_fetched`, call site near line 280)
- Modify: `src/opdi_explorer/steps/flight_list.py:72` (`data.has_airports()` → `ui.has_airports()`)
- Modify: `streamlit_app.py` (drop `_secrets_to_environment` and the `OPDI_EXPLORER_RELEASE` gate; gate on `cache.exists(config.CACHE_DIR)`)
- Modify: `tests/conftest.py` (add `explorer_cache`, `explorer_cache_no_point_merge` fixtures)
- Modify: `tests/test_pages.py`
- Test: `tests/test_pages.py`, `tests/test_offline.py`

**Interfaces:**
- Consumes: Task 1 `cache.*`, Task 2 `build.run`.
- Produces:
  - `ui.days() -> List[date]` — from `cache.load(CACHE_DIR, "days_trend", (), {})`, newest first.
  - `ui.ask(name, *args, **kwargs) -> data.Result` — `cache.load(config.CACHE_DIR, ...)` behind `st.cache_data`; on `cache.Missing`: `st.error("This answer was not saved when the cache was built: <name>. Rebuild it with scripts/build_cache.py.")` then `st.stop()`.
  - `ui.has_airports() -> bool` — `cache.manifest(CACHE_DIR).get("has_airports", False)`.
  - Flight step: showcase only, `ui.ask("showcase", day, category)` (no `n`); track from `cache.load_track(CACHE_DIR, day, flight_id)`; when None, the existing info text with the reason `"No track was saved for this flight."`
  - Fixture `explorer_cache(explorer_release, state_vectors, tmp_path, monkeypatch)`: `build.run(tmp_path/"cache")`, sets `config.CACHE_DIR`, then sets `config.RELEASE = None` and `config.TRACKS = None` so any live read fails.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_pages.py`: switch every page test from `explorer_release`/`state_vectors` to `explorer_cache`; delete the search tests; replace `test_without_a_release_explorer_says_what_to_set` with `test_without_a_cache_explorer_says_how_to_build_it` (`config.CACHE_DIR` → empty tmp folder; an `info` mentions `scripts/build_cache.py`); replace the unreadable-release test with nothing (now covered by Task 2).
  - `test_every_picker_option_has_an_answer` (`explorer_cache`): for each step, run it; for every `selectbox` and `radio` on the page, set each option in turn and rerun; assert no exception and no `st.error` element at any point.
  - `test_a_category_with_no_flights_says_so` (`explorer_cache_no_point_merge`): flight step, category "Point merge" → an `info` with "No such flight".
  - `tests/test_offline.py::test_the_app_runs_no_query`: with `explorer_cache`, monkeypatch `read.query` and `tracks.fetch` to raise `AssertionError("live query")`; every step opens with no exception.

- [ ] **Step 2: Run** `pytest tests/test_pages.py tests/test_offline.py -v` — Expected: FAIL (fixture missing / live queries).

- [ ] **Step 3: Implement** the `ui`, flight step, `flight_list`, `streamlit_app.py` and fixture changes above. Keep `data.SHOWCASE` (copy text) used by the step. Remove `config` imports that become unused.

- [ ] **Step 4: Run** `pytest -q` — Expected: all pass.

- [ ] **Step 5: Commit** `feat: serve the app from the saved answers only`.

---

### Task 4: Docs, the real build, and size check

**Files:**
- Modify: `README.md` (settings, "Keys and secrets", "Hosting it": hosted app needs no secrets; rebuild with `python scripts/build_cache.py`; `OPDI_EXPLORER_CACHE`)
- Modify: `.streamlit/secrets.toml.example` header comment: used by the build script only
- Create: `cache/` (generated)

- [ ] **Step 1:** Update the docs as above.
- [ ] **Step 2:** Run `python scripts/build_cache.py` with the local secrets. Expected: one log line per day, a total at the end, no error.
- [ ] **Step 3:** Check sizes: `du -sh cache` < 500 MB and `find cache -size +50M` empty. If over, lower `n` of `where` and `track_limits` in `data.py` (the page passes no `n`, so the default is the one cached) and rebuild; report the values chosen.
- [ ] **Step 4:** `grep -rl -e "<release root>" -e "<endpoint host>" cache` is empty.
- [ ] **Step 5:** Run the app (`streamlit run streamlit_app.py`) with `.streamlit/secrets.toml` moved aside; open each step; no warning or error.
- [ ] **Step 6: Commit** the docs (`docs: build the cache; the hosted app needs no key`), then the data separately (`data: cache of release <version>, <n> days`). Do not push.
